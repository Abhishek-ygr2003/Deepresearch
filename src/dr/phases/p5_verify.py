"""P5 — verify: the verifier model checks each claim against the chunk it came from."""

from __future__ import annotations

from typing import TYPE_CHECKING

from ..verify import verify_for_project

if TYPE_CHECKING:
    from ..pipeline import Ctx


def run(ctx: "Ctx") -> None:
    verify_for_project(ctx)
