"""Measure configurations A-D against the golden set: precision@5 and retrieval latency.

    uv run python -m evals.retrieval.run          # writes evals/retrieval/results.md

Needs Postgres with the corpus ingested and migrated to head, OPENAI_API_KEY (one embedding call
per golden query, shared by the four configurations) and the reranker group installed
(`uv sync --group dev --group rerank`).

Latency is the retrieval only (`retrieve()`: SQL, fusion and reranking), median of REPEATS runs
per query after one untimed warm-up run, so the model load and cold caches are not counted.
The query embedding is the same for every configuration and is reported apart.
"""

import asyncio
import json
import statistics
import time
from pathlib import Path

from app.config import settings
from app.db import SessionLocal, engine
from app.embedding_pipeline.embedder import OpenAIEmbedder
from app.embedding_pipeline.reranker import get_reranker
from app.embedding_pipeline.retrieval import retrieve

HERE = Path(__file__).resolve().parent
GOLDEN_SET = HERE / "golden_set.json"
RESULTS = HERE / "results.md"
REPEATS = 5
CONFIGS = {
    "A": ("vector", False),
    "B": ("hybrid", False),
    "C": ("vector", True),
    "D": ("hybrid", True),
}


def precision_at_k(budget_ids: list[str], relevant: set[str], k: int) -> float:
    return sum(budget_id in relevant for budget_id in budget_ids[:k]) / k


async def run_config(mode: str, rerank: bool, query: str, vector: list[float], k: int) -> tuple[list, float]:
    async with SessionLocal() as session:
        started = time.perf_counter()
        results = await retrieve(
            session,
            query=query,
            query_vector=vector,
            k=k,
            mode=mode,
            rerank=rerank,
            recall_k=settings.recall_k,
            rrf_k=settings.rrf_k,
            reranker=get_reranker(),
        )
        return results, (time.perf_counter() - started) * 1000


async def measure(golden: dict, vectors: dict[str, list[float]]) -> dict:
    k = golden["k"]
    measured = {}
    for name, (mode, rerank) in CONFIGS.items():
        per_query = {}
        for item in golden["queries"]:
            query, vector = item["query"], vectors[item["id"]]
            await run_config(mode, rerank, query, vector, k)  # warm-up, untimed
            timings = []
            for _ in range(REPEATS):
                results, elapsed_ms = await run_config(mode, rerank, query, vector, k)
                timings.append(elapsed_ms)
            budget_ids = [result.metadata["budget_id"] for result in results]
            per_query[item["id"]] = {
                "precision": precision_at_k(budget_ids, set(item["relevant_budget_ids"]), k),
                "latency_ms": statistics.median(timings),
                "top": [result.metadata["chunk_id"] for result in results],
            }
        measured[name] = per_query
    await engine.dispose()
    return measured


def render(golden: dict, measured: dict, embed_ms: dict[str, float]) -> str:
    k = golden["k"]
    relevant = {item["id"]: set(item["relevant_budget_ids"]) for item in golden["queries"]}
    lines = [
        "# Resultados del golden set (generado por `evals/retrieval/run.py`)",
        "",
        f"P@{k} = chunks de un presupuesto relevante entre los {k} primeros / {k}. "
        f"Latencia = mediana de {REPEATS} ejecuciones de `retrieve()` por consulta, tras un calentamiento.",
        f"`recall_k={settings.recall_k}`, `rrf_k={settings.rrf_k}`, reranker `{settings.reranker_model}`.",
        "",
        f"| Config | Búsqueda | Reranking | P@{k} media | "
        + " | ".join(item["id"] for item in golden["queries"])
        + " | Latencia media (ms) | Latencia máx. (ms) |",
        "|---|---|---|---|" + "---|" * len(golden["queries"]) + "---|---|",
    ]
    for name, (mode, rerank) in CONFIGS.items():
        per_query = measured[name]
        precisions = [per_query[qid]["precision"] for qid in per_query]
        latencies = [per_query[qid]["latency_ms"] for qid in per_query]
        lines.append(
            f"| {name} | {'Híbrida' if mode == 'hybrid' else 'Vectorial'} | {'Sí' if rerank else 'No'} | "
            f"**{statistics.mean(precisions):.2f}** | "
            + " | ".join(f"{p:.1f}" for p in precisions)
            + f" | {statistics.mean(latencies):.1f} | {max(latencies):.1f} |"
        )
    lines += [
        "",
        f"Embedding de la consulta (común a las cuatro, una llamada a OpenAI): "
        f"media {statistics.mean(embed_ms.values()):.0f} ms.",
        "",
        "## Top-5 por consulta (✓ = presupuesto relevante)",
    ]
    for item in golden["queries"]:
        lines += ["", f"**{item['id']}** ({item['language']}) — {item['query']}", ""]
        for name in CONFIGS:
            marks = [
                f"{chunk_id}{' ✓' if chunk_id.split('::')[0] in relevant[item['id']] else ''}"
                for chunk_id in measured[name][item["id"]]["top"]
            ]
            lines.append(f"- {name}: " + ", ".join(marks))
    return "\n".join(lines) + "\n"


def main() -> None:
    golden = json.loads(GOLDEN_SET.read_text(encoding="utf-8"))
    embedder = OpenAIEmbedder(settings.openai_api_key)
    vectors, embed_ms = {}, {}
    for item in golden["queries"]:
        started = time.perf_counter()
        vectors[item["id"]] = embedder.embed_one(item["query"])
        embed_ms[item["id"]] = (time.perf_counter() - started) * 1000
    measured = asyncio.run(measure(golden, vectors))
    report = render(golden, measured, embed_ms)
    RESULTS.write_text(report, encoding="utf-8")
    print(report)


if __name__ == "__main__":
    main()
