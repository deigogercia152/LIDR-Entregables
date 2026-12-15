"""Cross-encoder reranker (Session 10), adapted from the course wrapper.

The embedding retriever (bi-encoder) scores query and chunk separately; a cross-encoder reads
the (query, chunk) pair together and is far more precise, but too slow for the whole corpus.
Hence recall-then-rerank: a cheap wide recall, then this model rescores only those candidates.

The default model is multilingual, so Spanish queries can be scored against the English corpus.
It loads lazily: importing this module needs neither torch nor the model weights.
"""

import threading
import time
from functools import lru_cache
from typing import TypeVar

import structlog

from app.config import settings

logger = structlog.get_logger(__name__)

T = TypeVar("T")


class CrossEncoderReranker:
    def __init__(self, model_name: str) -> None:
        self.model_name = model_name
        self._model = None
        self._load_lock = threading.Lock()  # two first requests must not load the model twice

    def _ensure_loaded(self):
        if self._model is None:
            with self._load_lock:
                if self._model is None:
                    # Imported here so the app and the tests start without torch installed.
                    from sentence_transformers import CrossEncoder

                    started = time.perf_counter()
                    self._model = CrossEncoder(self.model_name)
                    logger.info(
                        "reranker_loaded",
                        model=self.model_name,
                        load_ms=round((time.perf_counter() - started) * 1000),
                    )
        return self._model

    def score(self, query: str, documents: list[str]) -> list[float]:
        """Relevance of each document to the query, in input order (higher is better)."""
        if not documents:
            return []
        model = self._ensure_loaded()
        started = time.perf_counter()
        scores = model.predict([(query, document) for document in documents])
        logger.info(
            "reranker_scored",
            model=self.model_name,
            pairs=len(documents),
            score_ms=round((time.perf_counter() - started) * 1000),
        )
        return [float(score) for score in scores]

    def rerank(self, query: str, candidates: list[T], texts: list[str], top_n: int) -> list[tuple[T, float]]:
        """The `top_n` candidates by cross-encoder score, best first, with their scores."""
        scores = self.score(query, texts)
        # sorted() is stable: equal scores keep the recall order.
        ranked = sorted(zip(candidates, scores, strict=True), key=lambda pair: pair[1], reverse=True)
        return ranked[:top_n]


@lru_cache
def get_reranker() -> CrossEncoderReranker:
    # One instance per process: the model is loaded once and reused by every request.
    return CrossEncoderReranker(settings.reranker_model)
