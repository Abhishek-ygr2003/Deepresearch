"""LanceDB wrapper: chunk vectors, cosine search, per-project isolation."""

from __future__ import annotations

from pathlib import Path
from typing import Any


class VStoreError(RuntimeError):
    pass


class VStore:
    TABLE = "chunks"

    def __init__(self, path: str | Path):
        import lancedb  # imported here so the CLI still starts without the wheel
        import pyarrow as pa

        self._lancedb = lancedb
        self._pa = pa
        path = Path(path)
        path.mkdir(parents=True, exist_ok=True)
        self.db = lancedb.connect(str(path))
        self.dim: int | None = None

    # ------------- internals -------------
    def _names(self) -> list[str]:
        db = self.db
        if hasattr(db, "list_tables"):
            try:
                return list(db.list_tables())
            except Exception:  # nosec B110
                # fall back to the older LanceDB API
                pass
        return list(db.table_names())

    def _schema(self, dim: int):
        pa = self._pa
        return pa.schema([
            pa.field("id", pa.int64()),
            pa.field("page_id", pa.int64()),
            pa.field("project", pa.string()),
            pa.field("text", pa.string()),
            pa.field("vector", pa.list_(pa.float32(), dim)),
        ])

    def _table(self):
        if self.TABLE not in self._names():
            return None
        return self.db.open_table(self.TABLE)

    # ------------- writes -------------
    def add(self, rows: list[dict[str, Any]]) -> None:
        if not rows:
            return
        dim = len(rows[0]["vector"])
        if self.dim is None:
            self.dim = dim
        if self.dim != dim:
            raise VStoreError(f"vector dim changed: table {self.dim}, new row {dim}")
        clean = [
            {
                "id": int(r["id"]),
                "page_id": int(r["page_id"]),
                "project": r.get("project", ""),
                "text": r.get("text", ""),
                "vector": [float(x) for x in r["vector"]],
            }
            for r in rows
        ]
        table = self._table()
        if table is None:
            self.db.create_table(self.TABLE, schema=self._schema(dim))
            table = self._table()
        table.add(clean)

    # ------------- reads -------------
    def count(self) -> int:
        table = self._table()
        if table is None:
            return 0
        try:
            return int(table.count_rows())
        except Exception:
            return int(len(table))

    def search(self, vector: list[float], k: int = 8, where: str | None = None) -> list[dict[str, Any]]:
        table = self._table()
        if table is None or not vector:
            return []
        try:
            query = table.search([float(x) for x in vector]).metric("cosine").limit(k)
            if where:
                query = query.where(where, prefilter=True)
            return query.to_list()
        except Exception as exc:
            raise VStoreError(f"search failed: {exc}") from exc

    def max_similarity(self, vector: list[float], k: int = 3) -> tuple[float, dict[str, Any] | None]:
        hits = self.search(vector, k=k)
        if not hits:
            return 0.0, None
        best = min(hits, key=lambda h: h.get("_distance", 1.0))
        return 1.0 - float(best.get("_distance", 1.0)), best

    def ensure_fts(self) -> bool:
        """BM25 index over chunk text; returns False when the build cannot run."""
        table = self._table()
        if table is None:
            return False
        try:
            table.create_fts_index("text", replace=True)
            return True
        except Exception:
            return False

    def search_fts(self, query: str, k: int = 40) -> list[dict[str, Any]]:
        table = self._table()
        if table is None or not query.strip():
            return []
        return table.search(query, query_type="fts").limit(k).to_list()

    def reset(self) -> None:
        if self.TABLE in self._names():
            self.db.drop_table(self.TABLE)
        self.dim = None
