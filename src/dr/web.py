"""Loopback-only FastAPI interface for local research runs."""

from __future__ import annotations

import json
import os
import re
import shutil
import threading
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager, suppress
from datetime import datetime
from pathlib import Path
from typing import Any, Literal, cast

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field

from . import __version__
from .budget import Gate
from .config import Config, load_config, migrate_persisted_config
from .pipeline import execute
from .projects import ProjectPaths, list_projects, project_paths, slugify
from .store import Store

WEB_DIR = Path(__file__).with_name("web")


class StartRun(BaseModel):
    model_config = ConfigDict(extra="forbid")
    question: str = Field(min_length=8, max_length=4000)
    project: str = Field(default="default", min_length=1, max_length=100)


def _find_run(data_dir: Path, run_id: str) -> tuple[ProjectPaths, dict[str, Any]] | None:
    for paths in list_projects(data_dir):
        if not paths.db.exists():
            continue
        store = Store(paths.db)
        try:
            run = store.run(run_id)
        finally:
            store.close()
        if run:
            return paths, run
    return None


def _safe_report(paths: ProjectPaths, run_id: str, name: str) -> str:
    if name not in ("report.md", "coverage.md"):
        raise ValueError("unsupported report")
    target = paths.out / run_id / name
    if not target.is_file():
        return ""
    return target.read_text(encoding="utf-8")


def notify_webhooks(urls: list[str], payload: dict[str, Any], *,
                    allow_private: bool = False) -> list[tuple[str, bool, str]]:
    """POST a JSON event to each configured URL. Best-effort; never raises."""
    import httpx

    from .clean.extract import validate_public_url

    results: list[tuple[str, bool, str]] = []
    for url in urls:
        try:
            validate_public_url(url, allow_private=allow_private)
        except ValueError as exc:
            results.append((url, False, f"blocked: {exc}"))
            continue
        try:
            response = httpx.post(url, json=payload, timeout=5.0)
            ok = response.status_code < 400
            detail = f"http {response.status_code}"
        except Exception as exc:  # noqa: BLE001 - webhooks are notifications only
            ok = False
            detail = f"{type(exc).__name__}: {str(exc)[:120]}"
        results.append((url, ok, detail))
    return results


def create_app(data_dir: str | Path | None = None,
               config_path: str | Path | None = None,
               *, api_only: bool = False) -> FastAPI:
    root = Path(data_dir or os.environ.get("DR_DATA_DIR", "data")).resolve()
    config_file = Path(config_path or os.environ.get("DR_CONFIG", "run.yaml"))
    executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="deepresearch")
    active: set[str] = set()
    lock = threading.Lock()

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        yield
        executor.shutdown(wait=False, cancel_futures=True)

    app = FastAPI(title="DeepResearch", version=__version__, lifespan=lifespan)
    app.state.data_dir = root

    @app.middleware("http")
    async def revalidate_shell(request: Request, call_next):
        """The dashboard shell has unhashed filenames, so always revalidate it."""
        response = await call_next(request)
        if not request.url.path.startswith("/api"):
            response.headers.setdefault("Cache-Control", "no-cache")
        return response

    if not api_only:
        app.mount("/assets", StaticFiles(directory=WEB_DIR), name="assets")

    @app.get("/", include_in_schema=False)
    def home():
        if api_only:
            return {"service": "deepresearch", "api": "/docs", "webhooks": "/api/webhooks/test"}
        shell = (WEB_DIR / "index.html").read_text(encoding="utf-8")
        return Response(
            shell.replace("__DR_VERSION__", __version__),
            media_type="text/html",
        )

    def reserve(run_id: str) -> None:
        with lock:
            if active:
                raise HTTPException(status_code=409, detail="Another research run is already active")
            active.add(run_id)

    def launch_reserved(run_id: str, paths: ProjectPaths, cfg: Config) -> None:
        def worker() -> None:
            store: Store | None = None
            try:
                store = Store(paths.db)
                summary = execute(cfg, paths, run_id, store, log=lambda _: None)
                if cfg.webhooks.urls:
                    payload = {
                        "event": "run.finished",
                        "run_id": run_id,
                        "project": paths.name,
                        "status": summary.get("status"),
                        "phase": (store.run(run_id) or {}).get("phase"),
                        "question": (store.run(run_id) or {}).get("question"),
                        "report_available": (paths.out / run_id / "report.md").is_file(),
                    }
                    for url, ok, detail in notify_webhooks(
                        cfg.webhooks.urls, payload,
                        allow_private=cfg.webhooks.allow_private,
                    ):
                        store.add_event(
                            run_id,
                            "webhook_delivered" if ok else "webhook_failed",
                            f"{url}: {detail}",
                            phase="done",
                            attributes={"url": url, "ok": ok},
                        )
            except Exception as exc:  # noqa: BLE001 - worker must release its slot
                if store is not None:
                    with suppress(Exception):
                        store.add_event(
                            run_id, "worker_failed", f"{type(exc).__name__}: {exc}"
                        )
            finally:
                if store is not None:
                    store.close()
                with lock:
                    active.discard(run_id)

        try:
            executor.submit(worker)
        except RuntimeError as exc:
            with lock:
                active.discard(run_id)
            raise HTTPException(status_code=503, detail="Research worker is unavailable") from exc

    @app.get("/api/health")
    def health() -> dict[str, Any]:
        from .llm import LLM, LLMError

        try:
            cfg = load_config(config_file)
        except Exception as exc:
            return {"ok": False, "api": "ready", "config_error": str(exc)}
        llm = LLM(cfg.models)
        try:
            model_info = llm.health()
            return {
                "ok": True,
                "api": "ready",
                "backend": cfg.models.backend,
                "base_url": cfg.models.base_url,
                "endpoint": model_info,
                "lm_studio": model_info,  # deprecated alias; remove after v0.5
            }
        except LLMError as exc:
            error = {"ok": False, "error": str(exc)}
            return {"ok": True, "api": "ready", "endpoint": error, "lm_studio": error}
        finally:
            llm.close()

    @app.get("/api/projects")
    def projects() -> list[dict[str, Any]]:
        items = []
        for paths in list_projects(root):
            if not paths.db.exists():
                continue
            store = Store(paths.db)
            try:
                latest = store.latest_run(paths.name)
                counts = store.conn.execute(
                    "SELECT COUNT(*) AS runs FROM runs WHERE project = ?", (paths.name,)
                ).fetchone()
                pages = store.conn.execute(
                    "SELECT COUNT(*) FROM pages WHERE project = ? AND status = 'fetched'",
                    (paths.name,),
                ).fetchone()[0]
                claim_count = store.conn.execute(
                    "SELECT COUNT(*) FROM claims WHERE project = ?", (paths.name,)
                ).fetchone()[0]
                items.append({
                    "name": paths.name,
                    "runs": int(counts["runs"]),
                    "pages": int(pages),
                    "claims": int(claim_count),
                    "latest_run": ({
                        key: latest[key] for key in (
                            "run_id", "question", "status", "phase", "created_at", "updated_at"
                        )
                    } if latest else None),
                })
            finally:
                store.close()
        return items

    @app.get("/api/runs")
    def runs() -> list[dict[str, Any]]:
        items = []
        for paths in list_projects(root):
            if not paths.db.exists():
                continue
            store = Store(paths.db)
            try:
                for row in store.conn.execute(
                    "SELECT run_id, project, question, status, phase, created_at, updated_at"
                    " FROM runs ORDER BY created_at DESC LIMIT 50"
                ):
                    item = dict(row)
                    with lock:
                        item["worker_active"] = item["run_id"] in active
                    items.append(item)
            finally:
                store.close()
        return sorted(items, key=lambda item: item["created_at"], reverse=True)[:100]

    @app.post("/api/runs/stop-all")
    def stop_all_runs() -> dict[str, int]:
        requested = 0
        marked_stopped = 0
        for paths in list_projects(root):
            if not paths.db.exists():
                continue
            store = Store(paths.db)
            try:
                running = store.conn.execute(
                    "SELECT run_id FROM runs WHERE status = 'running'"
                ).fetchall()
                for row in running:
                    run_id = row["run_id"]
                    with lock:
                        worker_active = run_id in active
                    if worker_active:
                        store.request_stop(run_id)
                        requested += 1
                    else:
                        store.set_run(
                            run_id, status="stopped", phase="stopped", stop_requested=1
                        )
                        store.add_event(
                            run_id, "run_stopped",
                            "Marked stopped: no worker is attached to this dashboard.",
                            phase="stopped",
                        )
                        marked_stopped += 1
            finally:
                store.close()
        return {"stop_requested": requested, "marked_stopped": marked_stopped}

    @app.delete("/api/runs/{run_id}")
    def delete_run(run_id: str) -> dict[str, str]:
        if not re.fullmatch(r"r-[a-zA-Z0-9-]+", run_id):
            raise HTTPException(status_code=404, detail="Run not found")
        found = _find_run(root, run_id)
        if not found:
            raise HTTPException(status_code=404, detail="Run not found")
        paths, run = found
        with lock:
            worker_active = run_id in active
        if worker_active or run["status"] == "running":
            raise HTTPException(status_code=409, detail="Stop the run before deleting it")

        project_root = paths.root.resolve()
        projects_root = (root / "projects").resolve()
        if paths.root.is_symlink() or project_root.parent != projects_root:
            raise HTTPException(status_code=400, detail="Workspace path is not safe to delete")
        output_root = paths.out
        if output_root.is_symlink() or output_root.resolve().parent != project_root:
            raise HTTPException(status_code=400, detail="Run output path is not safe to delete")
        output_dir = paths.out / run_id
        if output_dir.exists():
            resolved_output = output_dir.resolve()
            if resolved_output.parent != output_root.resolve() or output_dir.is_symlink():
                raise HTTPException(status_code=400, detail="Run output path is not safe to delete")
            shutil.rmtree(resolved_output)

        store = Store(paths.db)
        try:
            with store.conn:
                for table in (
                    "subquestions", "queries", "run_pages", "run_events",
                    "budget_ledger", "notes",
                ):
                    store.conn.execute(
                        # Table name comes from the fixed tuple above; the value is parameterized.
                        f"DELETE FROM {table} WHERE run_id = ?", (run_id,))  # nosec B608
                store.conn.execute(
                    "DELETE FROM edges WHERE evidence_claim_id IN"
                    " (SELECT id FROM claims WHERE run_id = ?)",
                    (run_id,),
                )
                store.conn.execute("DELETE FROM claims WHERE run_id = ?", (run_id,))
                store.conn.execute("DELETE FROM runs WHERE run_id = ?", (run_id,))
        finally:
            store.close()
        return {"run_id": run_id, "status": "deleted"}

    @app.delete("/api/projects/{project_name}")
    def delete_project(project_name: str) -> dict[str, str]:
        project_slug = slugify(project_name)
        paths = next(
            (item for item in list_projects(root) if item.name == project_slug), None
        )
        if not paths or not paths.db.exists():
            raise HTTPException(status_code=404, detail="Workspace not found")
        with lock:
            has_active_worker = bool(active)
        if has_active_worker:
            raise HTTPException(status_code=409, detail="Stop all active runs before deleting a workspace")
        store = Store(paths.db)
        try:
            running = store.conn.execute(
                "SELECT COUNT(*) FROM runs WHERE status = 'running'"
            ).fetchone()[0]
            if running:
                raise HTTPException(status_code=409, detail="Stop all running searches before deleting a workspace")
        finally:
            store.close()

        project_root = paths.root
        projects_root = (root / "projects").resolve()
        if project_root.is_symlink() or project_root.resolve().parent != projects_root:
            raise HTTPException(status_code=400, detail="Workspace path is not safe to delete")
        shutil.rmtree(project_root.resolve())
        return {"project": project_slug, "status": "deleted"}

    @app.post("/api/runs", status_code=202)
    def start_run(request: StartRun) -> dict[str, str]:
        question = request.question.strip()
        if len(question) < 8:
            raise HTTPException(status_code=422, detail="Question must contain at least 8 characters")
        try:
            cfg = load_config(config_file)
        except Exception as exc:
            raise HTTPException(status_code=500, detail=f"Could not load configuration: {exc}") from exc
        cfg.run.question = question
        cfg.run.project = slugify(request.project)
        cfg.paths.data_dir = str(root)
        paths = project_paths(root, cfg.run.project)
        reserve("__starting__")
        run_id = ""
        try:
            store = Store(paths.db)
            try:
                run_id = store.new_run(cfg.run.project, question, cfg.model_dump())
            finally:
                store.close()
            with lock:
                active.discard("__starting__")
                active.add(run_id)
            launch_reserved(run_id, paths, cfg)
        finally:
            with lock:
                active.discard("__starting__")
        if not run_id:
            raise HTTPException(status_code=500, detail="Could not create run")
        return {"run_id": run_id, "project": cfg.run.project, "status": "running"}

    @app.post("/api/runs/{run_id}/resume", status_code=202)
    def resume_run(run_id: str) -> dict[str, str]:
        found = _find_run(root, run_id)
        if not found:
            raise HTTPException(status_code=404, detail="Run not found")
        paths, run = found
        if run["status"] == "done":
            raise HTTPException(status_code=409, detail="Completed run has no work to resume")
        reserve(run_id)
        store: Store | None = None
        try:
            store = Store(paths.db)
            try:
                config_data = migrate_persisted_config(json.loads(run["config_json"]))
                current_models = load_config(config_file).models
                config_data["models"] = current_models.model_dump()
                cfg = Config.model_validate(config_data)
            except Exception as exc:
                raise HTTPException(status_code=500, detail=f"Saved run config is invalid: {exc}") from exc
            cfg.paths.data_dir = str(root)
            store.set_run(
                run_id,
                status="running",
                stop_requested=0,
                config_json=json.dumps(cfg.model_dump()),
            )
            store.add_event(
                run_id,
                "config_updated",
                "Resumed with model assignments from the current configuration.",
                phase=run["phase"],
                attributes={"models": cfg.models.model_dump()},
            )
            store.close()
            store = None
            launch_reserved(run_id, paths, cfg)
        except Exception:
            with lock:
                active.discard(run_id)
            raise
        finally:
            if store is not None:
                store.close()
        return {"run_id": run_id, "project": run["project"], "status": "running"}

    @app.get("/api/runs/{run_id}")
    def run_status(run_id: str) -> dict[str, Any]:
        found = _find_run(root, run_id)
        if not found:
            raise HTTPException(status_code=404, detail="Run not found")
        paths, run = found
        store = Store(paths.db)
        try:
            cfg = Config.model_validate(migrate_persisted_config(json.loads(run["config_json"])))
            manifest = json.loads(run["manifest_json"] or "{}")
            if run["status"] == "running":
                started = datetime.fromisoformat(
                    manifest.get("execution_started_at") or run["created_at"]
                )
                budget = Gate(store, run_id, cfg.budget, started).snapshot()
            else:
                started = datetime.fromisoformat(run["created_at"])
                budget = manifest.get("budget") or Gate(store, run_id, cfg.budget, started).snapshot()
            with lock:
                worker_active = run_id in active
            return {
                **{key: run[key] for key in (
                    "run_id", "project", "question", "status", "phase", "created_at", "updated_at"
                )},
                "counts": store.counts(run_id),
                "budget": budget,
                "worker_active": worker_active,
                "stop_requested": bool(run["stop_requested"]),
            }
        finally:
            store.close()

    @app.get("/api/runs/{run_id}/events")
    def run_events(run_id: str, after: int = 0) -> list[dict[str, Any]]:
        found = _find_run(root, run_id)
        if not found:
            raise HTTPException(status_code=404, detail="Run not found")
        paths, _ = found
        store = Store(paths.db)
        try:
            return store.events(run_id, after=after)
        finally:
            store.close()

    @app.get("/api/runs/{run_id}/telemetry")
    def run_telemetry(run_id: str) -> list[dict[str, Any]]:
        found = _find_run(root, run_id)
        if not found:
            raise HTTPException(status_code=404, detail="Run not found")
        paths, _ = found
        store = Store(paths.db)
        try:
            rows = store.conn.execute(
                "SELECT phase, kind, model, COUNT(*) AS calls,"
                " SUM(in_tokens) AS input_tokens, SUM(out_tokens) AS output_tokens,"
                " SUM(wall_ms) AS wall_ms, SUM(CASE WHEN ok = 0 THEN 1 ELSE 0 END) AS failures"
                " FROM budget_ledger WHERE run_id = ? GROUP BY phase, kind, model"
                " ORDER BY phase, kind, model",
                (run_id,),
            ).fetchall()
            return [dict(row) for row in rows]
        finally:
            store.close()

    @app.get("/api/runs/{run_id}/sources")
    def run_sources(run_id: str) -> list[dict[str, Any]]:
        found = _find_run(root, run_id)
        if not found:
            raise HTTPException(status_code=404, detail="Run not found")
        paths, _ = found
        store = Store(paths.db)
        try:
            rows = store.conn.execute(
                "SELECT p.id, p.url, p.title, p.domain, p.tier, p.status, p.reason, p.sha,"
                " p.fetched_at, p.published_date, p.chars, rp.state, rp.rank,"
                " COUNT(DISTINCT cl.id) AS claims"
                " FROM run_pages rp JOIN pages p ON p.id = rp.page_id"
                " LEFT JOIN claims cl ON cl.source_page = p.id AND cl.run_id = rp.run_id"
                " WHERE rp.run_id = ? GROUP BY p.id ORDER BY CASE WHEN rp.rank IS NULL"
                " THEN 2147483647 ELSE rp.rank END, p.tier, p.id",
                (run_id,),
            ).fetchall()
            return [dict(row) for row in rows]
        finally:
            store.close()

    @app.get("/api/runs/{run_id}/claims")
    def run_claims(run_id: str, status: str | None = None) -> list[dict[str, Any]]:
        found = _find_run(root, run_id)
        if not found:
            raise HTTPException(status_code=404, detail="Run not found")
        paths, _ = found
        store = Store(paths.db)
        try:
            sql = (
                "SELECT cl.id, cl.evidence_id, cl.subject, cl.predicate, cl.object, cl.quote,"
                " cl.confidence, cl.status, cl.contested, cl.verify_note, p.url, p.title,"
                " p.domain, p.tier, p.sha, p.fetched_at, c.idx AS chunk_index"
                " FROM claims cl LEFT JOIN pages p ON p.id = cl.source_page"
                " LEFT JOIN chunks c ON c.id = cl.source_chunk WHERE cl.run_id = ?"
            )
            args: list[Any] = [run_id]
            if status:
                sql += " AND cl.status = ?"
                args.append(status)
            sql += " ORDER BY cl.id LIMIT 500"
            return [dict(row) for row in store.conn.execute(sql, args).fetchall()]
        finally:
            store.close()

    @app.get("/api/runs/{run_id}/report")
    def run_report(run_id: str) -> dict[str, Any]:
        found = _find_run(root, run_id)
        if not found:
            raise HTTPException(status_code=404, detail="Run not found")
        paths, _ = found
        try:
            report = _safe_report(paths, run_id, "report.md")
            coverage = _safe_report(paths, run_id, "coverage.md")
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        evaluation_path = paths.out / run_id / "evaluation.json"
        evaluation = json.loads(evaluation_path.read_text(encoding="utf-8")) \
            if evaluation_path.is_file() else None
        return {"report": report, "coverage": coverage, "evaluation": evaluation}

    @app.get("/api/runs/{run_id}/export/{file_format}")
    def export_run_report(run_id: str, file_format: str) -> Response:
        if file_format not in ("pdf", "docx", "pptx"):
            raise HTTPException(status_code=404, detail="Unsupported report format")
        found = _find_run(root, run_id)
        if not found:
            raise HTTPException(status_code=404, detail="Run not found")
        paths, _ = found
        report = _safe_report(paths, run_id, "report.md")
        if not report:
            raise HTTPException(status_code=404, detail="This run has no report to export")
        from .exports import export_report

        try:
            content, media_type = export_report(
                report, cast(Literal["pdf", "docx", "pptx"], file_format)
            )
        except ImportError as exc:
            raise HTTPException(
                status_code=503,
                detail='Install the optional report export dependencies with `pip install ".[exports]"`',
            ) from exc
        return Response(
            content=content,
            media_type=media_type,
            headers={"Content-Disposition": f'attachment; filename="{run_id}-report.{file_format}"'},
        )

    @app.get("/api/runs/{run_id}/graph.svg")
    def run_graph(run_id: str):
        found = _find_run(root, run_id)
        if not found:
            raise HTTPException(status_code=404, detail="Run not found")
        paths, _ = found
        target = paths.out / run_id / "graph.svg"
        if not target.is_file():
            raise HTTPException(status_code=404, detail="This run has no graph export")
        return FileResponse(target, media_type="image/svg+xml")

    @app.get("/api/runs/{run_id}/graph.graphml")
    def run_graphml(run_id: str):
        found = _find_run(root, run_id)
        if not found:
            raise HTTPException(status_code=404, detail="Run not found")
        paths, _ = found
        target = paths.out / run_id / "graph.graphml"
        if not target.is_file():
            raise HTTPException(status_code=404, detail="This run has no GraphML export")
        return FileResponse(target, media_type="application/xml",
                            filename=f"{run_id}-graph.graphml")

    @app.post("/api/webhooks/test")
    def test_webhooks() -> dict[str, Any]:
        try:
            cfg = load_config(config_file)
        except Exception as exc:
            raise HTTPException(status_code=500, detail=f"Could not load configuration: {exc}") from exc
        if not cfg.webhooks.urls:
            return {"delivered": 0, "results": []}
        payload = {"event": "webhook.test", "message": "DeepResearch webhook test"}
        results = notify_webhooks(
            cfg.webhooks.urls, payload, allow_private=cfg.webhooks.allow_private
        )
        return {
            "delivered": sum(1 for _, ok, _ in results if ok),
            "results": [
                {"url": url, "ok": ok, "detail": detail}
                for url, ok, detail in results
            ],
        }

    @app.post("/api/runs/{run_id}/stop")
    def stop_run(run_id: str) -> dict[str, str]:
        found = _find_run(root, run_id)
        if not found:
            raise HTTPException(status_code=404, detail="Run not found")
        paths, run = found
        with lock:
            worker_active = run_id in active
        store = Store(paths.db)
        try:
            if run["status"] != "running":
                return {"run_id": run_id, "status": run["status"]}
            if worker_active:
                store.request_stop(run_id)
                status = "stop_requested"
            else:
                store.set_run(run_id, status="stopped", phase="stopped", stop_requested=1)
                store.add_event(
                    run_id, "run_stopped",
                    "Marked stopped: no worker is attached to this dashboard.",
                    phase="stopped",
                )
                status = "stopped"
        finally:
            store.close()
        return {"run_id": run_id, "status": status}

    return app


app = create_app()
