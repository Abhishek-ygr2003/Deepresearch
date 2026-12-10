"""dr CLI — research, resume, status, inspect, stop, promote, projects."""

from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from contextlib import closing
from datetime import datetime
from pathlib import Path
from typing import Any

from .budget import Gate
from .config import Config, apply_override, load_config
from .pipeline import execute
from .projects import ProjectPaths, library_paths, list_projects, project_paths, slugify
from .store import Store

HELP = """\
dr — local deep research on LM Studio models

  dr research -c run.yaml [--project P] [--update] [--question Q] [--set key=value]
  dr resume <run_id>
  dr status [run_id]
  dr inspect <run_id> --pages|--chunks|--claims|--ledger
  dr stop <run_id>
  dr promote <claim_id...> [--from P] [--to library]
  dr projects
"""


# ---------------------------------------------------------------- helpers
def _find_run(data_dir: str, run_id: str) -> ProjectPaths | None:
    for paths in list_projects(data_dir):
        if not paths.db.exists():
            continue
        row = None
        try:
            with closing(sqlite3.connect(paths.db)) as con:
                row = con.execute("SELECT run_id FROM runs WHERE run_id = ?", (run_id,)).fetchone()
        except sqlite3.Error:
            row = None
        if row:
            return paths
    return None


def _run_config(run: dict[str, Any]) -> Config:
    return Config.model_validate(json.loads(run["config_json"]))


def _print_status(run: dict[str, Any], store: Store) -> None:
    cfg = _run_config(run)
    started = datetime.fromisoformat(run["created_at"])
    gate = Gate(store, run["run_id"], cfg.budget, started)
    snap = gate.snapshot()
    counts = store.counts(run["run_id"])
    print(f"run       {run['run_id']}  [{run['status']}]")
    print(f"project   {run['project']}")
    print(f"question  {run['question']}")
    print(f"phase     {run['phase']}")
    print(f"elapsed   {snap['elapsed_min']} min / {snap['caps']['wall_clock_min']} "
          f"({snap['ratio'] * 100:.0f}% of tightest cap)")
    print(f"pages     {counts['pages'].get('fetched', 0)} ingested / "
          f"{counts['pages'].get('duplicate', 0)} duplicate / "
          f"{counts['pages'].get('rejected', 0)} rejected")
    print(f"chunks    {counts['chunks']}")
    print(f"tokens    {snap['tokens_in'] + snap['tokens_out']:,} "
          f"({snap['calls']} calls)")
    if run["stop_requested"]:
        print("stop      requested (honoured at the next phase boundary)")


def _print_rows(rows: list[dict[str, Any]]) -> None:
    if not rows:
        print("(no rows)")
        return
    for row in rows:
        print(json.dumps(row, default=str, ensure_ascii=False))


# ---------------------------------------------------------------- commands
def cmd_research(args: argparse.Namespace) -> int:
    cfg = load_config(args.config, args.overrides)
    if args.question:
        cfg.run.question = args.question
    if args.project:
        cfg.run.project = args.project
    if args.update:
        cfg.run.update = True
    cfg.run.project = slugify(cfg.run.project)
    if args.data_dir:
        cfg.paths.data_dir = args.data_dir
    if not cfg.run.question.strip():
        print("error: no question — pass --question or set run.question in the config", file=sys.stderr)
        return 2

    paths = project_paths(cfg.paths.data_dir, cfg.run.project)
    store = Store(paths.db)
    if cfg.run.update:
        previous = store.latest_run(slugify(cfg.run.project))
        if previous:
            print(f"update mode: building on project corpus ({previous['run_id']} was the last run)")
    run_id = store.new_run(cfg.run.project, cfg.run.question, cfg.model_dump())
    print(f"run {run_id}  project={slugify(cfg.run.project)}")
    summary = execute(cfg, paths, run_id, store)
    _finish(summary)
    return 0 if summary["status"] in ("done", "stopped", "budget_stopped") else 1


def cmd_resume(args: argparse.Namespace) -> int:
    data_dir = args.data_dir
    paths = _find_run(data_dir, args.run_id)
    if not paths:
        print(f"error: run {args.run_id} not found under {data_dir}", file=sys.stderr)
        return 2
    store = Store(paths.db)
    run = store.run(args.run_id)
    cfg = _run_config(run)
    for item in args.overrides:
        apply_override(cfg, item)
    print(f"resuming {args.run_id} at {run['phase']}")
    summary = execute(cfg, paths, args.run_id, store)
    _finish(summary)
    return 0 if summary["status"] in ("done", "stopped", "budget_stopped") else 1


def cmd_status(args: argparse.Namespace) -> int:
    if args.run_id:
        paths = _find_run(args.data_dir, args.run_id)
        if not paths:
            print(f"error: run {args.run_id} not found", file=sys.stderr)
            return 2
        store = Store(paths.db)
        _print_status(store.run(args.run_id), store)
        return 0
    projects = list_projects(args.data_dir)
    if not projects:
        print("no projects yet — run `dr research`")
        return 0
    for paths in projects:
        if not paths.db.exists():
            continue
        store = Store(paths.db)
        run = store.latest_run(paths.name)
        if run:
            _print_status(run, store)
            print()
    return 0


def cmd_inspect(args: argparse.Namespace) -> int:
    paths = _find_run(args.data_dir, args.run_id)
    if not paths:
        print(f"error: run {args.run_id} not found", file=sys.stderr)
        return 2
    store = Store(paths.db)
    what = "ledger"
    for name in ("pages", "chunks", "claims", "ledger"):
        if getattr(args, name):
            what = name
    rows = store.inspect_rows(args.run_id, what)
    _print_rows(rows)
    print(f"\n{len(rows)} {what} rows", file=sys.stderr)
    return 0


def cmd_stop(args: argparse.Namespace) -> int:
    paths = _find_run(args.data_dir, args.run_id)
    if not paths:
        print(f"error: run {args.run_id} not found", file=sys.stderr)
        return 2
    store = Store(paths.db)
    if store.request_stop(args.run_id):
        print(f"stop requested for {args.run_id} — honoured at the next phase boundary")
        return 0
    print(f"error: {args.run_id} not found in {paths.name}", file=sys.stderr)
    return 2


def cmd_promote(args: argparse.Namespace) -> int:
    if not args.claim_ids:
        print("error: pass one or more claim ids", file=sys.stderr)
        return 2
    ids = [int(x) for x in args.claim_ids]
    marks = ",".join("?" * len(ids))
    found: list[tuple[str, dict[str, Any]]] = []
    for paths in list_projects(args.data_dir):
        if not paths.db.exists() or (args.from_project and paths.name != slugify(args.from_project)):
            continue
        con = sqlite3.connect(paths.db)
        con.row_factory = sqlite3.Row
        try:
            rows = con.execute(f"SELECT * FROM claims WHERE id IN ({marks})", ids).fetchall()
        except sqlite3.Error:
            rows = []
        finally:
            con.close()
        found.extend((paths.name, dict(r)) for r in rows)

    if not found:
        print("error: no matching claims found", file=sys.stderr)
        return 2

    library = library_paths(args.data_dir)
    store = Store(library.db)
    promoted = 0
    for project, claim in found:
        exists = store.conn.execute(
            "SELECT id FROM claims WHERE project = ? AND evidence_id IS ? AND subject IS ? AND object IS ?",
            (project, claim.get("evidence_id"), claim.get("subject"), claim.get("object")),
        ).fetchone()
        if exists:
            continue
        store.conn.execute(
            "INSERT INTO claims (project, run_id, subject, predicate, object, quote, kind, confidence,"
            " source_page, source_chunk, evidence_id, status, contested, created_at)"
            " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (project, claim.get("run_id"), claim.get("subject"), claim.get("predicate"),
             claim.get("object"), claim.get("quote"), claim.get("kind"), claim.get("confidence"),
             claim.get("source_page"), claim.get("source_chunk"), claim.get("evidence_id"),
             claim.get("status"), claim.get("contested"), claim.get("created_at")),
        )
        promoted += 1
    store.conn.commit()
    print(f"promoted {promoted} claim(s) into {library.db} "
          f"(provenance kept: source page, quote, evidence id)")
    return 0


def cmd_projects(args: argparse.Namespace) -> int:
    projects = list_projects(args.data_dir)
    if not projects:
        print("no projects yet — run `dr research`")
        return 0
    print(f"{'PROJECT':24} {'RUNS':>5} {'PAGES':>6} {'CHUNKS':>7}  LAST RUN")
    for paths in projects:
        if not paths.db.exists():
            print(f"{paths.name:24} {'0':>5} {'0':>6} {'0':>7}  -")
            continue
        store = Store(paths.db)
        runs = store.conn.execute("SELECT COUNT(*) FROM runs").fetchone()[0]
        pages = store.conn.execute(
            "SELECT COUNT(*) FROM pages WHERE status = 'fetched'").fetchone()[0]
        chunks = store.conn.execute("SELECT COUNT(*) FROM chunks").fetchone()[0]
        last = store.latest_run(paths.name)
        print(f"{paths.name:24} {runs:>5} {pages:>6} {chunks:>7}  "
              f"{(last or {}).get('created_at', '-')}")
    return 0


def _finish(summary: dict[str, Any]) -> None:
    counts = summary["counts"]
    print()
    print(f"status   {summary['status']}")
    print(f"pages    {counts['fetched']} ingested, {counts['duplicates']} duplicate, "
          f"{counts['rejected']} rejected")
    print(f"chunks   {counts['chunks']} ({counts['vectors']} vectors)")
    print(f"output   {summary.get('project_dir', '-')}/{summary['run_id']}/")


# ---------------------------------------------------------------- parser
def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="dr", description="Local deep research on LM Studio models.")
    parser.add_argument("--data-dir", default=None, help="override paths.data_dir (default: data)")
    sub = parser.add_subparsers(dest="cmd")

    p = sub.add_parser("research", help="start a run")
    p.add_argument("-c", "--config", default="run.yaml")
    p.add_argument("-q", "--question")
    p.add_argument("--project")
    p.add_argument("--update", action="store_true", help="build on this project's existing corpus")
    p.add_argument("--set", action="append", default=[], dest="overrides", metavar="KEY=VALUE")
    p.set_defaults(func=cmd_research)

    p = sub.add_parser("resume", help="continue a run from its last checkpoint")
    p.add_argument("run_id")
    p.add_argument("--set", action="append", default=[], dest="overrides", metavar="KEY=VALUE")
    p.set_defaults(func=cmd_resume)

    p = sub.add_parser("status", help="show run progress and budget")
    p.add_argument("run_id", nargs="?")
    p.set_defaults(func=cmd_status)

    p = sub.add_parser("inspect", help="dump stored rows")
    p.add_argument("run_id")
    for flag in ("pages", "chunks", "claims", "ledger"):
        p.add_argument(f"--{flag}", action="store_true")
    p.set_defaults(func=cmd_inspect)

    p = sub.add_parser("stop", help="ask a run to stop at the next checkpoint")
    p.add_argument("run_id")
    p.set_defaults(func=cmd_stop)

    p = sub.add_parser("promote", help="copy claims into the shared library")
    p.add_argument("claim_ids", nargs="+")
    p.add_argument("--from", dest="from_project")
    p.add_argument("--to", default="library")
    p.set_defaults(func=cmd_promote)

    p = sub.add_parser("projects", help="list projects")
    p.set_defaults(func=cmd_projects)
    return parser


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        try:  # claims carry superscripts and dashes; cp1252 consoles choke on them
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass
    argv = list(sys.argv[1:] if argv is None else argv)
    parser = build_parser()
    args = parser.parse_args(argv)
    if not getattr(args, "cmd", None):
        print(HELP)
        return 0
    args.data_dir = args.data_dir or "data"
    try:
        return int(args.func(args))
    except KeyboardInterrupt:
        print("\ninterrupted", file=sys.stderr)
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
