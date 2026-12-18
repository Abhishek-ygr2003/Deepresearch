"""P5b — bounded gap analysis and targeted follow-up query planning.

The gap analyzer is deterministic: it computes per-subquestion coverage from stored
verified claims and decides whether another find/fetch/digest/verify pass is useful and
permitted. It only calls the planner model to reformulate queries after an actionable
gap exists. Budget, pass, page, and duplicate-query limits are authoritative.
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING, Any

from ..llm import LLMError
from ..prompting import load_prompt, resolve_prompt

if TYPE_CHECKING:
    from ..pipeline import Ctx

GAP_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "queries": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "subquestion": {"type": "integer"},
                    "query": {"type": "string"},
                },
                "required": ["subquestion", "query"],
                "additionalProperties": False,
            },
        }
    },
    "required": ["queries"],
    "additionalProperties": False,
}

SYSTEM = load_prompt("planner", "gaps")
_WS = re.compile(r"\s+")


def _norm_query(text: str) -> str:
    return _WS.sub(" ", (text or "").strip().lower()).rstrip("?")


def _verified_count(store: Any, run_id: str, project: str, subquestion_id: int) -> int:
    row = store.conn.execute(
        "SELECT COUNT(DISTINCT c.id) FROM claims c"
        " WHERE c.project = ? AND c.status = 'verified'"
        " AND (c.subquestion_id = ? OR c.source_page IN ("
        "   SELECT page_id FROM run_page_subquestions"
        "   WHERE run_id = ? AND subquestion_id = ?))",
        (project, subquestion_id, run_id, subquestion_id),
    ).fetchone()
    return int(row[0] or 0)


def coverage_snapshot(store: Any, run_id: str, project: str,
                      min_verified: int = 1) -> list[dict[str, Any]]:
    """Per-subquestion evidence counts for reporting and tests."""
    out: list[dict[str, Any]] = []
    for sq in store.subquestions(run_id):
        verified = _verified_count(store, run_id, project, int(sq["id"]))
        out.append({
            "id": int(sq["id"]),
            "question": sq["question"],
            "verified_claims": verified,
            "resolved": verified >= min_verified,
        })
    return out


def analyze(ctx: Ctx, run_id: str | None = None, project: str | None = None,
            min_verified: int = 1) -> list[dict[str, Any]]:
    return coverage_snapshot(
        ctx.store,
        run_id or ctx.run_id,
        project or ctx.cfg.run.project,
        min_verified,
    )


def _planner_queries(ctx: Ctx, gaps: list[dict[str, Any]],
                     prior: set[str]) -> list[tuple[int, str]]:
    lines = ["Unresolved subquestions:"]
    for gap in gaps:
        previous = gap.get("queries") or []
        lines.append(
            f"- subquestion {gap['id']}: {gap['question']} "
            f"(verified claims: {gap['verified_claims']}; prior queries: {previous!r})"
        )
    prompt = "\n".join(lines) + (
        "\n\nReturn 1-2 new targeted queries for each unresolved subquestion. "
        "Do not repeat any prior query."
    )
    system = resolve_prompt(ctx.cfg, "planner", "gaps", SYSTEM)
    try:
        payload = ctx.llm.structured(
            ctx.cfg.models.planner,
            system,
            prompt,
            GAP_SCHEMA,
            schema_name="gap_queries",
            max_tokens=1200,
            phase="p5b",
        )
    except LLMError as exc:
        ctx.log(f"  gap planner failed ({str(exc)[:120]}); using heuristic follow-up queries")
        payload = {}
    out: list[tuple[int, str]] = []
    valid_ids = {int(gap["id"]) for gap in gaps}
    for item in payload.get("queries", []) if isinstance(payload, dict) else []:
        try:
            subquestion = int(item.get("subquestion"))
        except (TypeError, ValueError):
            continue
        query = _WS.sub(" ", str(item.get("query") or "")).strip()
        if not query or len(query) > 240 or subquestion not in valid_ids:
            continue
        out.append((subquestion, query))
    return out


def _heuristic_queries(gaps: list[dict[str, Any]], prior: set[str],
                       limit: int) -> list[tuple[int, str]]:
    out: list[tuple[int, str]] = []
    for gap in gaps:
        base = gap["question"].strip().rstrip("?")
        made = 0
        for suffix in ("official statistics report", "latest data publication",
                       "primary source data"):
            query = f"{base} {suffix}"
            if _norm_query(query) in prior:
                continue
            out.append((int(gap["id"]), query))
            prior.add(_norm_query(query))
            made += 1
            if made >= limit:
                break
    return out


def maybe_continue(ctx: Ctx, pass_no: int) -> bool:
    """Plan the next pass when a gap exists and the gate still allows new breadth."""
    cfg = ctx.cfg
    gap_cfg = getattr(cfg, "gap", None)
    if gap_cfg is None:
        return False
    store = ctx.store
    min_verified = int(getattr(gap_cfg, "min_verified_per_subquestion", 1))
    snapshot = analyze(ctx, min_verified=min_verified)
    unresolved = [item for item in snapshot if not item["resolved"]]

    def stop(reason: str, message: str) -> bool:
        store.add_event(
            ctx.run_id, "gap_analysis", message, phase="p5",
            attributes={
                "pass_no": pass_no,
                "reason": reason,
                "subquestions": len(snapshot),
                "unresolved": len(unresolved),
                "verified": [item["verified_claims"] for item in snapshot],
            },
        )
        ctx.log(f"  gap analysis: {message} ({reason})")
        return False

    if not getattr(gap_cfg, "enabled", True):
        return stop("disabled", "follow-up passes are disabled")
    if not snapshot:
        return stop("no_subquestions", "no planned subquestions to evaluate")
    if not unresolved:
        return stop("covered", "every subquestion has verified claims")
    max_passes = int(getattr(gap_cfg, "max_passes", 1))
    if pass_no >= max_passes:
        return stop("max_passes", f"pass limit reached with {len(unresolved)} unresolved subquestion(s)")
    remaining_pages = int(cfg.budget.max_pages) - store.pages_ingested(ctx.run_id)
    if remaining_pages <= 0:
        return stop("page_budget", "page budget is exhausted")
    if ctx.gate.level() != 0:
        return stop("budget", "budget gate no longer permits new breadth")

    prior_queries = {
        _norm_query(row["q"]) for row in store.conn.execute(
            "SELECT q FROM queries WHERE run_id = ?", (ctx.run_id,)
        ).fetchall()
    }
    query_limit = int(getattr(gap_cfg, "max_queries_per_subquestion", 2))
    by_id = {int(item["id"]): item for item in unresolved}
    for item in unresolved:
        item["queries"] = [
            row["q"] for row in store.conn.execute(
                "SELECT q FROM queries WHERE run_id = ? AND subquestion_id = ? ORDER BY id",
                (ctx.run_id, item["id"]),
            ).fetchall()
        ]

    candidates = _planner_queries(ctx, unresolved, prior_queries)
    if not candidates:
        candidates = _heuristic_queries(unresolved, set(prior_queries), query_limit)

    planned: list[tuple[int, str]] = []
    per_subquestion: dict[int, int] = {}
    seen: set[str] = set(prior_queries)
    for subquestion, query in candidates:
        normalized = _norm_query(query)
        if not normalized or normalized in seen:
            continue
        if subquestion not in by_id:
            continue
        if per_subquestion.get(subquestion, 0) >= query_limit:
            continue
        seen.add(normalized)
        per_subquestion[subquestion] = per_subquestion.get(subquestion, 0) + 1
        planned.append((subquestion, query))
    if not planned:
        return stop("no_new_queries", "no new unique follow-up queries were produced")

    next_pass = pass_no + 1
    for subquestion, query in planned:
        store.add_query(
            ctx.run_id, subquestion, query, "", 0, pass_no=next_pass, status="planned",
        )
    store.set_run(ctx.run_id, pass_no=next_pass)
    ctx.run["pass_no"] = next_pass
    store.add_event(
        ctx.run_id, "gap_queries",
        f"planned {len(planned)} follow-up queries for pass {next_pass}",
        phase="p5",
        attributes={
            "pass_no": next_pass,
            "queries": [{"subquestion_id": sid, "q": q} for sid, q in planned],
            "unresolved_subquestions": sorted(by_id),
        },
    )
    ctx.log(
        f"  gap analysis: {len(unresolved)} unresolved subquestion(s); "
        f"planned {len(planned)} queries for pass {next_pass}"
    )
    return True
