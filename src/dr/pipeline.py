"""Deterministic phase machine with checkpoints, resume and always-on output."""

from __future__ import annotations

import json
import traceback
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Callable

from .budget import BudgetExceeded, Gate, Stopped
from .config import Config
from .llm import LLM
from .phases import p0_intake, p1_plan, p2_find, p3_fetch, p4_digest
from .projects import ProjectPaths
from .report.coverage import write_outputs
from .store import Store
from .tools.search import Search
from .vstore import VStore

PHASES = ("p0", "p1", "p2", "p3", "p4")
PHASE_FNS: dict[str, Callable[["Ctx"], None]] = {
    "p0": p0_intake.run,
    "p1": p1_plan.run,
    "p2": p2_find.run,
    "p3": p3_fetch.run,
    "p4": p4_digest.run,
}
PHASE_LABELS = {
    "p0": "intake",
    "p1": "plan",
    "p2": "find",
    "p3": "fetch + clean + dedup",
    "p4": "chunk + embed",
}


class _NullVStore:
    """Vector-store stand-in so a broken wheel degrades instead of aborting a run."""

    def add(self, rows: list[dict[str, Any]]) -> None:
        return None

    def max_similarity(self, vector: list[float], k: int = 3) -> tuple[float, None]:
        return 0.0, None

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


def _missing_claims(store: Store, project: str) -> bool:
    row = store.conn.execute(
        "SELECT COUNT(*) FROM pages p WHERE p.project = ? AND p.status = 'fetched'"
        " AND EXISTS (SELECT 1 FROM chunks c WHERE c.page_id = p.id)"
        " AND NOT EXISTS (SELECT 1 FROM claims cl WHERE cl.source_page = p.id)",
        (project,),
    ).fetchone()
    return int(row[0]) > 0


def execute(cfg: Config, paths: ProjectPaths, run_id: str, store: Store,
            log: Callable[[str], None] = print) -> dict[str, Any]:
    run = store.run(run_id)
    if run is None:
        raise SystemExit(f"unknown run: {run_id}")
    run["update"] = bool(cfg.run.update)

    finished = run["phase"] == "done" or run["status"] == "done"
    backfill = finished and _missing_claims(store, cfg.run.project)
    # Backfilling an already-finished corpus is new work: its original wall clock expired long ago.
    started = datetime.now(timezone.utc) if backfill else datetime.fromisoformat(run["created_at"])
    gate = Gate(store, run_id, cfg.budget, started)
    llm = LLM(cfg.models, gate)
    search = Search(cfg.search)
    try:
        vstore: Any = VStore(paths.lancedb)
    except Exception as exc:  # noqa: BLE001 - degrade, never lose the corpus
        log(f"  LanceDB unavailable ({exc}); semantic dedup disabled")
        vstore = _NullVStore()

    ctx = Ctx(cfg=cfg, paths=paths, store=store, gate=gate, llm=llm, search=search,
              vstore=vstore, run_id=run_id, run=run, log=log)

    status, error = "done", None
    if finished and not backfill:
        log("run already finished; nothing to resume")
    else:
        if backfill:
            log("claims missing for the stored corpus; re-entering p4")
        begin = PHASES.index(run["phase"]) if run["phase"] in PHASES else PHASES.index("p4")
        try:
            for phase in PHASES[begin:]:
                gate.check_phase(phase)
                store.set_phase(run_id, phase)
                log(f"[{phase}] {PHASE_LABELS[phase]}")
                PHASE_FNS[phase](ctx)
            store.set_phase(run_id, "done")
        except Stopped as exc:
            status, error = "stopped", str(exc)
            log(f"stopped: {exc}")
        except BudgetExceeded as exc:
            status, error = "budget_stopped", str(exc)
            log(f"budget stop: {exc}")
        except KeyboardInterrupt:
            status, error = "stopped", "ctrl-c"
            log("interrupted; checkpoint saved")
        except Exception as exc:  # noqa: BLE001 - a failed run still reports
            status, error = "failed", f"{type(exc).__name__}: {exc}"
            traceback.print_exc()

    summary = write_outputs(ctx, status, error)
    store.set_run(run_id, status=status, manifest_json=json.dumps(summary, default=str))
    llm.close()
    return summary
