"""Deterministic phase machine with checkpoints, resume and always-on output."""

from __future__ import annotations

import json
import traceback
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from time import perf_counter
from typing import Any

from .budget import BudgetExceeded, Gate, Stopped
from .config import Config
from .llm import LLM
from .phases import (
    p0_intake,
    p1_plan,
    p2_find,
    p3_fetch,
    p4_digest,
    p5_verify,
    p5b_gaps,
    p6_synth,
)
from .projects import ProjectPaths
from .report.coverage import write_outputs
from .rerank import CrossEncoderReranker
from .store import Store
from .telemetry import configure, span
from .tools.search import Search
from .vstore import VStore

PHASES = ("p0", "p1", "p2", "p3", "p4", "p5", "p6")
PHASE_FNS: dict[str, Callable[[Ctx], None]] = {
    "p0": p0_intake.run,
    "p1": p1_plan.run,
    "p2": p2_find.run,
    "p3": p3_fetch.run,
    "p4": p4_digest.run,
    "p5": p5_verify.run,
    "p6": p6_synth.run,
}
PHASE_LABELS = {
    "p0": "intake",
    "p1": "plan",
    "p2": "find",
    "p3": "fetch + clean + dedup",
    "p4": "chunk + embed + claims",
    "p5": "verify claims",
    "p6": "synthesize + write cited report",
}


class _NullVStore:
    """Vector-store stand-in so a broken wheel degrades instead of aborting a run."""

    def add(self, rows: list[dict[str, Any]]) -> None:
        return None

    def max_similarity(self, vector: list[float], k: int = 3) -> tuple[float, None]:
        return 0.0, None

    def search(self, vector: list[float], k: int = 8,
               where: str | None = None) -> list[dict[str, Any]]:
        return []

    def count(self) -> int:
        return 0


@dataclass
class Ctx:
    cfg: Config
    paths: ProjectPaths
    store: Store
    gate: Gate
    llm: LLM
    search: Search
    vstore: Any
    run_id: str
    run: dict[str, Any]
    log: Callable[[str], None]
    reranker: CrossEncoderReranker | None = None
    budget_limited: bool = False


def _missing_claims(store: Store, project: str) -> bool:
    row = store.conn.execute(
        "SELECT COUNT(*) FROM chunks c JOIN pages p ON p.id = c.page_id"
        " WHERE p.project = ? AND p.status = 'fetched' AND c.claim_status = 'pending'",
        (project,),
    ).fetchone()
    return int(row[0]) > 0


def _missing_verification(store: Store, project: str) -> bool:
    row = store.conn.execute(
        "SELECT COUNT(*) FROM claims WHERE project = ?"
        " AND (status IS NULL OR status = 'reported')",
        (project,),
    ).fetchone()
    return int(row[0]) > 0


def _missing_report(paths: ProjectPaths, store: Store, run_id: str, project: str) -> bool:
    if (paths.run_dir(run_id) / "report.md").exists():
        return False
    row = store.conn.execute(
        "SELECT COUNT(*) FROM claims WHERE project = ?", (project,)
    ).fetchone()
    return int(row[0]) > 0


def execute(cfg: Config, paths: ProjectPaths, run_id: str, store: Store,
            log: Callable[[str], None] = print) -> dict[str, Any]:
    configure()
    run = store.run(run_id)
    if run is None:
        raise SystemExit(f"unknown run: {run_id}")
    run["update"] = bool(cfg.run.update)
    active_phase: str | None = None

    def emit(message: str) -> None:
        store.add_event(run_id, "log", message, phase=active_phase)
        log(message)

    emit("run execution started")

    finished = run["phase"] == "done" or run["status"] == "done"
    need_claims = _missing_claims(store, cfg.run.project)
    need_verify = _missing_verification(store, cfg.run.project)
    need_report = _missing_report(paths, store, run_id, cfg.run.project)
    # A run that stopped (or crashed) mid-synthesis has no fresh clock of its own; resume it
    # as new work so the wall-clock cap does not reject it before it starts.
    unfinished_phase = run["phase"] in ("p4", "p5", "p6")
    reset_clock = (not finished) and (unfinished_phase
                                     or run["status"] in ("stopped", "budget_stopped", "failed"))
    backfill = (finished or reset_clock) and (need_claims or need_verify or need_report
                                             or unfinished_phase)
    # Backfilling an already-finished corpus is new work: its original wall clock expired long ago.
    started = datetime.now(UTC) if (backfill or reset_clock) else datetime.fromisoformat(run["created_at"])
    gate = Gate(store, run_id, cfg.budget, started)
    manifest = json.loads(run.get("manifest_json") or "{}")
    manifest["execution_started_at"] = started.isoformat()
    store.set_run(run_id, manifest_json=json.dumps(manifest))
    llm = LLM(cfg.models, gate, cache=store, cache_enabled=cfg.cache.enabled)
    search = Search(cfg.search)
    reranker = CrossEncoderReranker(cfg.models.reranker) if cfg.models.reranker else None
    try:
        vstore: Any = VStore(paths.lancedb)
    except Exception as exc:  # noqa: BLE001 - degrade, never lose the corpus
        emit(f"  LanceDB unavailable ({exc}); semantic dedup disabled")
        vstore = _NullVStore()

    ctx = Ctx(cfg=cfg, paths=paths, store=store, gate=gate, llm=llm, search=search,
              vstore=vstore, run_id=run_id, run=run, log=emit, reranker=reranker)
    run_pass = int(run.get("pass_no") or 1)
    ctx.run["pass_no"] = run_pass

    status, error = "done", None
    if finished and not backfill and not reset_clock:
        emit("run already finished; nothing to resume")
    else:
        if backfill or reset_clock:
            emit(f"unfinished work on the stored corpus; re-entering "
                f"{'p4' if need_claims else 'p5' if need_verify else 'p6'}")
        pending_follow_up = (
            run_pass > 1 and bool(store.planned_queries(run_id, run_pass))
            and run["phase"] in ("p5", "p6")
        )
        if pending_follow_up:
            begin = PHASES.index("p2")
        elif run["phase"] in ("p4", "p5", "p6") and (need_claims or need_verify or need_report):
            begin = PHASES.index("p4" if need_claims else "p5" if need_verify else "p6")
        elif run["phase"] in PHASES:
            begin = PHASES.index(run["phase"])
        else:
            begin = PHASES.index("p4" if need_claims else "p5" if need_verify else "p6")
        try:
            index = begin
            while index < len(PHASES):
                phase = PHASES[index]
                gate.check_phase(phase)
                active_phase = phase
                store.set_phase(run_id, phase)
                phase_started = perf_counter()
                store.add_event(run_id, "phase_started", PHASE_LABELS[phase], phase=phase)
                emit(f"[{phase}] {PHASE_LABELS[phase]}")
                try:
                    with span("deepresearch.phase", {
                        "run.id": run_id, "phase": phase, "phase.name": PHASE_LABELS[phase],
                    }):
                        PHASE_FNS[phase](ctx)
                except Exception as exc:
                    duration = int((perf_counter() - phase_started) * 1000)
                    store.add_event(
                        run_id, "phase_failed", f"{type(exc).__name__}: {exc}",
                        phase=phase, duration_ms=duration,
                        attributes={"exception.type": type(exc).__name__},
                    )
                    raise
                duration = int((perf_counter() - phase_started) * 1000)
                store.add_event(run_id, "phase_finished", PHASE_LABELS[phase],
                                phase=phase, duration_ms=duration)
                if phase == "p5" and "p2" in PHASES and PHASES.index("p2") < PHASES.index("p5"):
                    run_pass = int(ctx.run.get("pass_no") or run_pass)
                    if p5b_gaps.maybe_continue(ctx, run_pass):
                        run_pass = int(ctx.run.get("pass_no") or run_pass + 1)
                        store.add_event(
                            run_id, "pass_started", f"research pass {run_pass}",
                            phase="p2", attributes={"pass_no": run_pass},
                        )
                        emit(f"[pass {run_pass}] targeted follow-up round")
                        index = PHASES.index("p2")
                        continue
                index += 1
            if getattr(ctx, "budget_limited", False):
                status, error = "budget_stopped", "model work reached a hard budget cap"
                emit("budget limit reached; deterministic report emitted")
            else:
                store.set_phase(run_id, "done")
        except Stopped as exc:
            status, error = "stopped", str(exc)
            emit(f"stopped: {exc}")
        except BudgetExceeded as exc:
            status, error = "budget_stopped", str(exc)
            emit(f"budget stop: {exc}")
            if run.get("phase") != "p6":
                store.set_phase(run_id, "p6")
                active_phase = "p6"
                emit("[p6] emitting a report from the evidence collected so far")
                try:
                    p6_synth.run(ctx)
                except BudgetExceeded as report_exc:
                    emit(f"report stopped at budget limit: {report_exc}")
                except Exception as report_exc:  # noqa: BLE001 - report failure is recorded below
                    status = "failed"
                    error = f"report after budget stop failed: {type(report_exc).__name__}: {report_exc}"
                    traceback.print_exc()
        except KeyboardInterrupt:
            status, error = "stopped", "ctrl-c"
            emit("interrupted; checkpoint saved")
        except Exception as exc:  # noqa: BLE001 - a failed run still reports
            status, error = "failed", f"{type(exc).__name__}: {exc}"
            traceback.print_exc()

    active_phase = None
    try:
        summary = write_outputs(ctx, status, error)
        store.set_run(run_id, status=status, manifest_json=json.dumps(summary, default=str))
        store.add_event(run_id, "run_finished", status, attributes={"error": error})
        return summary
    except Exception as exc:
        failure = f"output generation failed: {type(exc).__name__}: {exc}"
        store.set_run(run_id, status="failed", manifest_json=json.dumps({
            "run_id": run_id, "status": "failed", "error": failure,
        }))
        store.add_event(run_id, "run_finished", "failed", attributes={"error": failure})
        raise
    finally:
        llm.close()
