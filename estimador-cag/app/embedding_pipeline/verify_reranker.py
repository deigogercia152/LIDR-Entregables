"""Pre-flight check: does the cross-encoder download, load and rank a trivial pair correctly?

    uv run python -m app.embedding_pipeline.verify_reranker

Exit code 0 = ready, 1 = the model failed to load or run, 2 = it loaded but ranked the pair wrong.
Needs the optional dependency group: `uv sync --group dev --group rerank`.
"""

import sys

from app.embedding_pipeline.reranker import get_reranker

QUERY = "e-commerce checkout and shopping cart platform"
DOCUMENTS = [
    "Online store checkout flow with shopping cart, payment and order management.",
    "Hospital patient appointment scheduling and telemedicine video consultations.",
]


def main() -> int:
    reranker = get_reranker()
    print(f"Loading reranker model: {reranker.model_name} ...")
    try:
        relevant, irrelevant = reranker.score(QUERY, DOCUMENTS)
    except Exception as error:  # noqa: BLE001 - any load/score failure must be reported, not raised
        print(f"FAILED to load or run the reranker: {type(error).__name__}: {error}", file=sys.stderr)
        return 1
    print(f"Relevant doc:   score = {relevant:.4f}")
    print(f"Irrelevant doc: score = {irrelevant:.4f}")
    if relevant <= irrelevant:
        print("WARNING: the relevant document did not outscore the irrelevant one.", file=sys.stderr)
        return 2
    print("OK: reranker loaded and ranked the relevant document first.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
