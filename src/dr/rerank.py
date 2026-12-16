"""Optional local cross-encoder ranking for search candidates."""

from __future__ import annotations

import math
from importlib import import_module
from typing import Any


class RerankerError(RuntimeError):
    pass


class CrossEncoderReranker:
    def __init__(self, model_name: str):
        if not model_name.strip():
            raise ValueError("reranker model name cannot be empty")
        self.model_name = model_name
        self._model: Any | None = None

    def _load(self) -> Any:
        if self._model is not None:
            return self._model
        try:
            cross_encoder = import_module("sentence_transformers").CrossEncoder
        except ImportError as exc:
            raise RerankerError(
                "local reranking is enabled but sentence-transformers is not installed; "
                "install the 'rerank' extra"
            ) from exc
        try:
            self._model = cross_encoder(self.model_name, device="cpu")
        except Exception as exc:
            raise RerankerError(
                f"could not load local cross-encoder {self.model_name!r}: {exc}"
            ) from exc
        return self._model

    def rerank(self, query: str, results: list[Any]) -> list[Any]:
        if len(results) < 2:
            return results
        pairs = [
            (query, " ".join(
                value for value in (getattr(item, "title", ""), getattr(item, "snippet", ""))
                if value
            ))
            for item in results
        ]
        try:
            scores = list(self._load().predict(pairs))
        except RerankerError:
            raise
        except Exception as exc:
            raise RerankerError(f"cross-encoder scoring failed: {exc}") from exc
        if len(scores) != len(results):
            raise RerankerError(
                f"cross-encoder returned {len(scores)} scores for {len(results)} candidates"
            )
        normalized: list[tuple[float, int, Any]] = []
        for index, (score, result) in enumerate(zip(scores, results, strict=True)):
            value = float(score)
            if not math.isfinite(value):
                raise RerankerError("cross-encoder returned a non-finite score")
            result.rerank_score = value
            normalized.append((value, -index, result))
        normalized.sort(key=lambda item: (item[0], item[1]), reverse=True)
        return [item[2] for item in normalized]
