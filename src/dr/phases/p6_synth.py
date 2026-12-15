"""P6 — synthesize: verified claims -> cited report.md."""

from __future__ import annotations

from typing import TYPE_CHECKING

from ..report.synth import write_report

if TYPE_CHECKING:
    from ..pipeline import Ctx


def run(ctx: "Ctx") -> None:
    write_report(ctx)
