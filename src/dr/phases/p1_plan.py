"""P1 — plan: question → subquestions → search queries (planner model, strict schema)."""

from __future__ import annotations

import datetime as dt
import re
from typing import TYPE_CHECKING

from ..brief import requested_areas as _requested_areas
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
    "You plan a research run. Break the question into the requested number of "
    "independently researchable subquestions that together cover the question. For every "
    "subquestion give "
    "2 short web search queries (max 12 words each, no quotes, no operators). Prefer queries a "
    "search engine can answer with a document. If the user lists numbered investigation areas, "
    "return one subquestion per area in the same order; do not combine or omit areas. Preserve "
    "explicit forecast and scenario requests. Return only JSON."
)

def _fallback(question: str) -> list[dict]:
    year = dt.date.today().year
    return [{
        "question": question,
        "queries": [question, f"{question} {year}", f"{question} analysis data"],
    }]


def _area_queries(area: str) -> list[str]:
    words = re.findall(r"[A-Za-z0-9]+", area)
    first = " ".join(words[:12])
    second = " ".join(words[:6] + ["India", "official", "data"])
    return [query for query in dict.fromkeys((first, second)) if query]


def run(ctx: "Ctx") -> None:
    existing = ctx.store.subquestions(ctx.run_id)
    if existing:
        ctx.log(f"  {len(existing)} subquestions already stored, skipping planning")
        return

    question = ctx.cfg.run.question.strip()
    requested_areas = _requested_areas(question)
    limit = max(1, min(ctx.cfg.budget.max_subquestions, 8))
    target = max(1, min(ctx.cfg.run.deliverable.sections, limit))
    target = max(target, min(len(requested_areas), limit))
    plan: list[dict] = []
    try:
        payload = ctx.llm.structured(
            ctx.cfg.models.planner,
            SYSTEM,
            (f"Question: {question}\n"
             f"Deliverable: {ctx.cfg.run.deliverable.kind}, "
             f"{ctx.cfg.run.deliverable.sections} sections, "
             f"audience {ctx.cfg.run.deliverable.audience}.\n"
             f"Target exactly {target} independently researchable subquestions.\n"
             f"Requested investigation areas, in order: {requested_areas!r}.\n"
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
    if requested_areas:
        areas = requested_areas[:limit]
        if len(plan) != len(areas):
            ctx.log(
                f"  planner returned {len(plan)} subquestions for {len(areas)} explicit areas; "
                "using the requested areas to preserve coverage"
            )
            plan = [{"question": area, "queries": _area_queries(area)} for area in areas]
        else:
            plan = [
                {"question": area, "queries": plan[index]["queries"] or _area_queries(area)}
                for index, area in enumerate(areas)
            ]
    else:
        plan = plan[:target]

    ctx.store.add_subquestions(ctx.run_id, plan)
    for item in plan:
        ctx.log(f"  · {item['question']}  [{len(item['queries'])} queries]")
