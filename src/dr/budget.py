"""BudgetGate: estimates before dispatch, refuses over-cap calls, writes the ledger."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from .config import BudgetCfg
from .store import Store


class BudgetExceeded(RuntimeError):
    """A hard cap is reached; stop the run but still emit output."""


class Stopped(RuntimeError):
    """stop_requested was set (dr stop / Ctrl-C)."""


class Gate:
    def __init__(self, store: Store, run_id: str, cfg: BudgetCfg, started_at: datetime | None = None):
        self.store = store
        self.run_id = run_id
        self.cfg = cfg
        self.started_at = started_at or datetime.now(timezone.utc)

    # ------------- measurements -------------
    def elapsed_min(self) -> float:
        return (datetime.now(timezone.utc) - self.started_at).total_seconds() / 60.0

    def ratio(self) -> float:
        totals = self.store.totals(self.run_id)
        used_tokens = totals["in"] + totals["out"]
        parts = [
            self.elapsed_min() / max(self.cfg.wall_clock_min, 1e-6),
            self.store.pages_ingested(self.run_id) / max(self.cfg.max_pages, 1),
            used_tokens / max(self.cfg.max_tokens, 1),
        ]
        return max(parts)

    def level(self) -> int:
        """0 full · 1 no new breadth · 2 synthesis only · 3 stop."""
        r = self.ratio()
        soft = self.cfg.soft_stop_ratio
        if r < 0.5:
            return 0
        if r < soft:
            return 1
        if r < 0.95:
            return 2
        return 3

    def snapshot(self) -> dict[str, Any]:
        totals = self.store.totals(self.run_id)
        return {
            "elapsed_min": round(self.elapsed_min(), 1),
            "pages": self.store.pages_ingested(self.run_id),
            "tokens_in": totals["in"],
            "tokens_out": totals["out"],
            "calls": totals["calls"],
            "ratio": round(self.ratio(), 3),
            "level": self.level(),
            "caps": {
                "wall_clock_min": self.cfg.wall_clock_min,
                "max_pages": self.cfg.max_pages,
                "max_tokens": self.cfg.max_tokens,
            },
        }

    # ------------- gates -------------
    def check_phase(self, phase: str) -> None:
        if self.store.stop_requested(self.run_id):
            raise Stopped("stop requested")
        if self.ratio() >= 1.0:
            raise BudgetExceeded(f"budget exhausted before {phase}")

    def check_llm(self, est_in: int, est_out: int, phase: str) -> None:
        totals = self.store.totals(self.run_id)
        projected = totals["in"] + totals["out"] + est_in + est_out
        if projected > self.cfg.max_tokens:
            raise BudgetExceeded(
                f"{phase}: call would reach {projected} tokens (cap {self.cfg.max_tokens})"
            )
        if self.elapsed_min() >= self.cfg.wall_clock_min:
            raise BudgetExceeded(f"{phase}: wall clock cap reached")

    def check_page(self) -> None:
        if self.store.pages_ingested(self.run_id) >= self.cfg.max_pages:
            raise BudgetExceeded("max_pages reached")

    # ------------- recording -------------
    def record_llm(self, model: str, in_tokens: int, out_tokens: int, wall_ms: int, phase: str) -> None:
        self.store.log(self.run_id, "llm", model=model, phase=phase,
                       in_tokens=in_tokens, out_tokens=out_tokens, wall_ms=wall_ms)

    def record_fetch(self, url: str, ok: bool, wall_ms: int, phase: str = "p3", note: str = "") -> None:
        self.store.log(self.run_id, "fetch", model=None, phase=phase, wall_ms=wall_ms,
                       ok=ok, note=f"{url} {note}".strip())
