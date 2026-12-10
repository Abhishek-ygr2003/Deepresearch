"""P1 — plan: question → subquestions → search queries (planner model, strict schema)."""

from __future__ import annotations

import datetime as dt
from typing import TYPE_CHECKING

from ..llm import LLMError

if TYPE_CHECKING:
    from ..pipeline import Ctx

PLAN_SCHEMA = {
    "type": "object",
    "properties": {
        "subquestions": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "question": {"type": "string"},
                    "queries": {"type": "array", "items": {"type": "string"}},
                },
                "required": ["question", "queries"],
                "additionalProperties": False,
            },
        }
    },
    "required": ["subquestions"],
    "additionalProperties": False,
}

SYSTEM = (
    "You plan a research run. Break the question into 4-6 subquestions that are each "
    "independently researchable and together cover the question. For every subquestion give "
    "2 short web search queries (max 12 words each, no quotes, no operators). Prefer queries a "
    "search engine can answer with a document. Return only JSON."
)


def _fallback(question: str) -> list[dict]:
    year = dt.date.today().year
    return [{
        "question": question,
        "queries": [question, f"{question} {year}", f"{question} analysis data"],
    }]


def run(ctx: "Ctx") -> None:
    existing = ctx.store.subquestions(ctx.run_id)
    if existing:
        ctx.log(f"  {len(existing)} subquestions already stored, skipping planning")
        return

    question = ctx.cfg.run.question.strip()
    limit = max(1, min(ctx.cfg.budget.max_subquestions, 8))
    plan: list[dict] = []
    try:
        payload = ctx.llm.structured(
            ctx.cfg.models.planner,
            SYSTEM,
            (f"Question: {question}\n"
             f"Deliverable: {ctx.cfg.run.deliverable.kind}, "
             f"{ctx.cfg.run.deliverable.sections} sections, "
             f"audience {ctx.cfg.run.deliverable.audience}.\n"
             f"Today: {dt.date.today().isoformat()}.\n"
             f"Return at most {limit} subquestions."),
            PLAN_SCHEMA,
            schema_name="research_plan",
            max_tokens=2500,
            phase="p1",
        )
        for item in payload.get("subquestions", []):
            q = str(item.get("question", "")).strip()
            queries = [str(x).strip() for x in item.get("queries", []) if str(x).strip()]
            if q:
                plan.append({"question": q, "queries": queries[:3] or [q]})
    except LLMError as exc:
        ctx.log(f"  planner failed ({exc}); using heuristic plan")

    if not plan:
        plan = _fallback(question)
    plan = plan[:limit]

    ctx.store.add_subquestions(ctx.run_id, plan)
    for item in plan:
        ctx.log(f"  · {item['question']}  [{len(item['queries'])} queries]")
