"""Ingesta persistente y búsqueda contra Postgres + pgvector reales (BD `estimator_test`)."""

import httpx
import openai
import pytest
from sqlalchemy import func, select

from app.embedding_pipeline.embedder import ChunkTooLargeError
from app.embedding_pipeline.models import Chunk, Document

pytestmark = pytest.mark.anyio

COMPONENTS = [
    ("AUTH-001", "OAuth login service", "Token-based login with OAuth flows."),
    ("INV-002", "Inventory sync", "Real-time inventory synchronization with the ERP."),
    ("OPS-003", "Kubernetes deploy", "Deployment pipeline on Kubernetes with Helm charts."),
]


def budget(make_budget_payload, budget_id: str = "BUD-T-001") -> dict:
    components = [
        {
            "component_id": component_id,
            "name": name,
            "description": description,
            "tech_stack": ["python"],
            "estimated_hours": 40,
            "complexity": "medium",
            "dependencies": [],
        }
        for component_id, name, description in COMPONENTS
    ]
    payload = make_budget_payload(budget_id, components)
    payload["project_summary"] = "Platform modernization"  # neutro: no sesga los vectores de prueba
    return payload


def ingest_body(content: dict, source_path: str = "data/budgets/bud_t_001.json") -> dict:
    return {"source_path": source_path, "document_type": "historical_budget", "content": content}


async def count(sessionmaker, model) -> int:
    async with sessionmaker() as session:
        return await session.scalar(select(func.count()).select_from(model))


async def test_ingest_persists_the_document_and_one_chunk_per_component(
    api, db_sessionmaker, make_budget_payload
) -> None:
    client, _ = api

    response = await client.post("/embeddings/ingest", json=ingest_body(budget(make_budget_payload)))

    assert response.status_code == 200, response.text
    data = response.json()
    assert data["chunks_created"] == 3
    assert data["embedding_dimension"] == 1536
    assert isinstance(data["ingestion_time_ms"], int)

    async with db_sessionmaker() as session:
        document = await session.get(Document, data["document_id"])
        chunks = (await session.scalars(select(Chunk).order_by(Chunk.id))).all()
    assert document.source_path == "data/budgets/bud_t_001.json"
    assert document.document_type == "historical_budget"
    assert document.meta["budget_id"] == "BUD-T-001"
    assert "components" not in document.meta
    assert [c.document_id for c in chunks] == [document.id] * 3
    assert {c.chunk_type for c in chunks} == {"budget_component"}
    assert [c.meta["chunk_id"] for c in chunks] == [
        "BUD-T-001::AUTH-001",
        "BUD-T-001::INV-002",
        "BUD-T-001::OPS-003",
    ]
    assert chunks[0].meta["client_sector"] == "finance"
    assert "Component: OAuth login service" in chunks[0].content
    assert all(len(c.embedding) == 1536 for c in chunks)


async def test_a_repeated_source_path_is_a_409_with_the_existing_document_id(
    api, db_sessionmaker, make_budget_payload
) -> None:
    client, embedder = api
    body = ingest_body(budget(make_budget_payload))
    first = await client.post("/embeddings/ingest", json=body)
    calls_after_first = embedder.calls

    second = await client.post("/embeddings/ingest", json=body)

    assert second.status_code == 409
    assert second.json() == {
        "detail": "Document already ingested",
        "document_id": first.json()["document_id"],
    }
    assert embedder.calls == calls_after_first  # no se paga un embedding para un duplicado
    assert await count(db_sessionmaker, Document) == 1
    assert await count(db_sessionmaker, Chunk) == 3


def openai_auth_error() -> openai.AuthenticationError:
    request = httpx.Request("POST", "https://api.openai.com/v1/embeddings")
    return openai.AuthenticationError(
        "Incorrect API key provided: sk-proj-abc123",
        response=httpx.Response(401, request=request),
        body=None,
    )


@pytest.mark.parametrize(
    ("error", "status", "detail"),
    [
        (openai_auth_error(), 500, "Embedding service error"),
        (ChunkTooLargeError("chunk B::C has too many tokens"), 422, "chunk B::C has too many tokens"),
    ],
)
async def test_an_embedder_failure_rolls_back_and_leaves_no_orphan_document(
    api, db_sessionmaker, make_budget_payload, error, status, detail
) -> None:
    client, embedder = api
    embedder.error = error

    response = await client.post("/embeddings/ingest", json=ingest_body(budget(make_budget_payload)))

    assert response.status_code == status
    assert response.json() == {"detail": detail}
    assert "sk-proj" not in response.text
    assert await count(db_sessionmaker, Document) == 0
    assert await count(db_sessionmaker, Chunk) == 0

    embedder.error = None  # y el mismo source_path se puede reintentar: no quedó bloqueado
    retry = await client.post("/embeddings/ingest", json=ingest_body(budget(make_budget_payload)))
    assert retry.status_code == 200


async def test_search_returns_the_k_nearest_chunks_by_cosine_distance(api, make_budget_payload) -> None:
    client, _ = api
    ingested = await client.post("/embeddings/ingest", json=ingest_body(budget(make_budget_payload)))
    document_id = ingested.json()["document_id"]

    response = await client.post("/search", json={"query": "Kubernetes cluster", "k": 2})

    assert response.status_code == 200, response.text
    data = response.json()
    assert data["query"] == "Kubernetes cluster"
    assert data["k"] == 2
    assert isinstance(data["search_time_ms"], int)
    assert len(data["results"]) == 2
    best, second = data["results"]
    assert "Component: Kubernetes deploy" in best["content"]
    assert best["distance"] == pytest.approx(0.0, abs=1e-6)
    assert second["distance"] == pytest.approx(1.0, abs=1e-6)  # vector ortogonal
    assert best["document_id"] == document_id
    assert best["chunk_type"] == "budget_component"
    assert best["metadata"]["chunk_id"] == "BUD-T-001::OPS-003"
    assert isinstance(best["chunk_id"], int)


async def test_search_ignores_chunks_without_embedding(api, db_sessionmaker, make_budget_payload) -> None:
    client, _ = api
    ingested = await client.post("/embeddings/ingest", json=ingest_body(budget(make_budget_payload)))
    async with db_sessionmaker() as session, session.begin():
        session.add(
            Chunk(
                document_id=ingested.json()["document_id"],
                chunk_type="budget_component",
                content="pending embedding",
            )
        )

    response = await client.post("/search", json={"query": "OAuth", "k": 10})

    assert response.status_code == 200
    assert len(response.json()["results"]) == 3
    assert all(r["content"] != "pending embedding" for r in response.json()["results"])


async def test_search_on_an_embedder_failure_is_a_generic_500(api) -> None:
    client, embedder = api
    embedder.error = openai_auth_error()

    response = await client.post("/search", json={"query": "OAuth", "k": 5})

    assert response.status_code == 500
    assert response.json() == {"detail": "Embedding service error"}
