"""M2 — recall: dense + BM25 over the project's LanceDB table, fused with RRF (§8.2)."""

from __future__ import annotations

import math
from typing import Any

from ..config import Config

RRF_K = 60


class Recall:
    def __init__(self, cfg: Config, llm: Any, vstore: Any, store: Any):
        self.cfg = cfg
        self.llm = llm
        self.vstore = vstore
        self.store = store
        self._fts_ready: bool | None = None

    def _fts(self, query: str, k: int) -> list[dict[str, Any]]:
        if self._fts_ready is None:
            self._fts_ready = bool(self.vstore.ensure_fts())
        if not self._fts_ready:
            return []
        try:
            return self.vstore.search_fts(query, k)
        except Exception:  # FTS is an accelerator; dense results still stand
            self._fts_ready = False
            return []

    def search(self, query: str, k: int = 8, min_tier: int | None = None) -> list[dict[str, Any]]:
        vector = self.llm.embed([query])[0]
        pool = max(40, k * 4)
        dense = self.vstore.search(vector, k=pool)
        sparse = self._fts(query, pool)

        fused: dict[int, dict[str, Any]] = {}
        for rank, hit in enumerate(dense):
            key = int(hit["id"])
            entry = fused.setdefault(key, {"chunk_id": key, "score": 0.0, "dense_rank": None,
                                           "fts_rank": None})
            entry["score"] += 1.0 / (RRF_K + rank + 1)
            entry["dense_rank"] = rank + 1
            entry["page_id"] = int(hit["page_id"])
            entry["text"] = hit.get("text", "")
        for rank, hit in enumerate(sparse):
            key = int(hit["id"])
            entry = fused.setdefault(key, {"chunk_id": key, "score": 0.0, "dense_rank": None,
                                           "fts_rank": None})
            entry["score"] += 1.0 / (RRF_K + rank + 1)
            entry["fts_rank"] = rank + 1
            entry.setdefault("page_id", int(hit.get("page_id", -1)))
            entry.setdefault("text", hit.get("text", ""))

        results: list[dict[str, Any]] = []
        for entry in fused.values():
            page = self.store.page(entry.get("page_id", -1)) if entry.get("page_id") else None
            if page is None:
                continue
            tier = int(page.get("tier") or 3)
            if min_tier is not None and tier > min_tier:
                continue
            entry["url"] = page["url"]
            entry["tier"] = tier
            entry["published_date"] = page.get("published_date")
            results.append(entry)

        results.sort(key=lambda r: -r["score"])
        return results[:k]

    def context_block(self, query: str, k: int = 8) -> str:
        """A compact evidence bundle for a prompt: numbered, with source ids and tiers."""
        hits = self.search(query, k=k)
        lines = []
        for i, hit in enumerate(hits, 1):
            lines.append(f"[s{i}] {hit['url']} (tier {hit['tier']}, {hit.get('published_date') or 'n.d.'})\n"
                         f"{hit['text'][:700]}")
        return "\n\n".join(lines)


def rrf_score(rank: int, k: int = RRF_K) -> float:
    return 1.0 / (k + rank + 1)


def cosine(a: list[float], b: list[float]) -> float:
    if not a or not b or len(a) != len(b):
        return 0.0
    dot = sum(x * y for x, y in zip(a, b, strict=True))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    return dot / (na * nb) if na and nb else 0.0
