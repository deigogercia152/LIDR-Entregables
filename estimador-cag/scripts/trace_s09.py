"""Trace de la sesión 09: una transcripción cruda a través del sistema tal como está.

Script de cliente: no añade comportamiento al servicio. Con el stack arriba y el corpus ingestado:

    uv run python -m scripts.trace_s09 examples/transcripts/02_ambiguous.txt

Hace DOS llamadas a OpenAI (text-embedding-3-small, ~1.3k tokens en total):
  1. Paso 1: embebe la transcripción completa con el embedder del servicio.
  2. Paso 2b: POST /search con la transcripción recortada (el servicio la embebe).
El paso 2a (transcripción completa a /search) no llega a OpenAI: la validación lo corta antes.
El paso 2c ordena los chunks con el vector del paso 1 y la misma consulta que usa /search.
"""

import asyncio
import json
import math
import os
import statistics
import sys
import urllib.error
import urllib.request
from pathlib import Path

import tiktoken
from sqlalchemy import select

from app.config import settings
from app.db import SessionLocal, engine
from app.embedding_pipeline.chunker import EMBEDDING_MODEL
from app.embedding_pipeline.embedder import OpenAIEmbedder
from app.embedding_pipeline.models import Chunk

BASE_URL = os.environ.get("AI_SERVICE_URL", "http://localhost:8000")
K = 5
MAX_QUERY_CHARS = 2000  # SearchRequest.query max_length
PREVIEW_CHARS = 120


def post_search(query: str) -> tuple[int, dict]:
    request = urllib.request.Request(
        f"{BASE_URL.rstrip('/')}/search",
        data=json.dumps({"query": query, "k": K}).encode(),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=60) as response:
            return response.status, json.load(response)
    except urllib.error.HTTPError as error:
        return error.code, json.load(error)


async def rank_all_chunks(vector: list[float]) -> list:
    # Misma expresión que POST /search, sin limit: así se ve también la distribución completa.
    distance = Chunk.embedding.cosine_distance(vector)
    async with SessionLocal() as session:
        rows = await session.execute(
            select(Chunk.id, Chunk.content, Chunk.meta, distance.label("distance"))
            .where(Chunk.embedding.is_not(None))
            .order_by(distance)
        )
        ranked = rows.all()
    await engine.dispose()
    return ranked


def main(argv: list[str]) -> int:
    text = Path(argv[1]).read_text(encoding="utf-8")
    tokens = len(tiktoken.encoding_for_model(EMBEDDING_MODEL).encode(text))

    print("=== Step 1: embed the full transcript (app.embedding_pipeline.embedder) ===")
    vector = OpenAIEmbedder(settings.openai_api_key).embed_one(text)
    print(f"chars={len(text)} tokens={tokens} model={EMBEDDING_MODEL}")
    print(f"dimension={len(vector)} l2_norm={math.sqrt(sum(x * x for x in vector)):.6f}")
    print(f"first={vector[0]:.6f} last={vector[-1]:.6f}")

    print("\n=== Step 2a: POST /search with the full transcript ===")
    status, body = post_search(text)
    print(f"HTTP {status}\n{json.dumps(body, ensure_ascii=False, indent=2)}")

    print(f"\n=== Step 2b: POST /search with the first {MAX_QUERY_CHARS} chars ===")
    status, body = post_search(text[:MAX_QUERY_CHARS])
    print(f"HTTP {status}\n{json.dumps(body, ensure_ascii=False, indent=2)}")

    print("\n=== Step 2c: step-1 vector ranked in pgvector (same cosine_distance as /search) ===")
    ranked = asyncio.run(rank_all_chunks(vector))
    for rank, row in enumerate(ranked[:K], start=1):
        preview = " ".join(row.content.split())[:PREVIEW_CHARS]
        print(
            f"{rank}. chunk_id={row.id} distance={row.distance:.4f} "
            f"[{row.meta['chunk_id']}] sector={row.meta['client_sector']}\n   {preview}"
        )
    distances = [row.distance for row in ranked]
    print(
        f"all {len(distances)} chunks: min={distances[0]:.4f} "
        f"median={statistics.median(distances):.4f} max={distances[-1]:.4f}"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
