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
from .config import Config, apply_override, load_config, migrate_persisted_config
from .doctor import FAIL, format_checks, run_checks, summarize
from .evaluate import evaluate_run, load_benchmark
from .init_cmd import BACKEND_URLS, PRESETS, build_config, write_config
from .pipeline import execute
from .projects import ProjectPaths, library_paths, list_projects, project_paths, slugify
from .store import Store

HELP = """\
dr — local deep research on LM Studio / Ollama / OpenAI-compatible models

  dr init [--backend lmstudio|ollama|vllm|openai|openrouter] [--preset quick|balanced|deep]
  dr doctor [--offline]
  dr models [-c run.yaml]
  dr research -c run.yaml [--project P] [--update] [--no-cache] [--question Q] [--set key=value]
  dr resume <run_id>
  dr status [run_id]
  dr inspect <run_id> --pages|--chunks|--claims|--ledger
  dr export <run_id> --format pdf|docx|pptx|md [-o PATH]
  dr stop <run_id>
  dr promote <claim_id...> [--from P] [--to library]
  dr projects
  dr evaluate <run_id> [--benchmark evals/benchmark.jsonl]
  dr migrate [-c run.yaml] [--json]
  dr prompts [--show ROLE] [--task TASK] [--export DIR] [--json]
  dr ui -c run.yaml [--host 127.0.0.1] [--port 8765]
  dr serve -c run.yaml [--host 127.0.0.1] [--port 8765] [--api-only]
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
    data = migrate_persisted_config(json.loads(run["config_json"]))
    return Config.model_validate(data)


def _missing_models(cfg: Config) -> list[str]:
    """Configured role IDs missing from the endpoint, or [] when it is unreachable."""
    from .llm import LLM, LLMError

    llm = LLM(cfg.models)
    try:
        available = set(llm.models())
    except LLMError:
        return []
    finally:
        llm.close()
    roles = {
        "planner": cfg.models.planner,
        "extractor": cfg.models.extractor,
        "writer": cfg.models.writer,
        "verifier": cfg.models.verifier,
        "embedder": cfg.models.embedder,
    }
    missing = []
    for role, model in roles.items():
        override = cfg.models.role_overrides.get(role)
        if override is not None and override.base_url:
            continue
        if not model or model not in available:
            missing.append(f"{role}={model or '(not configured)'}")
    return missing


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
          f"({snap['calls']} calls, {snap['tokens_reserved']:,} reserved)")
    cache = store.cache_stats()
    if cache["llm_entries"] or cache["embedding_entries"]:
        print(f"cache     {cache['llm_entries']} chat entries ({cache['llm_hits']} hits), "
              f"{cache['embedding_entries']} embedding vectors")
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
    if getattr(args, "no_cache", False):
        cfg.cache.enabled = False
    cfg.run.project = slugify(cfg.run.project)
    if args.data_dir:
        cfg.paths.data_dir = args.data_dir
    if not cfg.run.question.strip():
        print("error: no question — pass --question or set run.question in the config", file=sys.stderr)
        return 2

    if args.config and Path(args.config).exists():
        missing = _missing_models(cfg)
        if missing:
            print(f"error: configured model(s) not available at {cfg.models.base_url}: "
                  + ", ".join(missing), file=sys.stderr)
            print("fix: run `dr models -c " + str(args.config) + "` to list endpoint IDs, "
                  "then update models.* or run `dr init`.", file=sys.stderr)
            return 2

    paths = project_paths(cfg.paths.data_dir, cfg.run.project)
    with closing(Store(paths.db)) as store:
        if cfg.run.update:
            previous = store.latest_run(slugify(cfg.run.project))
            if previous:
                print(f"update mode: building on project corpus "
                      f"({previous['run_id']} was the last run)")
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
    with closing(Store(paths.db)) as store:
        run = store.run(args.run_id)
        if run is None:
            print(f"error: run {args.run_id} not found in {paths.db}", file=sys.stderr)
            return 2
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
        with closing(Store(paths.db)) as store:
            run = store.run(args.run_id)
            if run is None:
                print(f"error: run {args.run_id} not found in {paths.db}", file=sys.stderr)
                return 2
            _print_status(run, store)
        return 0
    projects = list_projects(args.data_dir)
    if not projects:
        print("no projects yet — run `dr research`")
        return 0
    for paths in projects:
        if not paths.db.exists():
            continue
        with closing(Store(paths.db)) as store:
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
    what = "ledger"
    for name in ("pages", "chunks", "claims", "ledger"):
        if getattr(args, name):
            what = name
    with closing(Store(paths.db)) as store:
        rows = store.inspect_rows(args.run_id, what)
    _print_rows(rows)
    print(f"\n{len(rows)} {what} rows", file=sys.stderr)
    return 0


def cmd_stop(args: argparse.Namespace) -> int:
    paths = _find_run(args.data_dir, args.run_id)
    if not paths:
        print(f"error: run {args.run_id} not found", file=sys.stderr)
        return 2
    with closing(Store(paths.db)) as store:
        requested = store.request_stop(args.run_id)
    if requested:
        print(f"stop requested for {args.run_id} — honoured at the next phase boundary")
        return 0
    print(f"error: {args.run_id} not found in {paths.name}", file=sys.stderr)
    return 2


def cmd_promote(args: argparse.Namespace) -> int:
    if not args.claim_ids:
        print("error: pass one or more claim ids", file=sys.stderr)
        return 2
    try:
        ids = [int(x) for x in args.claim_ids]
    except ValueError:
        print("error: claim ids must be integers", file=sys.stderr)
        return 2
    marks = ",".join("?" * len(ids))
    found: list[tuple[str, dict[str, Any]]] = []
    for paths in list_projects(args.data_dir):
        if not paths.db.exists() or (args.from_project and paths.name != slugify(args.from_project)):
            continue
        con = sqlite3.connect(paths.db)
        con.row_factory = sqlite3.Row
        try:
            # marks is a string of "?" placeholders; ids are bound values.
            rows = con.execute(
                f"SELECT * FROM claims WHERE id IN ({marks})",  # nosec B608
                ids,
            ).fetchall()
        except sqlite3.Error:
            rows = []
        finally:
            con.close()
        found.extend((paths.name, dict(r)) for r in rows)

    if not found:
        print("error: no matching claims found", file=sys.stderr)
        return 2

    target = (library_paths(args.data_dir) if args.to == "library"
              else project_paths(args.data_dir, args.to))
    promoted = 0
    with closing(Store(target.db)) as store:
        for project, claim in found:
            exists = store.conn.execute(
                "SELECT id FROM claims WHERE project = ? AND evidence_id IS ?"
                " AND subject IS ? AND object IS ?",
                (project, claim.get("evidence_id"), claim.get("subject"), claim.get("object")),
            ).fetchone()
            if exists:
                continue
            store.conn.execute(
                "INSERT INTO claims (project, run_id, subject, predicate, object, quote, kind,"
                " confidence, source_page, source_chunk, evidence_id, status, contested,"
                " created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (project, claim.get("run_id"), claim.get("subject"), claim.get("predicate"),
                 claim.get("object"), claim.get("quote"), claim.get("kind"),
                 claim.get("confidence"), claim.get("source_page"), claim.get("source_chunk"),
                 claim.get("evidence_id"), claim.get("status"), claim.get("contested"),
                 claim.get("created_at")),
            )
            promoted += 1
        store.conn.commit()
    print(f"promoted {promoted} claim(s) into {target.db} "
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
        with closing(Store(paths.db)) as store:
            runs = store.conn.execute("SELECT COUNT(*) FROM runs").fetchone()[0]
            pages = store.conn.execute(
                "SELECT COUNT(*) FROM pages WHERE status = 'fetched'").fetchone()[0]
            chunks = store.conn.execute("SELECT COUNT(*) FROM chunks").fetchone()[0]
            last = store.latest_run(paths.name)
        print(f"{paths.name:24} {runs:>5} {pages:>6} {chunks:>7}  "
              f"{(last or {}).get('created_at', '-')}")
    return 0


def cmd_evaluate(args: argparse.Namespace) -> int:
    paths = _find_run(args.data_dir, args.run_id)
    if not paths:
        print(f"error: run {args.run_id} not found under {args.data_dir}", file=sys.stderr)
        return 2
    store = Store(paths.db)
    run = store.run(args.run_id)
    if run is None:
        print(f"error: run {args.run_id} not found in {paths.db}", file=sys.stderr)
        store.close()
        return 2
    try:
        cases = load_benchmark(args.benchmark)
        question = " ".join((run["question"] or "").split()).casefold()
        matching = [
            case for case in cases
            if case.get("run_id") == args.run_id
            or " ".join(case.get("question", "").split()).casefold() == question
        ]
        if not matching:
            raise ValueError(
                f"no benchmark case matches run question {run['question']!r} "
                f"or id {args.run_id!r}"
            )
        reports = [evaluate_run(store, run, case, k=args.k) for case in matching]
        output = {"run_id": args.run_id, "evaluations": reports}
        target = paths.run_dir(args.run_id) / "evaluation.json"
        target.write_text(json.dumps(output, indent=2), encoding="utf-8")
        print(json.dumps(output, indent=2))
        print(f"\nSaved evaluation: {target}")
        return 0
    except (OSError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    finally:
        store.close()


def cmd_ui(args: argparse.Namespace) -> int:
    try:
        import uvicorn
    except ImportError:
        print('error: uvicorn is missing; reinstall dr-research with '
              'pip install "dr-research"', file=sys.stderr)
        return 2
    from .web import create_app

    cfg = load_config(args.config)
    data_dir = args.data_dir or cfg.paths.data_dir
    print(f"DeepResearch UI: http://{args.host}:{args.port} (local research data: {data_dir})")
    uvicorn.run(create_app(data_dir=data_dir, config_path=args.config),
                host=args.host, port=args.port, log_level="info")
    return 0


def cmd_doctor(args: argparse.Namespace) -> int:
    cfg = load_config(args.config)
    data_dir = args.data_dir or cfg.paths.data_dir
    checks = run_checks(cfg, data_dir, probe=not args.offline)
    print(format_checks(checks))
    if args.json:
        print(json.dumps(summarize(checks), indent=2))
    fails = sum(1 for check in checks if check.status == FAIL)
    warns = sum(1 for check in checks if check.status == "warn")
    print(f"\n{len(checks) - fails - warns} ok, {warns} warning(s), {fails} failure(s)")
    return 1 if fails else 0


def cmd_init(args: argparse.Namespace) -> int:
    try:
        cfg = build_config(
            backend=args.backend,
            base_url=args.base_url,
            model=args.model,
            embedder=args.embedder,
            question=args.question or "",
            preset=args.preset,
            api_key_env=args.api_key_env,
        )
        target = write_config(args.output, cfg, force=args.force)
    except (ValueError, FileExistsError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    print(f"wrote {target} (backend={args.backend}, preset={args.preset})")
    print("next: dr doctor -c " + str(target))
    print("then: dr research -c " + str(target) + ' --question "..."')
    return 0


def cmd_models(args: argparse.Namespace) -> int:
    from .llm import LLM, LLMError

    cfg = load_config(args.config)
    llm = LLM(cfg.models)
    try:
        models = llm.models()
    except LLMError as exc:
        print(f"error: {exc}", file=sys.stderr)
        print(f"fix: start {cfg.models.backend} or change models.base_url in {args.config}",
              file=sys.stderr)
        return 1
    finally:
        llm.close()

    roles = {
        "planner": cfg.models.planner,
        "extractor": cfg.models.extractor,
        "writer": cfg.models.writer,
        "verifier": cfg.models.verifier,
        "embedder": cfg.models.embedder,
    }
    if cfg.models.reranker:
        roles["reranker"] = cfg.models.reranker
    if args.json:
        print(json.dumps({"endpoint": cfg.models.base_url, "available": models,
                          "roles": {role: {"model": model, "present": model in models}
                                    for role, model in roles.items()}}, indent=2))
        return 0
    print(f"endpoint {cfg.models.base_url} — {len(models)} model(s)\n")
    print(f"{'ROLE':10} {'STATUS':8} MODEL")
    for role, model in roles.items():
        status = "ok" if model in models else "missing"
        print(f"{role:10} {status:8} {model}")
    missing = [model for model in roles.values() if model not in models]
    if missing:
        print("\nMissing models are not necessarily fatal: LM Studio may load on demand, "
              "or update the role mapping in the config.")
    print("\nAvailable model IDs:")
    for name in models:
        print(f"  {name}")
    return 0


def cmd_export(args: argparse.Namespace) -> int:

    paths = _find_run(args.data_dir, args.run_id)
    if not paths:
        print(f"error: run {args.run_id} not found under {args.data_dir}", file=sys.stderr)
        return 2
    report = paths.run_dir(args.run_id) / "report.md"
    if not report.exists():
        print(f"error: no report.md for {args.run_id}; finish or resume the run first",
              file=sys.stderr)
        return 2
    markdown = report.read_text(encoding="utf-8")
    file_format = args.format.lower()
    if file_format == "md":
        data, media, ext = markdown.encode("utf-8"), "text/markdown", "md"
    else:
        try:
            from .exports import export_report

            data, media = export_report(markdown, file_format)
        except ImportError as exc:
            print(f"error: {exc}", file=sys.stderr)
            print('fix: pip install "dr-research[exports]"', file=sys.stderr)
            return 2
        except ValueError as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 2
        ext = file_format
    target = Path(args.output) if args.output else paths.run_dir(args.run_id) / f"report.{ext}"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(data)
    print(f"wrote {target} ({len(data):,} bytes, {media})")
    return 0


def cmd_prompts(args: argparse.Namespace) -> int:
    from .prompting import PROMPT_TASKS, export_prompts, list_prompts, load_prompt

    cfg = load_config(args.config)
    directory = args.dir if args.dir is not None else cfg.prompts.dir
    if args.export:
        written = export_prompts(args.export)
        print(f"exported {len(written)} prompt file(s) to {args.export}")
        for path in written:
            print(f"  {path}")
        if not written:
            print("  (existing files were left untouched)")
        return 0
    if args.show:
        role = args.show
        task = args.task
        if role not in PROMPT_TASKS:
            print(f"error: unknown prompt role {role!r}; choose {', '.join(PROMPT_TASKS)}",
                  file=sys.stderr)
            return 2
        task = task or PROMPT_TASKS[role][0]
        if task not in PROMPT_TASKS[role]:
            print(f"error: unknown task {task!r} for {role}; choose "
                  f"{', '.join(PROMPT_TASKS[role])}", file=sys.stderr)
            return 2
        try:
            print(load_prompt(role, task, directory or None))
        except OSError as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 2
        return 0

    items = list_prompts(directory or None)
    if args.json:
        print(json.dumps(items, indent=2))
        return 0
    print(f"{'ROLE':10} {'TASK':9} {'CHARS':>6}  SOURCE   PATH")
    for item in items:
        print(f"{item['role']:10} {item['task']:9} {item['chars']:>6}  "
              f"{item['source']:8} {item['path']}")
    return 0


def cmd_migrate(args: argparse.Namespace) -> int:
    from .store import migrate_database

    paths = [item for item in list_projects(args.data_dir) if item.db.exists()]
    config_ok = False
    if args.config:
        try:
            load_config(args.config)
            config_ok = True
        except Exception as exc:
            print(f"error: config invalid: {exc}", file=sys.stderr)
            return 2
        if not args.json:
            print(f"config ok: {args.config} (models/roles validated)")
    results = []
    changed = 0
    for item in paths:
        result = migrate_database(item.db)
        results.append(result)
        if result["changed"]:
            changed += 1
        if args.json:
            continue
        state = "updated" if result["changed"] else "already current"
        print(f"{item.name}: schema v{result['from']} -> v{result['to']} ({state})")
        for step in result.get("migrations") or []:
            print(f"  - {step}")
    if args.json:
        print(json.dumps({
            "config": args.config,
            "config_ok": config_ok,
            "checked": len(results),
            "updated": changed,
            "databases": results,
        }, indent=2))
        return 0
    if not paths:
        print("no project databases to migrate")
        return 0
    print(f"\n{len(results)} database(s) checked, {changed} updated")
    return 0


def cmd_serve(args: argparse.Namespace) -> int:
    try:
        import uvicorn
    except ImportError:
        print('error: uvicorn is missing; reinstall dr-research with '
              'pip install "dr-research"', file=sys.stderr)
        return 2
    from .web import create_app

    cfg = load_config(args.config)
    data_dir = args.data_dir or cfg.paths.data_dir
    app = create_app(data_dir=data_dir, config_path=args.config, api_only=args.api_only)
    mode = "API" if args.api_only else "API + UI"
    print(f"DeepResearch {mode}: http://{args.host}:{args.port} "
          f"(local research data: {data_dir})")
    uvicorn.run(app, host=args.host, port=args.port, log_level="info")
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
    parser = argparse.ArgumentParser(
        prog="dr",
        description="Local deep research on LM Studio, Ollama, or OpenAI-compatible models.",
    )
    parser.add_argument("--data-dir", default=None, help="override paths.data_dir (default: data)")
    sub = parser.add_subparsers(dest="cmd")

    p = sub.add_parser("research", help="start a run")
    p.add_argument("-c", "--config", default="run.yaml")
    p.add_argument("-q", "--question")
    p.add_argument("--project")
    p.add_argument("--update", action="store_true", help="build on this project's existing corpus")
    p.add_argument("--no-cache", action="store_true",
                   help="skip the SQLite response/embedding cache for this run")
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

    p = sub.add_parser("evaluate", help="score a completed run against a reviewed JSONL benchmark")
    p.add_argument("run_id")
    p.add_argument("--benchmark", default="evals/benchmark.jsonl")
    p.add_argument("--k", type=int, choices=range(1, 101), default=5)
    p.set_defaults(func=cmd_evaluate)

    p = sub.add_parser("ui", help="start the local web interface")
    p.add_argument("-c", "--config", default="run.yaml")
    p.add_argument("--host", default="127.0.0.1")
    p.add_argument("--port", type=int, default=8765)
    p.set_defaults(func=cmd_ui)

    p = sub.add_parser("serve", help="run the HTTP API (and optional UI) for automation")
    p.add_argument("-c", "--config", default="run.yaml")
    p.add_argument("--host", default="127.0.0.1")
    p.add_argument("--port", type=int, default=8765)
    p.add_argument("--api-only", action="store_true",
                   help="serve the JSON API without mounting the dashboard UI")
    p.set_defaults(func=cmd_serve)

    p = sub.add_parser("migrate", help="upgrade project databases and validate the config")
    p.add_argument("-c", "--config", default=None)
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_migrate)

    p = sub.add_parser("prompts", help="list, show, or export the prompt files")
    p.add_argument("-c", "--config", default="run.yaml")
    p.add_argument("--dir", default=None, help="override prompts.dir")
    p.add_argument("--show", metavar="ROLE", default=None,
                   help="print one prompt (use --task TASK, default: first task)")
    p.add_argument("--task", default=None)
    p.add_argument("--export", metavar="DIR", default=None,
                   help="copy packaged prompts into DIR for customization")
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_prompts)

    p = sub.add_parser("init", help="write a validated run.yaml for a backend and preset")
    p.add_argument("-o", "--output", default="run.yaml")
    p.add_argument("--backend", default="lmstudio", choices=sorted(BACKEND_URLS))
    p.add_argument("--base-url", default=None)
    p.add_argument("--model", default=None, help="set planner, extractor, writer, and verifier")
    p.add_argument("--embedder", default=None)
    p.add_argument("--question", default="")
    p.add_argument("--preset", default="balanced", choices=sorted(PRESETS))
    p.add_argument("--api-key-env", default=None)
    p.add_argument("--force", action="store_true", help="overwrite the target file")
    p.set_defaults(func=cmd_init)

    p = sub.add_parser("doctor", help="check the install, endpoint, search backend, and data")
    p.add_argument("-c", "--config", default="run.yaml")
    p.add_argument("--offline", action="store_true", help="skip endpoint and search probes")
    p.add_argument("--json", action="store_true", help="also print machine-readable results")
    p.set_defaults(func=cmd_doctor)

    p = sub.add_parser("models", help="list endpoint models and check configured roles")
    p.add_argument("-c", "--config", default="run.yaml")
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_models)

    p = sub.add_parser("export", help="export a completed run's report")
    p.add_argument("run_id")
    p.add_argument("--format", default="pdf", choices=["pdf", "docx", "pptx", "md"])
    p.add_argument("-o", "--output", default=None)
    p.set_defaults(func=cmd_export)
    return parser


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is None:
            continue
        try:  # claims carry superscripts and dashes; cp1252 consoles choke on them
            reconfigure(encoding="utf-8", errors="replace")
        except ValueError:
            pass
    argv = list(sys.argv[1:] if argv is None else argv)
    parser = build_parser()
    args = parser.parse_args(argv)
    if not getattr(args, "cmd", None):
        print(HELP)
        return 0
    if args.cmd not in ("research", "doctor", "init", "models") and not args.data_dir:
        config_path = getattr(args, "config", None) or "run.yaml"
        try:
            args.data_dir = load_config(config_path).paths.data_dir
        except Exception:
            args.data_dir = "data"
    try:
        return int(args.func(args))
    except KeyboardInterrupt:
        print("\ninterrupted", file=sys.stderr)
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
