"""SQLite state: runs, subquestions, pages, chunks, ledger, claim/graph tables."""

from __future__ import annotations

import json
import sqlite3
import uuid
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable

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
  PRIMARY KEY (run_id, page_id)
);

CREATE TABLE IF NOT EXISTS chunks (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  project TEXT NOT NULL,
  page_id INTEGER NOT NULL,
  idx INTEGER NOT NULL,
  text TEXT NOT NULL,
  sha TEXT,
  tokens INTEGER DEFAULT 0,
  created_at TEXT,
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
"""


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class Store:
    def __init__(self, db_path: str | Path):
        self.path = Path(db_path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(self.path, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA journal_mode=WAL")
        self.conn.execute("PRAGMA synchronous=NORMAL")
        self.conn.execute("PRAGMA foreign_keys=ON")
        with closing(self.conn.cursor()) as cur:
            cur.executescript(SCHEMA)
        self.conn.commit()

    def close(self) -> None:
        self.conn.close()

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
        self.conn.execute(f"UPDATE runs SET {cols} WHERE run_id = ?", (*fields.values(), run_id))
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
            ids.append(int(cur.lastrowid))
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

    def add_query(self, run_id: str, subquestion_id: int | None, q: str, backend: str, n: int) -> None:
        self.conn.execute(
            "INSERT INTO queries (run_id, subquestion_id, q, backend, n_results, created_at) VALUES (?,?,?,?,?,?)",
            (run_id, subquestion_id, q, backend, n, now()),
        )
        self.conn.commit()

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
        return int(cur.lastrowid), True

    def page(self, page_id: int) -> dict[str, Any] | None:
        row = self.conn.execute("SELECT * FROM pages WHERE id = ?", (page_id,)).fetchone()
        return dict(row) if row else None

    def set_page(self, page_id: int, **fields: Any) -> None:
        if not fields:
            return
        cols = ", ".join(f"{k} = ?" for k in fields)
        self.conn.execute(f"UPDATE pages SET {cols} WHERE id = ?", (*fields.values(), page_id))
        self.conn.commit()

    def link_run_page(self, run_id: str, page_id: int, state: str, reason: str | None = None) -> None:
        self.conn.execute(
            "INSERT INTO run_pages (run_id, page_id, state, reason) VALUES (?,?,?,?)"
            " ON CONFLICT(run_id, page_id) DO UPDATE SET state = excluded.state, reason = excluded.reason",
            (run_id, page_id, state, reason),
        )
        self.conn.commit()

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
            "SELECT p.*, rp.state AS run_state, rp.reason AS run_reason"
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
        if statuses:
            marks = ",".join("?" * len(list(statuses)))
            sql += f" AND status IN ({marks})"
            args.extend(statuses)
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
        return {
            "run_id": run_id,
            "status": run.get("status"),
            "phase": run.get("phase"),
            "pages": by_state,
            "chunks": int(chunks),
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
