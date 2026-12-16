"""LanceDB wrapper: writes, cosine search, FTS, and error handling (real local DB)."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from dr.vstore import VStore, VStoreError


def _rows():
    return [
        {"id": 1, "page_id": 10, "project": "p", "text": "grid battery storage",
         "vector": [1.0, 0.0, 0.0]},
        {"id": 2, "page_id": 11, "project": "p", "text": "solar panel costs",
         "vector": [0.0, 1.0, 0.0]},
    ]


def test_empty_store_answers_reads_without_creating_a_table(tmp_path):
    store = VStore(tmp_path / "vectors")

    assert store.count() == 0
    assert store.search([1.0, 0.0]) == []
    assert store.max_similarity([1.0, 0.0]) == (0.0, None)
    assert store.ensure_fts() is False
    assert store.search_fts("battery") == []
    store.reset()
    assert store.count() == 0


def test_add_search_count_and_reset(tmp_path):
    store = VStore(tmp_path / "vectors")
    store.add([])

    store.add(_rows())

    assert store.count() == 2
    hits = store.search([1.0, 0.0, 0.0], k=2)
    assert hits[0]["id"] == 1
    assert hits[0]["text"] == "grid battery storage"
    filtered = store.search([1.0, 0.0, 0.0], k=2, where="page_id = 11")
    assert [hit["id"] for hit in filtered] == [2]

    similarity, hit = store.max_similarity([1.0, 0.0, 0.0])
    assert hit is not None and hit["id"] == 1
    assert similarity == pytest.approx(1.0)

    store.reset()
    assert store.count() == 0


def test_full_text_index_and_search(tmp_path):
    store = VStore(tmp_path / "vectors")
    store.add(_rows())

    assert store.ensure_fts() is True
    hits = store.search_fts("battery", k=5)

    assert [hit["id"] for hit in hits] == [1]
    assert store.search_fts("   ") == []


def test_mixed_vector_dimensions_are_rejected(tmp_path):
    store = VStore(tmp_path / "vectors")
    store.add(_rows())

    with pytest.raises(VStoreError, match="vector dim changed"):
        store.add([{"id": 3, "page_id": 12, "vector": [1.0, 0.0]}])


def test_search_wraps_backend_failures(tmp_path, monkeypatch):
    store = VStore(tmp_path / "vectors")

    class BrokenTable:
        def search(self, vector):
            raise RuntimeError("index corrupt")

    monkeypatch.setattr(store, "_table", lambda: BrokenTable())

    with pytest.raises(VStoreError, match="search failed: index corrupt"):
        store.search([1.0, 0.0])


def test_names_falls_back_to_the_legacy_api(tmp_path):
    store = VStore(tmp_path / "vectors")

    class LegacyDb:
        def list_tables(self):
            raise RuntimeError("unsupported")

        def table_names(self):
            return ["chunks"]

    store.db = LegacyDb()
    assert store._names() == ["chunks"]

    store.db = SimpleNamespace(table_names=lambda: [])
    assert store._names() == []
