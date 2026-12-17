from collections import Counter
from typing import Any, Literal

from pydantic import BaseModel, Field, model_validator

class ClientMetadata(BaseModel):
    name: str = Field(min_length=1)
    # Abierto a propósito: el universo de sectores del dataset no está cerrado.
    sector: str = Field(min_length=1)
    country: str = Field(min_length=1)


class BudgetComponent(BaseModel):
    component_id: str = Field(min_length=1)
    name: str = Field(min_length=1)
    description: str = Field(min_length=1)
    tech_stack: list[str]
    estimated_hours: float = Field(ge=0)
    complexity: Literal["low", "medium", "high"]
    dependencies: list[str] = Field(default_factory=list)


class Budget(BaseModel):
    budget_id: str = Field(min_length=1)
    client_metadata: ClientMetadata
    project_summary: str = Field(min_length=1)
    main_technology: str = Field(min_length=1)
    year: int = Field(ge=1990, le=2100)
    total_estimated_hours: float = Field(ge=0)
    components: list[BudgetComponent] = Field(min_length=1)


class Chunk(BaseModel):
    chunk_id: str
    text: str
    # Campos filtrables: viajan con el chunk, no se embeben.
    metadata: dict[str, str | int | float]
    token_count: int = Field(ge=0)


class EmbeddedChunk(Chunk):
    embedding: list[float]


class IngestRequest(BaseModel):
    source_path: str = Field(min_length=1, max_length=1000)
    document_type: str = Field(min_length=1, max_length=50)  # String(50) en la tabla
    content: Budget

    @model_validator(mode="after")
    def component_ids_must_be_unique(self) -> "IngestRequest":
        ids = Counter(component.component_id for component in self.content.components)
        duplicated = sorted(component_id for component_id, n in ids.items() if n > 1)
        if duplicated:
            raise ValueError(f"Repeated component_id: {', '.join(duplicated)}")
        return self


class IngestResponse(BaseModel):
    document_id: int
    chunks_created: int
    embedding_dimension: int
    ingestion_time_ms: int


class DuplicateDocumentResponse(BaseModel):
    detail: str
    document_id: int


class SearchRequest(BaseModel):
    query: str = Field(min_length=1, max_length=2000)
    k: int = Field(default=5, ge=1, le=50)
    mode: Literal["vector", "hybrid"] = "vector"
    # None = use the RERANK_ENABLED setting, so reranking can be switched without touching code.
    rerank: bool | None = None


class SearchResult(BaseModel):
    chunk_id: int
    document_id: int
    chunk_type: str
    content: str
    distance: float
    metadata: dict[str, Any]
    rerank_score: float | None = None  # cross-encoder score; only when the search was reranked


class SearchResponse(BaseModel):
    query: str
    k: int
    mode: Literal["vector", "hybrid"]
    rerank: bool
    search_time_ms: int
    results: list[SearchResult]
