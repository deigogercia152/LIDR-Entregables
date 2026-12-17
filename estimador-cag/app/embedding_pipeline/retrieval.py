"""Session 10 retrieval: vector or hybrid recall, optionally reranked by a cross-encoder.

The four exercise configurations are two switches of `retrieve()`:

    mode="vector", rerank=False   A  top-k by cosine distance (the Session 8 behaviour)
    mode="hybrid", rerank=False   B  vector + full-text rankings fused with RRF, top-k
    mode="vector", rerank=True    C  top-`recall_k` by distance, cross-encoder keeps top-k
    mode="hybrid", rerank=True    D  top-`recall_k` of the fused ranking, cross-encoder keeps top-k
"""

from collections import defaultdict
from typing import Literal

from sqlalchemy import Text, cast, func, select
from sqlalchemy.dialects.postgresql import TSQUERY
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.concurrency import run_in_threadpool

from app.embedding_pipeline.models import TEXT_SEARCH_CONFIG, Chunk
from app.embedding_pipeline.reranker import CrossEncoderReranker
from app.embedding_pipeline.schemas import SearchResult

SearchMode = Literal["vector", "hybrid"]


def reciprocal_rank_fusion(rankings: list[list[int]], k: int) -> list[int]:
    """Merge rankings by position: score(id) = sum(1 / (k + rank)), rank starting at 1.

    Only positions are used, so the incomparable scales (cosine distance vs ts_rank_cd) never
    need normalising. A larger `k` flattens the curve: an id must rank well in both lists to win.
    Ties break by id so the order is deterministic.
    """
    scores: dict[int, float] = defaultdict(float)
    for ranking in rankings:
        for rank, chunk_id in enumerate(ranking, start=1):
            scores[chunk_id] += 1 / (k + rank)
    return sorted(scores, key=lambda chunk_id: (-scores[chunk_id], chunk_id))


async def vector_ranking(session: AsyncSession, query_vector: list[float], limit: int) -> list[int]:
    # No vector index on purpose (Session 8): a sequential scan, exact k-NN.
    rows = await session.scalars(
        select(Chunk.id)
        .where(Chunk.embedding.is_not(None))
        .order_by(Chunk.embedding.cosine_distance(query_vector))
        .limit(limit)
    )
    return list(rows)


async def lexical_ranking(session: AsyncSession, query: str, limit: int) -> list[int]:
    # plainto_tsquery ANDs every term and a project description almost never contains all of them,
    # so the terms are OR-ed; ts_rank_cd then favours chunks matching more terms, closer together.
    # The ::text -> ::tsquery round trip keeps the lexemes already normalised by plainto_tsquery.
    plain = func.plainto_tsquery(TEXT_SEARCH_CONFIG, query)
    tsquery = cast(func.replace(cast(plain, Text), "&", "|"), TSQUERY)
    rows = await session.scalars(
        select(Chunk.id)
        # Same contract as the vector branch: every result must have a distance to report.
        .where(Chunk.content_tsv.op("@@")(tsquery), Chunk.embedding.is_not(None))
        .order_by(func.ts_rank_cd(Chunk.content_tsv, tsquery).desc(), Chunk.id)
        .limit(limit)
    )
    return list(rows)


async def load_results(session: AsyncSession, ids: list[int], query_vector: list[float]) -> list[SearchResult]:
    """The chunks behind `ids`, in that order, with their cosine distance to the query."""
    if not ids:
        return []
    distance = Chunk.embedding.cosine_distance(query_vector)
    rows = await session.execute(
        select(
            Chunk.id,
            Chunk.document_id,
            Chunk.chunk_type,
            Chunk.content,
            Chunk.meta,
            distance.label("distance"),
        ).where(Chunk.id.in_(ids))
    )
    by_id = {row.id: row for row in rows}
    return [
        SearchResult(
            chunk_id=row.id,
            document_id=row.document_id,
            chunk_type=row.chunk_type,
            content=row.content,
            distance=row.distance,
            metadata=row.meta,
        )
        for row in (by_id[chunk_id] for chunk_id in ids)
    ]


async def retrieve(
    session: AsyncSession,
    *,
    query: str,
    query_vector: list[float],
    k: int,
    mode: SearchMode,
    rerank: bool,
    recall_k: int,
    rrf_k: int,
    reranker: CrossEncoderReranker | None = None,
) -> list[SearchResult]:
    """Top-`k` chunks for the query under the given configuration (see module docstring)."""
    # Recall wide whenever a later stage re-sorts; the plain vector path's order is already final.
    limit = recall_k if rerank or mode == "hybrid" else k
    ranking = await vector_ranking(session, query_vector, limit)
    if mode == "hybrid":
        lexical = await lexical_ranking(session, query, recall_k)
        ranking = reciprocal_rank_fusion([ranking, lexical], rrf_k)[:recall_k]
    if not rerank:
        return await load_results(session, ranking[:k], query_vector)

    if reranker is None:
        raise ValueError("rerank=True needs a reranker")
    candidates = await load_results(session, ranking, query_vector)
    # The model is synchronous and CPU-bound: keep it off the event loop.
    reranked = await run_in_threadpool(
        reranker.rerank, query, candidates, [candidate.content for candidate in candidates], k
    )
    return [candidate.model_copy(update={"rerank_score": score}) for candidate, score in reranked]
