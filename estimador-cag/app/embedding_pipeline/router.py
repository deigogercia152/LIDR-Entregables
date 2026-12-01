import time

import structlog
from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import JSONResponse
from openai import OpenAIError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.concurrency import run_in_threadpool

from app.config import settings
from app.db import get_db_session
from app.embedding_pipeline.chunker import JSONStructuralChunker
from app.embedding_pipeline.embedder import ChunkTooLargeError, OpenAIEmbedder, estimate_cost_usd
from app.embedding_pipeline.models import (
    BUDGET_COMPONENT_CHUNK,
    EMBEDDING_DIMENSION,
    Chunk,
    Document,
)
from app.embedding_pipeline.schemas import (
    DuplicateDocumentResponse,
    IngestRequest,
    IngestResponse,
    SearchRequest,
    SearchResponse,
    SearchResult,
)

logger = structlog.get_logger(__name__)

router = APIRouter(tags=["embeddings"])
search_router = APIRouter(tags=["search"])


def get_embedder() -> OpenAIEmbedder:
    if not settings.openai_api_key:
        raise HTTPException(status_code=503, detail="OPENAI_API_KEY no está configurada.")
    return OpenAIEmbedder(settings.openai_api_key)


def _embedding_service_error() -> HTTPException:
    # El detalle (que puede incluir fragmentos de la clave) solo va al log, no al cliente.
    logger.exception("embedding_failed")
    return HTTPException(status_code=500, detail="Embedding service error")


def _elapsed_ms(started: float) -> int:
    return round((time.perf_counter() - started) * 1000)


@router.post(
    "/ingest",
    response_model=IngestResponse,
    responses={409: {"model": DuplicateDocumentResponse}},
)
async def ingest(
    request: IngestRequest,
    session: AsyncSession = Depends(get_db_session),
    embedder: OpenAIEmbedder = Depends(get_embedder),
) -> IngestResponse | JSONResponse:
    started = time.perf_counter()
    # Una sola transacción: si el embedder falla, la excepción hace rollback y no queda
    # un `documents` huérfano sin chunks.
    async with session.begin():
        existing_id = await session.scalar(
            select(Document.id).where(Document.source_path == request.source_path).limit(1)
        )
        if existing_id is not None:
            return JSONResponse(
                status_code=409,
                content={"detail": "Document already ingested", "document_id": existing_id},
            )

        document = Document(
            source_path=request.source_path,
            document_type=request.document_type,
            meta=request.content.model_dump(exclude={"components"}),
        )
        session.add(document)
        await session.flush()  # asigna document.id para las FK de los chunks

        chunks = JSONStructuralChunker().chunk([request.content])
        try:
            # El cliente de OpenAI es síncrono (y sus reintentos duermen): fuera del event loop.
            embedded = await run_in_threadpool(embedder.embed_many, chunks)
        except ChunkTooLargeError as error:
            raise HTTPException(status_code=422, detail=str(error)) from error
        except OpenAIError:
            raise _embedding_service_error() from None

        session.add_all(
            Chunk(
                document_id=document.id,
                chunk_type=BUDGET_COMPONENT_CHUNK,
                content=chunk.text,
                embedding=chunk.embedding,
                meta={"chunk_id": chunk.chunk_id, **chunk.metadata},
            )
            for chunk in embedded
        )

    total_tokens = sum(chunk.token_count for chunk in chunks)
    logger.info(
        "document_ingested",
        document_id=document.id,
        chunks=len(embedded),
        tokens=total_tokens,
        estimated_cost_usd=round(estimate_cost_usd(total_tokens), 6),
    )
    return IngestResponse(
        document_id=document.id,
        chunks_created=len(embedded),
        embedding_dimension=EMBEDDING_DIMENSION,
        ingestion_time_ms=_elapsed_ms(started),
    )


@search_router.post("/search", response_model=SearchResponse)
async def search(
    request: SearchRequest,
    session: AsyncSession = Depends(get_db_session),
    embedder: OpenAIEmbedder = Depends(get_embedder),
) -> SearchResponse:
    started = time.perf_counter()
    try:
        # Mismo modelo que en la ingesta: vectores de espacios distintos no son comparables.
        query_vector = await run_in_threadpool(embedder.embed_one, request.query)
    except OpenAIError:
        raise _embedding_service_error() from None

    # Sin índice vectorial a propósito: esto es un sequential scan (baseline del directo).
    distance = Chunk.embedding.cosine_distance(query_vector)
    rows = await session.execute(
        select(
            Chunk.id,
            Chunk.document_id,
            Chunk.chunk_type,
            Chunk.content,
            Chunk.meta,
            distance.label("distance"),
        )
        .where(Chunk.embedding.is_not(None))  # embedding es nullable; sin vector no hay distancia
        .order_by(distance)
        .limit(request.k)
    )
    results = [
        SearchResult(
            chunk_id=row.id,
            document_id=row.document_id,
            chunk_type=row.chunk_type,
            content=row.content,
            distance=row.distance,
            metadata=row.meta,
        )
        for row in rows
    ]
    return SearchResponse(
        query=request.query,
        k=request.k,
        search_time_ms=_elapsed_ms(started),
        results=results,
    )
