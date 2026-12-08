"""Lanza cinco queries representativas contra POST /search e imprime el top-5 de cada una.

Uso:
    docker compose run --rm ai_service python query_examples.py   # dentro de compose
    uv run python query_examples.py                                # desde el host

Solo stdlib. La URL del servicio sale de AI_SERVICE_URL (por defecto http://localhost:8000).
"""

import json
import os
import sys
import urllib.error
import urllib.request

K = 5
CONTENT_PREVIEW_CHARS = 120
QUERIES = [
    ("Componente directo conocido", "REST API development with JWT authentication for financial sector"),
    (
        "Reformulación semántica",
        "secure backend service with token-based access control for banking applications",
    ),
    ("Dominio distinto", "mobile application for restaurant reservations"),
    ("Consulta ambigua", "integration with external system"),
    ("Consulta muy específica", "migration from monolith to microservices architecture using Kubernetes"),
]


def search(base_url: str, query: str, k: int = K) -> dict:
    request = urllib.request.Request(
        f"{base_url.rstrip('/')}/search",
        data=json.dumps({"query": query, "k": k}).encode(),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=60) as response:
        return json.load(response)


def format_response(label: str, response: dict) -> str:
    lines = [
        f"=== {label} ===",
        f'Query: "{response["query"]}"  (k={response["k"]}, {response["search_time_ms"]} ms)',
    ]
    for rank, result in enumerate(response["results"], start=1):
        preview = " ".join(result["content"].split())[:CONTENT_PREVIEW_CHARS]
        lines.append(
            f"{rank}. chunk_id={result['chunk_id']}  distance={result['distance']:.4f}  "
            f"type={result['chunk_type']}  [{result['metadata'].get('chunk_id', '-')}]"
        )
        lines.append(f"   {preview}")
    if not response["results"]:
        lines.append("(sin resultados: ¿se ha ingestado el corpus?)")
    return "\n".join(lines)


def main() -> int:
    base_url = os.environ.get("AI_SERVICE_URL", "http://localhost:8000")
    blocks = []
    for label, query in QUERIES:
        try:
            blocks.append(format_response(label, search(base_url, query)))
        except (urllib.error.URLError, TimeoutError) as error:
            print(f"Error llamando a {base_url}/search: {error}", file=sys.stderr)
            return 1
    print("\n\n".join(blocks))
    return 0


if __name__ == "__main__":
    sys.exit(main())
