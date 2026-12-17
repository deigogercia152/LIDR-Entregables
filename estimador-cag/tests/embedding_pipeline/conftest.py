import copy
import os

import asyncpg
import httpx
import pytest
from sqlalchemy import make_url, text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from app.db import Base, get_db_session
from app.embedding_pipeline import models
from app.embedding_pipeline.router import get_embedder
from app.embedding_pipeline.schemas import EmbeddedChunk
from app.main import app

COMPONENT = {
    "component_id": "AUTH-001",
    "name": "OAuth 2.0 authentication backend",
    "description": "Implementation of OAuth 2.0 flows with JWT-based session management.",
    "tech_stack": ["ruby_on_rails", "postgresql", "redis"],
    "estimated_hours": 120,
    "complexity": "high",
    "dependencies": [],
}


def budget_payload(budget_id: str = "BUD-2024-014", components: list[dict] | None = None) -> dict:
    return {
        "budget_id": budget_id,
        "client_metadata": {"name": "FintechCorp", "sector": "finance", "country": "ES"},
        "project_summary": "Mobile banking API with OAuth 2.0 authentication and PSD2 compliance",
        "main_technology": "ruby_on_rails",
        "year": 2024,
        "total_estimated_hours": 480,
        "components": components or [copy.deepcopy(COMPONENT)],
    }


@pytest.fixture
def make_budget_payload():
    return budget_payload


@pytest.fixture
def component_payload():
    return copy.deepcopy(COMPONENT)


# --- Postgres de test -------------------------------------------------------
# BD aparte (`estimator_test`) para no borrar el corpus ingestado en `estimator`.
# Si Postgres no está levantado (`docker compose up -d postgres`), los tests de BD se saltan.

TEST_DATABASE_URL = os.environ.get(
    "TEST_DATABASE_URL", "postgresql+asyncpg://estimator:estimator@localhost:5432/estimator_test"
)
KEYWORDS = ["oauth", "inventory", "kubernetes"]


def keyword_vector(content: str) -> list[float]:
    """Vector determinista: un eje por palabra clave presente; el último eje si no hay ninguna."""
    vector = [0.0] * models.EMBEDDING_DIMENSION
    for axis, keyword in enumerate(KEYWORDS):
        if keyword in content.lower():
            vector[axis] = 1.0
    if not any(vector):
        vector[-1] = 1.0
    return vector


class KeywordEmbedder:
    def __init__(self) -> None:
        self.error: Exception | None = None
        self.calls = 0

    def embed_many(self, chunks):
        self.calls += 1
        if self.error:
            raise self.error
        return [EmbeddedChunk(**c.model_dump(), embedding=keyword_vector(c.text)) for c in chunks]

    def embed_one(self, content: str) -> list[float]:
        self.calls += 1
        if self.error:
            raise self.error
        return keyword_vector(content)


async def _create_database_if_missing(url: str) -> None:
    target = make_url(url)
    admin = await asyncpg.connect(
        user=target.username,
        password=target.password,
        host=target.host,
        port=target.port,
        database="postgres",
    )
    try:
        exists = await admin.fetchval("SELECT 1 FROM pg_database WHERE datname = $1", target.database)
        if not exists:
            await admin.execute(f'CREATE DATABASE "{target.database}"')
    finally:
        await admin.close()


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


@pytest.fixture
async def db_sessionmaker():
    try:
        await _create_database_if_missing(TEST_DATABASE_URL)
    except (OSError, asyncpg.PostgresError) as error:
        pytest.skip(f"Postgres de test no disponible en {TEST_DATABASE_URL}: {error}")

    engine = create_async_engine(TEST_DATABASE_URL, poolclass=NullPool)
    try:
        async with engine.begin() as conn:
            await conn.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
            # drop + create (not TRUNCATE): create_all never adds columns to an existing table,
            # so a test DB from an older schema would miss e.g. chunks.content_tsv.
            await conn.run_sync(Base.metadata.drop_all)
            await conn.run_sync(Base.metadata.create_all)
        yield async_sessionmaker(engine, expire_on_commit=False)
    finally:
        await engine.dispose()


@pytest.fixture
async def api(db_sessionmaker):
    """Cliente async contra la app real con Postgres de test y un embedder determinista."""
    embedder = KeywordEmbedder()

    async def test_session():
        async with db_sessionmaker() as session:
            yield session

    app.dependency_overrides[get_db_session] = test_session
    app.dependency_overrides[get_embedder] = lambda: embedder
    transport = httpx.ASGITransport(app=app)
    try:
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            yield client, embedder
    finally:
        app.dependency_overrides.clear()
