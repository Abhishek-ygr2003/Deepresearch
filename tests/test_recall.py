"""Recall fusion: dense + BM25 results merged with reciprocal rank fusion."""

from __future__ import annotations

import math

import pytest

from dr.tools.recall import RRF_K, Recall, cosine, rrf_score


class FakeLLM:
    def embed(self, texts):
        return [[1.0, 0.0] for _ in texts]


class FakeVStore:
    def __init__(self, dense, sparse=None, *, fts_available=True, fts_error=False):
        self.dense = dense
        self.sparse = sparse or []
        self.fts_available = fts_available
        self.fts_error = fts_error
        self.fts_calls = 0

    def ensure_fts(self):
        return self.fts_available

    def search(self, vector, k=8, where=None):
        return self.dense[:k]

    def search_fts(self, query, k=40):
        self.fts_calls += 1
        if self.fts_error:
            raise RuntimeError("fts unavailable")
        return self.sparse[:k]


class FakeStore:
    def __init__(self, pages):
        self.pages = pages

    def page(self, page_id):
        return self.pages.get(page_id)


def _pages():
    return {
        10: {"id": 10, "url": "https://example.com/a", "tier": 1,
             "published_date": "2025-01-01"},
        11: {"id": 11, "url": "https://example.com/b", "tier": 2,
             "published_date": None},
        12: {"id": 12, "url": "https://example.com/c", "tier": 4,
             "published_date": "2024-06-01"},
    }


def test_search_fuses_dense_and_sparse_ranks_by_rrf():
    vstore = FakeVStore(
        dense=[{"id": 1, "page_id": 10, "text": "dense one"},
               {"id": 2, "page_id": 11, "text": "dense two"}],
        sparse=[{"id": 2, "page_id": 11, "text": "sparse two"},
                {"id": 3, "page_id": 12, "text": "sparse three"}],
    )
    recall = Recall(cfg=object(), llm=FakeLLM(), vstore=vstore, store=FakeStore(_pages()))

    hits = recall.search("battery storage", k=5)

    assert [hit["chunk_id"] for hit in hits] == [2, 1, 3]
    by_id = {hit["chunk_id"]: hit for hit in hits}
    assert by_id[2]["dense_rank"] == 2
    assert by_id[2]["fts_rank"] == 1
    assert by_id[2]["score"] == pytest.approx(rrf_score(0) + rrf_score(1))
    assert by_id[1]["url"] == "https://example.com/a"
    assert by_id[3]["tier"] == 4


def test_search_filters_by_minimum_source_tier():
    pages = _pages()
    pages[11]["tier"] = 3
    pages[12]["tier"] = 2
    vstore = FakeVStore(
        dense=[{"id": 1, "page_id": 10}, {"id": 2, "page_id": 11}],
        sparse=[{"id": 3, "page_id": 12}],
    )
    recall = Recall(object(), FakeLLM(), vstore, FakeStore(pages))

    hits = recall.search("q", k=5, min_tier=2)

    assert [hit["chunk_id"] for hit in hits] == [1, 3]


def test_search_skips_chunks_whose_page_is_missing():
    vstore = FakeVStore(dense=[{"id": 1, "page_id": 10}, {"id": 9, "page_id": 99}])
    recall = Recall(object(), FakeLLM(), vstore, FakeStore(_pages()))

    assert [hit["chunk_id"] for hit in recall.search("q")] == [1]


def test_search_works_without_fts_and_disables_it_after_an_error():
    vstore = FakeVStore(dense=[{"id": 1, "page_id": 10}], fts_available=False)
    recall = Recall(object(), FakeLLM(), vstore, FakeStore(_pages()))
    assert [hit["chunk_id"] for hit in recall.search("q")] == [1]
    assert vstore.fts_calls == 0

    failing = FakeVStore(dense=[{"id": 1, "page_id": 10}], fts_error=True)
    failing_recall = Recall(object(), FakeLLM(), failing, FakeStore(_pages()))
    assert [hit["chunk_id"] for hit in failing_recall.search("q")] == [1]
    assert [hit["chunk_id"] for hit in failing_recall.search("q")] == [1]
    assert failing.fts_calls == 1


def test_context_block_numbers_hits_and_truncates_text():
    vstore = FakeVStore(dense=[{"id": 1, "page_id": 10, "text": "x" * 900}])
    recall = Recall(object(), FakeLLM(), vstore, FakeStore(_pages()))

    block = recall.context_block("q", k=1)

    assert block.startswith("[s1] https://example.com/a (tier 1, 2025-01-01)")
    assert "x" * 700 in block
    assert "x" * 701 not in block


def test_rrf_and_cosine_helpers():
    assert rrf_score(0) == 1.0 / (RRF_K + 1)
    assert rrf_score(9) < rrf_score(1)
    assert cosine([1.0, 0.0], [1.0, 0.0]) == pytest.approx(1.0)
    assert cosine([1.0, 0.0], [0.0, 1.0]) == pytest.approx(0.0)
    assert cosine([], [1.0]) == 0.0
    assert cosine([1.0], [1.0, 2.0]) == 0.0
    assert cosine([0.0, 0.0], [1.0, 0.0]) == 0.0
    assert math.isfinite(cosine([3.0, 4.0], [1.0, 0.0]))
