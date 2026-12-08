"""Ingesta el corpus de ejemplo (data/budgets_sample.json) presupuesto a presupuesto.

Uso:
    docker compose run --rm ai_service python scripts/ingest_corpus.py
    uv run python scripts/ingest_corpus.py

Cada presupuesto va en un POST /embeddings/ingest con su propio source_path
(`data/budgets_sample.json#<budget_id>`). Un 409 cuenta como "ya estaba": el script se
puede relanzar sin duplicar nada. Solo stdlib; URL en AI_SERVICE_URL.
"""

import json
import os
import sys
import urllib.error
import urllib.request
from pathlib import Path

CORPUS = Path(__file__).resolve().parents[1] / "data" / "budgets_sample.json"


def post_budget(base_url: str, budget: dict) -> tuple[int, dict]:
    body = {
        "source_path": f"data/budgets_sample.json#{budget['budget_id']}",
        "document_type": "historical_budget",
        "content": budget,
    }
    request = urllib.request.Request(
        f"{base_url.rstrip('/')}/embeddings/ingest",
        data=json.dumps(body).encode(),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=120) as response:
            return response.status, json.load(response)
    except urllib.error.HTTPError as error:
        return error.code, json.load(error)


def main() -> int:
    base_url = os.environ.get("AI_SERVICE_URL", "http://localhost:8000")
    budgets = json.loads(CORPUS.read_text(encoding="utf-8"))
    failures = 0
    for budget in budgets:
        try:
            status, data = post_budget(base_url, budget)
        except urllib.error.URLError as error:
            print(f"Error llamando a {base_url}: {error}", file=sys.stderr)
            return 1
        if status == 200:
            print(f"{budget['budget_id']}: document_id={data['document_id']} chunks={data['chunks_created']} ({data['ingestion_time_ms']} ms)")
        elif status == 409:
            print(f"{budget['budget_id']}: ya ingestado (document_id={data['document_id']})")
        else:
            failures += 1
            print(f"{budget['budget_id']}: HTTP {status} {data.get('detail')}", file=sys.stderr)
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
