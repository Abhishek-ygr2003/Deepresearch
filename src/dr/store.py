"""SQLite state: runs, subquestions, pages, chunks, ledger, claim/graph tables."""

from __future__ import annotations

import json
import sqlite3
import threading
import uuid
from collections.abc import Iterable
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

SCHEMA = """
CREATE TABLE IF NOT EXISTS runs (
  run_id TEXT PRIMARY KEY,
  project TEXT NOT NULL,
  question TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'running',   -- running | done | stopped | budget_stopped | failed
  phase TEXT NOT NULL DEFAULT 'p0',
  pass_no INTEGER NOT NULL DEFAULT 1,
  stop_requested INTEGER NOT NULL DEFAULT 0,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  config_json TEXT NOT NULL,
  manifest_json TEXT
);

CREATE TABLE IF NOT EXISTS subquestions (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  run_id TEXT NOT NULL,
  ordinal INTEGER NOT NULL,
  question TEXT NOT NULL,
  queries_json TEXT NOT NULL DEFAULT '[]',
  status TEXT NOT NULL DEFAULT 'open'        -- open | partial | answered
);

CREATE TABLE IF NOT EXISTS queries (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  run_id TEXT NOT NULL,
  subquestion_id INTEGER,
  q TEXT NOT NULL,
  backend TEXT,
  n_results INTEGER DEFAULT 0,
  pass_no INTEGER NOT NULL DEFAULT 1,
  status TEXT NOT NULL DEFAULT 'done',       -- planned | done
  created_at TEXT
);

CREATE TABLE IF NOT EXISTS pages (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  project TEXT NOT NULL,
  url TEXT NOT NULL,
  canon_url TEXT NOT NULL,
  domain TEXT,
  title TEXT,
  published_date TEXT,
  lang TEXT,
  tier INTEGER DEFAULT 3,
  sha TEXT,
  status TEXT NOT NULL DEFAULT 'new',        -- new | fetched | duplicate | rejected
  reason TEXT,
  chars INTEGER DEFAULT 0,
  simhash TEXT,
  fetched_at TEXT,
  first_seen_at TEXT
);
CREATE UNIQUE INDEX IF NOT EXISTS pages_project_canon ON pages(project, canon_url);
CREATE INDEX IF NOT EXISTS pages_project_status ON pages(project, status);

CREATE TABLE IF NOT EXISTS run_pages (
  run_id TEXT NOT NULL,
  page_id INTEGER NOT NULL,
  state TEXT NOT NULL,                       -- candidate | fetched | duplicate | rejected | known
  reason TEXT,
  rank INTEGER,
  pass_no INTEGER NOT NULL DEFAULT 1,
  PRIMARY KEY (run_id, page_id)
);

CREATE TABLE IF NOT EXISTS run_page_subquestions (
  run_id TEXT NOT NULL,
  page_id INTEGER NOT NULL,
  subquestion_id INTEGER NOT NULL,
  pass_no INTEGER NOT NULL DEFAULT 1,
  PRIMARY KEY (run_id, page_id, subquestion_id)
);

CREATE TABLE IF NOT EXISTS run_events (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  run_id TEXT NOT NULL,
  ts TEXT NOT NULL,
  kind TEXT NOT NULL,
  phase TEXT,
  message TEXT NOT NULL,
  duration_ms INTEGER DEFAULT 0,
  attributes_json TEXT NOT NULL DEFAULT '{}'
);
CREATE INDEX IF NOT EXISTS run_events_run_id ON run_events(run_id, id);

CREATE TABLE IF NOT EXISTS chunks (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  project TEXT NOT NULL,
  page_id INTEGER NOT NULL,
  idx INTEGER NOT NULL,
  text TEXT NOT NULL,
  sha TEXT,
  tokens INTEGER DEFAULT 0,
  created_at TEXT,
  claim_status TEXT NOT NULL DEFAULT 'pending',
  claim_error TEXT,
  UNIQUE (page_id, idx)
);

-- created now so M2 only inserts, never migrates
CREATE TABLE IF NOT EXISTS claims (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  project TEXT NOT NULL,
  run_id TEXT,
  subject TEXT, predicate TEXT, object TEXT,
  quote TEXT, kind TEXT, confidence REAL,
  source_page INTEGER, source_chunk INTEGER,
  evidence_id TEXT,
  status TEXT DEFAULT 'reported',
  contested INTEGER DEFAULT 0,
  verify_note TEXT,
  verified_at TEXT,
  subquestion_id INTEGER,
  pass_no INTEGER NOT NULL DEFAULT 1,
  created_at TEXT
);

CREATE TABLE IF NOT EXISTS entities (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  project TEXT NOT NULL,
  name TEXT NOT NULL,
  type TEXT,
  aliases TEXT,
  UNIQUE (project, name, type)
);

CREATE TABLE IF NOT EXISTS edges (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  project TEXT NOT NULL,
  src TEXT, dst TEXT, rel TEXT,
  weight REAL DEFAULT 1.0,
  evidence_claim_id INTEGER,
  valid_from TEXT, valid_to TEXT, superseded_by INTEGER
);

CREATE TABLE IF NOT EXISTS budget_ledger (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  run_id TEXT NOT NULL,
  ts TEXT NOT NULL,
  kind TEXT NOT NULL,                        -- llm | fetch
  model TEXT,
  phase TEXT,
  in_tokens INTEGER DEFAULT 0,
  out_tokens INTEGER DEFAULT 0,
  wall_ms INTEGER DEFAULT 0,
  ok INTEGER DEFAULT 1,
  note TEXT
);

CREATE TABLE IF NOT EXISTS notes (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  run_id TEXT NOT NULL,
  ts TEXT NOT NULL,
  kind TEXT,
  body TEXT
);

-- In-flight token estimates. A call inserts a row before dispatch and deletes it when
-- the real ledger row is written, so concurrent callers cannot both pass the same cap.
CREATE TABLE IF NOT EXISTS budget_reservations (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  run_id TEXT NOT NULL,
  phase TEXT,
  est_in INTEGER NOT NULL DEFAULT 0,
  est_out INTEGER NOT NULL DEFAULT 0,
  created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS budget_reservations_run ON budget_reservations(run_id);

-- Caches: repeated runs with the same prompts/models reuse responses and vectors.
CREATE TABLE IF NOT EXISTS llm_cache (
  key TEXT PRIMARY KEY,
  model TEXT,
  response_json TEXT NOT NULL,
  created_at TEXT NOT NULL,
  hits INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS embedding_cache (
  model TEXT NOT NULL,
  text_sha TEXT NOT NULL,
  vector_json TEXT NOT NULL,
  created_at TEXT NOT NULL,
  PRIMARY KEY (model, text_sha)
);
"""

SCHEMA_VERSION = 3


def now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


class Store:
    """SQLite state with one connection per thread.

    A single shared connection with ``check_same_thread=False`` works only while one thread
    writes at a time. Parallel phases (search, claims, verification) need a connection per
    thread plus a busy timeout; SQLite still serialises writers, but callers queue instead
    of raising ``database is locked``.
    """

    def __init__(self, db_path: str | Path):
        self.path = Path(db_path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._local = threading.local()
        self._connections: list[sqlite3.Connection] = []
        self._connections_lock = threading.Lock()
        self.migrations_applied: list[str] = []
        conn = self.conn  # creates this thread's connection and applies pragmas
        before = int(conn.execute("PRAGMA user_version").fetchone()[0])
        with closing(conn.cursor()) as cur:
            cur.executescript(SCHEMA)
        if before < SCHEMA_VERSION:
            if before == 0:
                self.migrations_applied.append(
                    f"legacy schema -> v{SCHEMA_VERSION} (columns, indexes, caches)"
                )
            else:
                self.migrations_applied.append(f"schema v{before} -> v{SCHEMA_VERSION}")
            self._migrate()
            conn.execute(f"PRAGMA user_version = {int(SCHEMA_VERSION)}")
            conn.commit()
        self._version = SCHEMA_VERSION

    @property
    def schema_version(self) -> int:
        return self._version

    @property
    def conn(self) -> sqlite3.Connection:
        """The calling thread's connection, created lazily."""
        conn = getattr(self._local, "conn", None)
        if conn is None:
            conn = sqlite3.connect(self.path, timeout=5.0, isolation_level=None)
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute("PRAGMA busy_timeout=5000")
            conn.execute("PRAGMA synchronous=NORMAL")
            conn.execute("PRAGMA foreign_keys=ON")
            self._local.conn = conn
            with self._connections_lock:
                self._connections.append(conn)
        return conn


    def _migrate(self) -> None:
        """Add columns that a project DB created by an earlier milestone does not have."""
        cols = {row["name"] for row in self.conn.execute("PRAGMA table_info(claims)")}
        for name, ddl in (("verify_note", "TEXT"), ("verified_at", "TEXT")):
            if name not in cols:
                self.conn.execute(f"ALTER TABLE claims ADD COLUMN {name} {ddl}")
        claim_cols = {row["name"] for row in self.conn.execute("PRAGMA table_info(claims)")}
        for name, ddl in (("subquestion_id", "INTEGER"),
                          ("pass_no", "INTEGER NOT NULL DEFAULT 1")):
            if name not in claim_cols:
                self.conn.execute(f"ALTER TABLE claims ADD COLUMN {name} {ddl}")
        query_cols = {row["name"] for row in self.conn.execute("PRAGMA table_info(queries)")}
        if "pass_no" not in query_cols:
            self.conn.execute("ALTER TABLE queries ADD COLUMN pass_no INTEGER NOT NULL DEFAULT 1")
        if "status" not in query_cols:
            self.conn.execute("ALTER TABLE queries ADD COLUMN status TEXT NOT NULL DEFAULT 'done'")
        page_cols = {row["name"] for row in self.conn.execute("PRAGMA table_info(run_pages)")}
        if "rank" not in page_cols:
            self.conn.execute("ALTER TABLE run_pages ADD COLUMN rank INTEGER")
        if "pass_no" not in page_cols:
            self.conn.execute("ALTER TABLE run_pages ADD COLUMN pass_no INTEGER NOT NULL DEFAULT 1")
        chunk_cols = {row["name"] for row in self.conn.execute("PRAGMA table_info(chunks)")}
        added_claim_status = "claim_status" not in chunk_cols
        if added_claim_status:
            self.conn.execute(
                "ALTER TABLE chunks ADD COLUMN claim_status TEXT NOT NULL DEFAULT 'pending'"
            )
        if "claim_error" not in chunk_cols:
            self.conn.execute("ALTER TABLE chunks ADD COLUMN claim_error TEXT")
        if added_claim_status:
            self.conn.execute(
                "UPDATE chunks SET claim_status = 'complete' WHERE"
                " EXISTS (SELECT 1 FROM claims WHERE claims.source_chunk = chunks.id)"
                " OR page_id IN ("
                " SELECT p.id FROM pages p JOIN run_events e"
                " ON e.kind = 'log' AND e.phase = 'p4'"
                " AND instr(e.message, 'claims <- ' || substr(p.url, 1, 70)) > 0"
                ")"
            )
        self.conn.execute(
            "CREATE INDEX IF NOT EXISTS chunks_project_claim_status"
            " ON chunks(project, claim_status)"
        )

    def close(self) -> None:
        """Close every connection this store opened, on any thread."""
        with self._connections_lock:
            connections, self._connections = self._connections, []
        for conn in connections:
            try:
                conn.close()
            except sqlite3.Error:
                pass
        self._local = threading.local()

    # ---------------- caches ----------------
    def cache_get_llm(self, key: str) -> dict[str, Any] | None:
        row = self.conn.execute(
            "SELECT response_json FROM llm_cache WHERE key = ?", (key,)
        ).fetchone()
        if not row:
            return None
        self.conn.execute("UPDATE llm_cache SET hits = hits + 1 WHERE key = ?", (key,))
        try:
            data = json.loads(row["response_json"])
        except (TypeError, ValueError):
            return None
        return data if isinstance(data, dict) else None

    def cache_put_llm(self, key: str, model: str, response: dict[str, Any]) -> None:
        self.conn.execute(
            "INSERT OR REPLACE INTO llm_cache (key, model, response_json, created_at, hits)"
            " VALUES (?, ?, ?, ?, 0)",
            (key, model, json.dumps(response), now()),
        )

    def cache_get_embeddings(self, model: str, hashes: list[str]) -> dict[str, list[float]]:
        if not hashes:
            return {}
        found: dict[str, list[float]] = {}
        # Keep the parameter count well below SQLite's variable limit.
        for start in range(0, len(hashes), 200):
            chunk = hashes[start:start + 200]
            marks = ",".join("?" * len(chunk))
            rows = self.conn.execute(
                # marks is a string of "?" placeholders; hashes are bound values.
                f"SELECT text_sha, vector_json FROM embedding_cache"
                f" WHERE model = ? AND text_sha IN ({marks})",  # nosec B608
                [model, *chunk],
            ).fetchall()
            for row in rows:
                try:
                    vector = json.loads(row["vector_json"])
                except (TypeError, ValueError):
                    continue
                if isinstance(vector, list):
                    found[row["text_sha"]] = [float(x) for x in vector]
        return found

    def cache_put_embeddings(self, model: str, items: dict[str, list[float]]) -> None:
        if not items:
            return
        ts = now()
        self.conn.executemany(
            "INSERT OR REPLACE INTO embedding_cache"
            " (model, text_sha, vector_json, created_at) VALUES (?, ?, ?, ?)",
            [(model, sha, json.dumps(vector), ts) for sha, vector in items.items()],
        )

    def cache_stats(self) -> dict[str, int]:
        llm = self.conn.execute(
            "SELECT COUNT(*), COALESCE(SUM(hits), 0) FROM llm_cache"
        ).fetchone()
        emb = self.conn.execute("SELECT COUNT(*) FROM embedding_cache").fetchone()
        return {
            "llm_entries": int(llm[0] or 0),
            "llm_hits": int(llm[1] or 0),
            "embedding_entries": int(emb[0] or 0),
        }


    @staticmethod
    def now() -> str:
        return now()

    # ---------------- runs ----------------
    def new_run(self, project: str, question: str, config_json: dict | str) -> str:
        run_id = "r-" + datetime.now().strftime("%Y%m%d-%H%M%S") + "-" + uuid.uuid4().hex[:4]
        payload = config_json if isinstance(config_json, str) else json.dumps(config_json)
        ts = now()
        self.conn.execute(
            "INSERT INTO runs (run_id, project, question, status, phase, created_at, updated_at, config_json)"
            " VALUES (?,?,?,?,?,?,?,?)",
            (run_id, project, question, "running", "p0", ts, ts, payload),
        )
        self.conn.commit()
        return run_id

    def run(self, run_id: str) -> dict[str, Any] | None:
        row = self.conn.execute("SELECT * FROM runs WHERE run_id = ?", (run_id,)).fetchone()
        return dict(row) if row else None

    def latest_run(self, project: str | None = None) -> dict[str, Any] | None:
        if project:
            row = self.conn.execute(
                "SELECT * FROM runs WHERE project = ? ORDER BY created_at DESC LIMIT 1", (project,)
            ).fetchone()
        else:
            row = self.conn.execute("SELECT * FROM runs ORDER BY created_at DESC LIMIT 1").fetchone()
        return dict(row) if row else None

    def set_run(self, run_id: str, **fields: Any) -> None:
        if not fields:
            return
        fields["updated_at"] = now()
        cols = ", ".join(f"{k} = ?" for k in fields)
        # Column names come from internal keyword argument names; values are parameterized.
        self.conn.execute(f"UPDATE runs SET {cols} WHERE run_id = ?", (*fields.values(), run_id))  # nosec B608
        self.conn.commit()

    def set_phase(self, run_id: str, phase: str) -> None:
        self.set_run(run_id, phase=phase)

    def request_stop(self, run_id: str) -> bool:
        cur = self.conn.execute(
            "UPDATE runs SET stop_requested = 1, updated_at = ? WHERE run_id = ?", (now(), run_id)
        )
        self.conn.commit()
        return cur.rowcount > 0

    def stop_requested(self, run_id: str) -> bool:
        row = self.conn.execute("SELECT stop_requested FROM runs WHERE run_id = ?", (run_id,)).fetchone()
        return bool(row and row[0])

    # ---------------- subquestions ----------------
    def add_subquestions(self, run_id: str, items: Iterable[dict[str, Any]]) -> list[int]:
        ids: list[int] = []
        for i, item in enumerate(items):
            cur = self.conn.execute(
                "INSERT INTO subquestions (run_id, ordinal, question, queries_json) VALUES (?,?,?,?)",
                (run_id, i, item["question"], json.dumps(item.get("queries", []))),
            )
            ids.append(int(cur.lastrowid or 0))
        self.conn.commit()
        return ids

    def subquestions(self, run_id: str) -> list[dict[str, Any]]:
        rows = self.conn.execute(
            "SELECT * FROM subquestions WHERE run_id = ? ORDER BY ordinal", (run_id,)
        ).fetchall()
        out = []
        for r in rows:
            d = dict(r)
            d["queries"] = json.loads(d.pop("queries_json") or "[]")
            out.append(d)
        return out

    def add_query(self, run_id: str, subquestion_id: int | None, q: str, backend: str, n: int,
                  *, pass_no: int = 1, status: str = "done") -> int:
        cur = self.conn.execute(
            "INSERT INTO queries (run_id, subquestion_id, q, backend, n_results, pass_no,"
            " status, created_at) VALUES (?,?,?,?,?,?,?,?)",
            (run_id, subquestion_id, q, backend, n, pass_no, status, now()),
        )
        self.conn.commit()
        return int(cur.lastrowid or 0)

    def planned_queries(self, run_id: str, pass_no: int) -> list[dict[str, Any]]:
        rows = self.conn.execute(
            "SELECT * FROM queries WHERE run_id = ? AND pass_no = ? AND status = 'planned'"
            " ORDER BY id",
            (run_id, pass_no),
        ).fetchall()
        return [dict(r) for r in rows]

    def finish_query(self, query_id: int, backend: str, n_results: int) -> None:
        self.conn.execute(
            "UPDATE queries SET backend = ?, n_results = ?, status = 'done' WHERE id = ?",
            (backend, n_results, query_id),
        )
        self.conn.commit()

    def run_queries(self, run_id: str) -> list[dict[str, Any]]:
        return [dict(r) for r in self.conn.execute(
            "SELECT * FROM queries WHERE run_id = ? ORDER BY id", (run_id,)
        ).fetchall()]

    # ---------------- pages ----------------
    def upsert_page(self, project: str, url: str, canon_url: str, domain: str, tier: int,
                    title: str | None = None) -> tuple[int, bool]:
        row = self.conn.execute(
            "SELECT id FROM pages WHERE project = ? AND canon_url = ?", (project, canon_url)
        ).fetchone()
        if row:
            return int(row["id"]), False
        cur = self.conn.execute(
            "INSERT INTO pages (project, url, canon_url, domain, tier, title, status, first_seen_at)"
            " VALUES (?,?,?,?,?,?, 'new', ?)",
            (project, url, canon_url, domain, tier, title, now()),
        )
        self.conn.commit()
        return int(cur.lastrowid or 0), True

    def page(self, page_id: int) -> dict[str, Any] | None:
        row = self.conn.execute("SELECT * FROM pages WHERE id = ?", (page_id,)).fetchone()
        return dict(row) if row else None

    def set_page(self, page_id: int, **fields: Any) -> None:
        if not fields:
            return
        cols = ", ".join(f"{k} = ?" for k in fields)
        # Column names come from internal keyword argument names; values are parameterized.
        self.conn.execute(f"UPDATE pages SET {cols} WHERE id = ?", (*fields.values(), page_id))  # nosec B608
        self.conn.commit()

    def link_run_page(self, run_id: str, page_id: int, state: str, reason: str | None = None,
                      rank: int | None = None, *, pass_no: int = 1) -> None:
        self.conn.execute(
            "INSERT INTO run_pages (run_id, page_id, state, reason, rank, pass_no)"
            " VALUES (?,?,?,?,?,?)"
            " ON CONFLICT(run_id, page_id) DO UPDATE SET state = CASE"
            " WHEN run_pages.state IN ('fetched', 'duplicate', 'rejected')"
            " AND excluded.state IN ('candidate', 'known') THEN run_pages.state"
            " ELSE excluded.state END,"
            " reason = CASE WHEN run_pages.state IN ('fetched', 'duplicate', 'rejected')"
            " AND excluded.state IN ('candidate', 'known') THEN run_pages.reason"
            " ELSE excluded.reason END,"
            " rank = CASE WHEN run_pages.rank IS NULL THEN excluded.rank"
            " WHEN excluded.rank IS NULL THEN run_pages.rank"
            " ELSE MIN(run_pages.rank, excluded.rank) END,"
            " pass_no = CASE WHEN excluded.state IN ('fetched', 'duplicate', 'rejected')"
            " THEN excluded.pass_no ELSE MIN(run_pages.pass_no, excluded.pass_no) END",
            (run_id, page_id, state, reason, rank, pass_no),
        )
        self.conn.commit()

    def link_run_page_subquestion(self, run_id: str, page_id: int, subquestion_id: int,
                                  pass_no: int = 1) -> None:
        self.conn.execute(
            "INSERT INTO run_page_subquestions (run_id, page_id, subquestion_id, pass_no)"
            " VALUES (?,?,?,?) ON CONFLICT(run_id, page_id, subquestion_id) DO NOTHING",
            (run_id, page_id, subquestion_id, pass_no),
        )
        self.conn.commit()

    def add_event(self, run_id: str, kind: str, message: str, *, phase: str | None = None,
                  duration_ms: int = 0, attributes: dict[str, Any] | None = None) -> int:
        cur = self.conn.execute(
            "INSERT INTO run_events (run_id, ts, kind, phase, message, duration_ms, attributes_json)"
            " VALUES (?,?,?,?,?,?,?)",
            (run_id, now(), kind, phase, message, duration_ms,
             json.dumps(attributes or {}, default=str)),
        )
        self.conn.commit()
        return int(cur.lastrowid or 0)

    def events(self, run_id: str, *, after: int = 0, limit: int = 200) -> list[dict[str, Any]]:
        rows = self.conn.execute(
            "SELECT * FROM run_events WHERE run_id = ? AND id > ? ORDER BY id LIMIT ?",
            (run_id, after, max(1, min(limit, 1000))),
        ).fetchall()
        out = []
        for row in rows:
            item = dict(row)
            item["attributes"] = json.loads(item.pop("attributes_json") or "{}")
            out.append(item)
        return out

    def candidates(self, run_id: str, limit: int | None = None) -> list[dict[str, Any]]:
        sql = (
            "SELECT p.* FROM pages p JOIN run_pages rp ON rp.page_id = p.id"
            " WHERE rp.run_id = ? AND rp.state = 'candidate'"
            " ORDER BY p.tier ASC, p.id ASC"
        )
        if limit:
            sql += f" LIMIT {int(limit)}"
        return [dict(r) for r in self.conn.execute(sql, (run_id,)).fetchall()]

    def run_pages(self, run_id: str) -> dict[str, list[dict[str, Any]]]:
        rows = self.conn.execute(
            "SELECT p.*, rp.state AS run_state, rp.reason AS run_reason, rp.rank AS rank,"
            " rp.pass_no AS pass_no"
            " FROM run_pages rp JOIN pages p ON p.id = rp.page_id WHERE rp.run_id = ?",
            (run_id,),
        ).fetchall()
        out: dict[str, list[dict[str, Any]]] = {}
        for r in rows:
            out.setdefault(r["run_state"], []).append(dict(r))
        return out

    def pages_ingested(self, run_id: str) -> int:
        row = self.conn.execute(
            "SELECT COUNT(*) FROM run_pages WHERE run_id = ? AND state = 'fetched'", (run_id,)
        ).fetchone()
        return int(row[0])

    def project_pages(self, project: str, statuses: Iterable[str] | None = None) -> list[dict[str, Any]]:
        sql = "SELECT * FROM pages WHERE project = ?"
        args: list[Any] = [project]
        status_list = list(statuses) if statuses is not None else []
        if status_list:
            marks = ",".join("?" * len(status_list))
            sql += f" AND status IN ({marks})"
            args.extend(status_list)
        return [dict(r) for r in self.conn.execute(sql, args).fetchall()]

    def hashes(self, project: str) -> list[tuple[int, int]]:
        rows = self.conn.execute(
            "SELECT id, simhash FROM pages WHERE project = ? AND simhash IS NOT NULL", (project,)
        ).fetchall()
        return [(int(r["id"]), int(r["simhash"], 16)) for r in rows if r["simhash"]]

    # ---------------- chunks ----------------
    def add_chunk(self, project: str, page_id: int, idx: int, text: str, sha: str, tokens: int) -> int:
        cur = self.conn.execute(
            "INSERT OR IGNORE INTO chunks (project, page_id, idx, text, sha, tokens, created_at)"
            " VALUES (?,?,?,?,?,?,?)",
            (project, page_id, idx, text, sha, tokens, now()),
        )
        self.conn.commit()
        return int(cur.lastrowid or 0)

    def chunks_for_page(self, page_id: int) -> list[dict[str, Any]]:
        rows = self.conn.execute(
            "SELECT * FROM chunks WHERE page_id = ? ORDER BY idx", (page_id,)
        ).fetchall()
        return [dict(r) for r in rows]

    def chunk(self, chunk_id: int) -> dict[str, Any] | None:
        row = self.conn.execute("SELECT * FROM chunks WHERE id = ?", (chunk_id,)).fetchone()
        return dict(row) if row else None

    # ---------------- ledger ----------------
    def log(self, run_id: str, kind: str, *, model: str | None = None, phase: str | None = None,
            in_tokens: int = 0, out_tokens: int = 0, wall_ms: int = 0, ok: bool = True,
            note: str | None = None) -> None:
        self.conn.execute(
            "INSERT INTO budget_ledger (run_id, ts, kind, model, phase, in_tokens, out_tokens, wall_ms, ok, note)"
            " VALUES (?,?,?,?,?,?,?,?,?,?)",
            (run_id, now(), kind, model, phase, in_tokens, out_tokens, wall_ms, 1 if ok else 0, note),
        )
        self.conn.commit()

    def totals(self, run_id: str) -> dict[str, int]:
        row = self.conn.execute(
            "SELECT COALESCE(SUM(in_tokens),0) AS tin, COALESCE(SUM(out_tokens),0) AS tout,"
            " COALESCE(SUM(wall_ms),0) AS wall, COUNT(*) AS calls"
            " FROM budget_ledger WHERE run_id = ?",
            (run_id,),
        ).fetchone()
        return {"in": int(row["tin"]), "out": int(row["tout"]), "wall_ms": int(row["wall"]),
                "calls": int(row["calls"])}

    # ---------------- budget reservations ----------------
    def reserve_tokens(self, run_id: str, est_in: int, est_out: int, phase: str,
                       cap: int) -> int | None:
        """Atomically reserve an estimated call cost.

        Returns the reservation id, or ``None`` when spent + reserved + this estimate would
        exceed ``cap``. ``BEGIN IMMEDIATE`` takes the write lock before the read, so two
        threads cannot both observe the same headroom.
        """
        conn = self.conn
        try:
            conn.execute("BEGIN IMMEDIATE")
            spent = conn.execute(
                "SELECT COALESCE(SUM(in_tokens + out_tokens), 0)"
                " FROM budget_ledger WHERE run_id = ?",
                (run_id,),
            ).fetchone()[0]
            reserved = conn.execute(
                "SELECT COALESCE(SUM(est_in + est_out), 0)"
                " FROM budget_reservations WHERE run_id = ?",
                (run_id,),
            ).fetchone()[0]
            if int(spent) + int(reserved) + est_in + est_out > cap:
                conn.rollback()
                return None
            cur = conn.execute(
                "INSERT INTO budget_reservations (run_id, phase, est_in, est_out, created_at)"
                " VALUES (?,?,?,?,?)",
                (run_id, phase, est_in, est_out, now()),
            )
            conn.commit()
            return int(cur.lastrowid or 0)
        except sqlite3.Error:
            conn.rollback()
            raise

    def release_reservation(self, reservation_id: int | None) -> None:
        if not reservation_id:
            return
        self.conn.execute(
            "DELETE FROM budget_reservations WHERE id = ?", (reservation_id,)
        )

    def reserved_tokens(self, run_id: str) -> int:
        row = self.conn.execute(
            "SELECT COALESCE(SUM(est_in + est_out), 0) FROM budget_reservations"
            " WHERE run_id = ?",
            (run_id,),
        ).fetchone()
        return int(row[0])


    # ---------------- reporting ----------------
    def counts(self, run_id: str) -> dict[str, Any]:
        run = self.run(run_id) or {}
        by_state: dict[str, int] = {}
        for state, items in self.run_pages(run_id).items():
            by_state[state] = len(items)
        chunks = self.conn.execute(
            "SELECT COUNT(*) FROM chunks c JOIN run_pages rp ON rp.page_id = c.page_id"
            " WHERE rp.run_id = ? AND rp.state = 'fetched'", (run_id,)
        ).fetchone()[0]
        verified_claims = self.conn.execute(
            "SELECT COUNT(*) FROM claims WHERE run_id = ? AND status = 'verified'", (run_id,)
        ).fetchone()[0]
        return {
            "run_id": run_id,
            "status": run.get("status"),
            "phase": run.get("phase"),
            "pages": by_state,
            "chunks": int(chunks),
            "claims": int(verified_claims),
            "totals": self.totals(run_id),
        }

    def inspect_rows(self, run_id: str, what: str) -> list[dict[str, Any]]:
        if what == "pages":
            rows = self.conn.execute(
                "SELECT p.id, p.url, p.tier, p.status, rp.state, COALESCE(rp.reason, p.reason) AS reason,"
                " p.chars, p.published_date FROM run_pages rp JOIN pages p ON p.id = rp.page_id"
                " WHERE rp.run_id = ? ORDER BY p.id", (run_id,)
            ).fetchall()
        elif what == "chunks":
            rows = self.conn.execute(
                "SELECT c.id, c.page_id, c.idx, c.tokens, p.url FROM chunks c"
                " JOIN run_pages rp ON rp.page_id = c.page_id JOIN pages p ON p.id = c.page_id"
                " WHERE rp.run_id = ? ORDER BY c.page_id, c.idx", (run_id,)
            ).fetchall()
        elif what == "claims":
            rows = self.conn.execute(
                "SELECT * FROM claims WHERE run_id = ? ORDER BY id", (run_id,)
            ).fetchall()
        else:
            rows = self.conn.execute(
                "SELECT * FROM budget_ledger WHERE run_id = ? ORDER BY id", (run_id,)
            ).fetchall()
        return [dict(r) for r in rows]

def database_schema_version(db_path: str | Path) -> int:
    path = Path(db_path)
    if not path.exists():
        return 0
    with closing(sqlite3.connect(path)) as conn:
        try:
            return int(conn.execute("PRAGMA user_version").fetchone()[0])
        except sqlite3.Error:
            return 0


def migrate_database(db_path: str | Path) -> dict[str, Any]:
    """Open a project database through Store (idempotent migrations) and report changes."""
    path = Path(db_path)
    existed = path.exists()
    before = database_schema_version(path)
    store = Store(path)
    try:
        after = int(store.conn.execute("PRAGMA user_version").fetchone()[0])
        applied = list(store.migrations_applied)
    finally:
        store.close()
    return {
        "path": str(path),
        "from": before,
        "to": after,
        "created": not existed,
        "changed": before != after,
        "migrations": applied,
    }
