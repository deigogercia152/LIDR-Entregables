"""Session 10: hybrid search and cross-encoder reranking through POST /search (real Postgres)."""

import pytest

from app.config import settings
from app.embedding_pipeline.reranker import get_reranker
from app.main import app

from test_ingest_and_search import budget, ingest_body  # same dir: pytest puts it on sys.path

pytestmark = pytest.mark.anyio


class FakeReranker:
    """Scores a candidate 1.0 when it mentions `favourite`, else 0.0; records what it saw."""

    def __init__(self, favourite: str = "Inventory", error: Exception | None = None) -> None:
        self.favourite = favourite
        self.error = error
        self.seen: list[str] = []

    def rerank(self, query, candidates, texts, top_n):
        if self.error:
            raise self.error
        self.seen = texts
        scored = [(candidate, 1.0 if self.favourite in text else 0.0) for candidate, text in zip(candidates, texts)]
        return sorted(scored, key=lambda pair: pair[1], reverse=True)[:top_n]


@pytest.fixture
def fake_reranker():
    reranker = FakeReranker()
    app.dependency_overrides[get_reranker] = lambda: reranker
    return reranker


async def ingest(client, make_budget_payload) -> None:
    response = await client.post("/embeddings/ingest", json=ingest_body(budget(make_budget_payload)))
    assert response.status_code == 200, response.text


async def test_hybrid_finds_a_keyword_match_the_vectors_cannot_tell_apart(api, make_budget_payload) -> None:
    client, _ = api
    await ingest(client, make_budget_payload)

    # "Helm charts" has none of the test embedder's keywords: every chunk is at distance 1.
    response = await client.post("/search", json={"query": "Helm charts", "k": 1, "mode": "hybrid"})

    assert response.status_code == 200, response.text
    data = response.json()
    assert data["mode"] == "hybrid"
    assert data["rerank"] is False
    [best] = data["results"]
    assert best["metadata"]["chunk_id"] == "BUD-T-001::OPS-003"
    assert best["distance"] == pytest.approx(1.0, abs=1e-6)  # distance is still reported
    assert best["rerank_score"] is None


async def test_vector_mode_stays_the_default_without_rerank(api, make_budget_payload) -> None:
    client, _ = api
    await ingest(client, make_budget_payload)

    response = await client.post("/search", json={"query": "Kubernetes", "k": 1})

    data = response.json()
    assert data["mode"] == "vector"
    assert data["rerank"] is False
    assert data["results"][0]["metadata"]["chunk_id"] == "BUD-T-001::OPS-003"


async def test_rerank_rescores_the_wide_recall_pool_and_keeps_the_top_k(
    api, fake_reranker, make_budget_payload
) -> None:
    client, _ = api
    await ingest(client, make_budget_payload)

    # By vector, OAuth is the best match; the reranker prefers the inventory chunk.
    response = await client.post("/search", json={"query": "OAuth", "k": 1, "rerank": True})

    assert response.status_code == 200, response.text
    data = response.json()
    assert data["rerank"] is True
    [best] = data["results"]
    assert best["metadata"]["chunk_id"] == "BUD-T-001::INV-002"
    assert best["rerank_score"] == 1.0
    assert len(fake_reranker.seen) == 3  # recall_k (50) > corpus: the whole corpus is the pool, not k=1


async def test_rerank_follows_the_setting_when_the_request_does_not_say(
    api, fake_reranker, make_budget_payload, monkeypatch
) -> None:
    client, _ = api
    await ingest(client, make_budget_payload)
    monkeypatch.setattr(settings, "rerank_enabled", True)

    response = await client.post("/search", json={"query": "OAuth", "k": 1})

    assert response.json()["rerank"] is True
    assert fake_reranker.seen
    explicit_off = await client.post("/search", json={"query": "OAuth", "k": 1, "rerank": False})
    assert explicit_off.json()["rerank"] is False
    assert explicit_off.json()["results"][0]["metadata"]["chunk_id"] == "BUD-T-001::AUTH-001"


async def test_a_missing_reranker_install_is_a_503(api, fake_reranker, make_budget_payload) -> None:
    client, _ = api
    await ingest(client, make_budget_payload)
    fake_reranker.error = ModuleNotFoundError("No module named 'sentence_transformers'")

    response = await client.post("/search", json={"query": "OAuth", "k": 1, "rerank": True})

    assert response.status_code == 503
    assert "uv sync --group rerank" in response.json()["detail"]
