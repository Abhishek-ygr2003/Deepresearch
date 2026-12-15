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

    def reserved_tokens(self) -> int:
        fn = getattr(self.store, "reserved_tokens", None)
        return int(fn(self.run_id)) if fn is not None else 0

    def ratio(self) -> float:
        totals = self.store.totals(self.run_id)
        used_tokens = totals["in"] + totals["out"] + self.reserved_tokens()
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
            "tokens_reserved": self.reserved_tokens(),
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
        if phase in ("p0", "p1", "p2", "p3"):
            totals = self.store.totals(self.run_id)
            used_tokens = totals["in"] + totals["out"]
            if self.elapsed_min() >= self.cfg.wall_clock_min:
                raise BudgetExceeded(f"wall clock cap reached before {phase}")
            if used_tokens >= self.cfg.max_tokens:
                raise BudgetExceeded(f"token cap reached before {phase}")

    def check_llm(self, est_in: int, est_out: int, phase: str) -> int | None:
        """Reserve an estimated call, or raise before dispatch.

        Returns a reservation id when the store supports atomic reservations; the caller
        must pass it to :meth:`release` after the call (``LLM.chat`` does this in a
        ``finally`` block). A store without reservation support falls back to the original
        read-then-check behaviour, which is correct for a single writer.
        """
        if self.store.stop_requested(self.run_id):
            raise Stopped("stop requested")

        reserve = getattr(self.store, "reserve_tokens", None)
        reservation: int | None = None
        if reserve is not None:
            reservation = reserve(self.run_id, est_in, est_out, phase, self.cfg.max_tokens)
            if reservation is None:
                totals = self.store.totals(self.run_id)
                projected = (totals["in"] + totals["out"] + self.reserved_tokens()
                             + est_in + est_out)
                raise BudgetExceeded(
                    f"{phase}: call would reach {projected} tokens "
                    f"(cap {self.cfg.max_tokens})"
                )
        else:
            totals = self.store.totals(self.run_id)
            projected = totals["in"] + totals["out"] + est_in + est_out
            if projected > self.cfg.max_tokens:
                raise BudgetExceeded(
                    f"{phase}: call would reach {projected} tokens (cap {self.cfg.max_tokens})"
                )

        if self.elapsed_min() >= self.cfg.wall_clock_min:
            self.release(reservation)
            raise BudgetExceeded(f"{phase}: wall clock cap reached")
        return reservation

    def release(self, reservation_id: int | None) -> None:
        """Drop an in-flight reservation without recording a ledger row."""
        fn = getattr(self.store, "release_reservation", None)
        if fn is not None:
            fn(reservation_id)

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
