"""Validación de contratos y errores que no necesitan Postgres."""

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.embedding_pipeline.router import get_embedder
from app.embedding_pipeline.schemas import Budget
from app.main import app

SAMPLE = Path(__file__).resolve().parents[2] / "data" / "budgets_sample.json"


class UnusedEmbedder:
    calls = 0

    def embed_many(self, chunks):
        self.calls += 1
        raise AssertionError("no debería llamarse con un body inválido")

    def embed_one(self, content):
        self.calls += 1
        raise AssertionError("no debería llamarse con un body inválido")


@pytest.fixture
def embedder():
    fake = UnusedEmbedder()
    app.dependency_overrides[get_embedder] = lambda: fake
    yield fake
    app.dependency_overrides.clear()


client = TestClient(app, raise_server_exceptions=False)


def ingest_body(budget: dict) -> dict:
    return {"source_path": "data/test.json", "document_type": "historical_budget", "content": budget}


def test_the_sample_corpus_is_the_course_dataset_and_validates() -> None:
    budgets = [Budget(**b) for b in json.loads(SAMPLE.read_text(encoding="utf-8"))]

    assert len(budgets) == 17
    assert sum(len(b.components) for b in budgets) == 60
    assert len({b.budget_id for b in budgets}) == 17
    assert {b.client_metadata.sector for b in budgets} == {
        "finance",
        "ecommerce",
        "healthcare",
        "industrial",
    }


@pytest.mark.parametrize(
    "mutate",
    [
        lambda body: body.pop("content"),
        lambda body: body.pop("source_path"),
        lambda body: body.update(source_path=""),
        lambda body: body.update(document_type="x" * 51),  # columna String(50)
        lambda body: body["content"].pop("project_summary"),
        lambda body: body["content"]["components"][0].update(complexity="extreme"),
        lambda body: body["content"]["components"][0].update(estimated_hours=-5),
        lambda body: body["content"].update(components=[]),
        lambda body: body["content"].update(components=body["content"]["components"] * 2),
    ],
)
def test_invalid_ingest_bodies_are_rejected_with_422(embedder, make_budget_payload, mutate) -> None:
    body = ingest_body(make_budget_payload())
    mutate(body)

    response = client.post("/embeddings/ingest", json=body)

    assert response.status_code == 422
    assert embedder.calls == 0


@pytest.mark.parametrize(
    "body",
    [{"query": "", "k": 5}, {"query": "api", "k": 0}, {"query": "api", "k": 51}, {"k": 5}],
)
def test_invalid_search_bodies_are_rejected_with_422(embedder, body) -> None:
    response = client.post("/search", json=body)

    assert response.status_code == 422
    assert embedder.calls == 0


@pytest.mark.parametrize(
    ("path", "body"),
    [
        ("/embeddings/ingest", ingest_body({})),
        ("/search", {"query": "api", "k": 5}),
    ],
)
def test_missing_api_key_is_a_503(monkeypatch, path, body) -> None:
    from app.embedding_pipeline import router

    monkeypatch.setattr(router.settings, "openai_api_key", None)

    response = client.post(path, json=body)

    assert response.status_code == 503
    assert "OPENAI_API_KEY" in response.json()["detail"]


def test_both_endpoints_are_listed_in_the_openapi_docs() -> None:
    paths = client.get("/openapi.json").json()["paths"]

    assert "/embeddings/ingest" in paths
    assert "/search" in paths
    assert "409" in paths["/embeddings/ingest"]["post"]["responses"]
