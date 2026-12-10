"""P0 — intake: validate the question, freeze the brief."""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from ..pipeline import Ctx


def run(ctx: "Ctx") -> None:
    question = ctx.cfg.run.question.strip()
    if not question:
        raise ValueError("run.question is empty: pass --question or set it in run.yaml")
    brief = {
        "question": question,
        "deliverable": ctx.cfg.run.deliverable.model_dump(),
        "project": ctx.run["project"],
        "update": bool(ctx.run.get("update")),
    }
    ctx.store.conn.execute(
        "INSERT INTO notes (run_id, ts, kind, body) VALUES (?,?,?,?)",
        (ctx.run_id, ctx.store.now(), "brief", str(brief)),
    )
    ctx.store.conn.commit()
    ctx.log(f"  brief: {ctx.cfg.run.deliverable.kind}, project {ctx.run['project']}")
