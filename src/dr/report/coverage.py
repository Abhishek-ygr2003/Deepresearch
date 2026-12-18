"""Coverage report + run manifest. A run always emits these, even when it stops early."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, Any

from ..brief import parse_brief
from ..claims import claim_stats
from ..graph import build as build_graph
from ..graph import export_graphml, export_svg, top_hubs
from ..prompting import prompt_info

if TYPE_CHECKING:
    from ..pipeline import Ctx

REASON_LABELS = {
    "near-dup-of": "duplicate (near-identical text)",
    "thin": "too little text",
    "http-4": "http error",
    "http-5": "http error",
    "paywall-or-js": "paywall or JS-only",
    "no-text": "no extractable text",
    "unsupported-type": "unsupported content type",
    "pdf-error": "PDF could not be read",
    "soft-block": "soft block (bot wall, may work later)",
    "robots-disallowed": "disallowed by robots.txt",
    "js-fallback": "JS fallback failed or unavailable",
    "too-large:pdf": "PDF too large (over the PDF cap)",
    "too-large": "response too large",
    "network": "network error",
}


def _reason_label(reason: str | None) -> str:
    if not reason:
        return "unknown"
    for prefix, label in REASON_LABELS.items():
        if reason.startswith(prefix):
            return label if prefix != "near-dup-of" else f"{label} of page {reason.split(':')[-1]}"
    return reason


def write_outputs(ctx: Ctx, status: str, error: str | None = None) -> dict[str, Any]:
    out_dir = ctx.paths.run_dir(ctx.run_id)
    counts = ctx.store.counts(ctx.run_id)
    gate = ctx.gate.snapshot()
    subquestions = ctx.store.subquestions(ctx.run_id)
    pages = ctx.store.run_pages(ctx.run_id)

    claims_info = claim_stats(ctx.store, ctx.cfg.run.project)
    graph_info: dict[str, int] = {"entities": 0, "edges": 0, "contested_edges": 0,
                                 "retired_edges": 0}
    hub_line = ""
    if claims_info["claims"]:
        graph_info = build_graph(ctx.store, ctx.cfg.run.project)
        export_graphml(ctx.store, ctx.cfg.run.project, out_dir / "graph.graphml")
        export_svg(ctx.store, ctx.cfg.run.project, out_dir / "graph.svg")
        hubs = top_hubs(ctx.store, ctx.cfg.run.project, limit=6)
        hub_line = ", ".join(f"{h['name']} ({h['degree']})" for h in hubs)

    extraction: dict[str, Any] = {}
    note = ctx.store.conn.execute(
        "SELECT body FROM notes WHERE run_id = ? AND kind = 'claims' ORDER BY id DESC LIMIT 1",
        (ctx.run_id,),
    ).fetchone()
    if note and note["body"]:
        try:
            extraction = json.loads(note["body"])
        except json.JSONDecodeError:
            extraction = {}

    per_sq: dict[int, dict[str, int]] = {}
    for row in ctx.store.conn.execute(
        "SELECT subquestion_id, COUNT(*) AS q, COALESCE(SUM(n_results),0) AS r"
        " FROM queries WHERE run_id = ? AND status = 'done' GROUP BY subquestion_id",
        (ctx.run_id,),
    ).fetchall():
        per_sq[int(row["subquestion_id"] or 0)] = {"queries": int(row["q"]), "results": int(row["r"])}
    gap_cfg = getattr(ctx.cfg, "gap", None)
    min_verified = int(getattr(gap_cfg, "min_verified_per_subquestion", 1))
    from ..phases.p5b_gaps import coverage_snapshot
    coverage_rows = coverage_snapshot(ctx.store, ctx.run_id, ctx.cfg.run.project, min_verified)
    passes = [dict(row) for row in ctx.store.conn.execute(
        "SELECT pass_no, COUNT(*) AS queries, COALESCE(SUM(n_results),0) AS results"
        " FROM queries WHERE run_id = ? AND status = 'done' GROUP BY pass_no ORDER BY pass_no",
        (ctx.run_id,),
    ).fetchall()]
    current_pass = int((ctx.store.run(ctx.run_id) or {}).get("pass_no") or 1)

    fetched = pages.get("fetched", [])
    duplicates = pages.get("duplicate", [])
    rejected = pages.get("rejected", [])
    known = pages.get("known", [])
    candidates = pages.get("candidate", [])

    lines: list[str] = []
    brief = parse_brief(ctx.cfg.run.question)
    lines.append(f"# Coverage — {brief.question or ctx.cfg.run.question}")
    lines.append("")
    lines.append(f"- run: `{ctx.run_id}`")
    lines.append(f"- project: `{ctx.run['project']}`")
    lines.append(f"- status: **{status}**" + (f" ({error})" if error else ""))
    lines.append(f"- search backend: `{ctx.search.backend()}`")
    lines.append(f"- planner: `{ctx.cfg.models.planner}` · embedder: `{ctx.cfg.models.embedder}`")
    lines.append(f"- budget: {gate['elapsed_min']} min of {gate['caps']['wall_clock_min']} "
                 f"({gate['ratio'] * 100:.0f}%), {gate['pages']} of {gate['caps']['max_pages']} pages, "
                 f"{gate['tokens_in'] + gate['tokens_out']:,} of {gate['caps']['max_tokens']:,} tokens")
    lines.append("")
    lines.append("## Subquestions")
    lines.append("")
    lines.append("| # | Subquestion | Queries | Results | Verified claims | Status |")
    lines.append("|---|---|---|---|---|---|")
    coverage_by_id = {row["id"]: row for row in coverage_rows}
    for i, sq in enumerate(subquestions, 1):
        stats = per_sq.get(sq["id"], {"queries": 0, "results": 0})
        cov = coverage_by_id.get(int(sq["id"]), {"verified_claims": 0, "resolved": False})
        cov_status = "covered" if cov["resolved"] else "coverage gap"
        lines.append(
            f"| {i} | {sq['question']} | {stats['queries']} | {stats['results']} | "
            f"{cov['verified_claims']} | {cov_status} |"
        )
    lines.append("")
    lines.append(f"Research passes run: {current_pass}.")
    lines.append("")
    if passes:
        lines.append("| Pass | Queries | Results |")
        lines.append("|---|---|---|")
        for item in passes:
            lines.append(f"| {item['pass_no']} | {item['queries']} | {item['results']} |")
        lines.append("")
    lines.append("## Corpus")
    lines.append("")
    lines.append("| Metric | Value |")
    lines.append("|---|---|")
    lines.append(f"| candidates found | {len(candidates)} |")
    lines.append(f"| pages ingested | {len(fetched)} |")
    lines.append(f"| already known to project | {len(known)} |")
    lines.append(f"| duplicates dropped | {len(duplicates)} |")
    lines.append(f"| pages rejected | {len(rejected)} |")
    lines.append(f"| chunks stored | {counts['chunks']} |")
    lines.append(f"| chunks vector-indexed | {ctx.vstore.count()} |")
    total_chars = sum(int(p.get("chars") or 0) for p in fetched)
    lines.append(f"| characters ingested | {total_chars:,} |")
    if fetched:
        lines.append(f"| mean chars/page | {total_chars // max(len(fetched), 1):,} |")
    lines.append("")
    selection_events: list[dict[str, Any]] = []
    for event in ctx.store.conn.execute(
        "SELECT attributes_json FROM run_events WHERE run_id = ?"
        " AND kind = 'source_selection' ORDER BY id",
        (ctx.run_id,),
    ).fetchall():
        try:
            selection_events.append(json.loads(event["attributes_json"] or "{}"))
        except json.JSONDecodeError:
            continue
    tier_rows = ctx.store.conn.execute(
        "SELECT p.tier AS tier, COUNT(*) AS n FROM run_pages rp"
        " JOIN pages p ON p.id = rp.page_id WHERE rp.run_id = ?"
        " GROUP BY p.tier ORDER BY p.tier",
        (ctx.run_id,),
    ).fetchall()
    filtered_tier = sum(int(item.get("filtered_by_tier") or 0) for item in selection_events)
    filtered_domain = sum(int(item.get("filtered_by_domain") or 0) for item in selection_events)
    max_tier = int(getattr(ctx.cfg.quality, "max_source_tier", 3))
    lines.append("## Source selection")
    lines.append("")
    lines.append(
        f"Sources are ranked by domain tier (1 primary, 2 reputable, 3 general, "
        f"4 UGC/content farm). Candidates above `quality.max_source_tier = {max_tier}` "
        "are filtered before fetching; nothing is dropped without a recorded reason."
    )
    lines.append("")
    if tier_rows:
        lines.append("| Tier | Pages linked to this run |")
        lines.append("|---|---|")
        for row in tier_rows:
            lines.append(f"| {row['tier']} | {row['n']} |")
        lines.append("")
    lines.append(f"- filtered above tier cap: {filtered_tier}")
    lines.append(f"- filtered by domain blocklist: {filtered_domain}")
    deny = list(getattr(ctx.cfg.quality, "domain_deny", []) or [])
    allow = list(getattr(ctx.cfg.quality, "domain_allow", []) or [])
    patterns = list(getattr(ctx.cfg.quality, "deprioritize_patterns", []) or [])
    if deny:
        lines.append(f"- `quality.domain_deny`: {', '.join(deny)}")
    if allow:
        lines.append(f"- `quality.domain_allow`: {', '.join(allow)}")
    if patterns:
        lines.append(f"- custom `quality.deprioritize_patterns`: {', '.join(patterns)}")
    elif selection_events:
        lines.append("- `quality.deprioritize_patterns`: packaged default list")
    if any(item.get("cap_reached") for item in selection_events):
        lines.append("- candidate cap was reached; further results were skipped")
    lines.append("")
    lines.append("## Claims and claim graph")
    lines.append("")
    lines.append("| Metric | Value |")
    lines.append("|---|---|")
    lines.append(f"| claims stored | {claims_info['claims']} |")
    lines.append(f"| supported by their chunk | {claims_info.get('verified', 0)} |")
    lines.append(f"| only partly supported | {claims_info.get('partial', 0)} |")
    lines.append(f"| not supported by their chunk | {claims_info.get('unsupported', 0)} |")
    lines.append(f"| contradicted by their chunk | {claims_info.get('contradicted', 0)} |")
    lines.append(f"| not verified yet | {claims_info.get('unverified', 0)} |")
    lines.append(f"| contested claims | {claims_info['contested']} |")
    lines.append(f"| pages with claims | {claims_info['pages_with_claims']} |")
    if extraction:
        lines.append(f"| quote check rejected | {extraction.get('quote_rejected', 0)} of "
                     f"{extraction.get('proposed', 0)} proposed |")
        lines.append(f"| duplicate claims merged | {extraction.get('duplicates', 0)} |")
    lines.append(f"| entities | {graph_info['entities']} |")
    lines.append(f"| edges | {graph_info['edges']} |")
    lines.append(f"| contested edges | {graph_info['contested_edges']} |")
    lines.append(f"| retired edges (superseded) | {graph_info.get('retired_edges', 0)} |")
    lines.append("")
    if hub_line:
        lines.append(f"Most connected: {hub_line}")
        lines.append("")
    if claims_info["claims"]:
        lines.append("`graph.graphml` (Gephi/yEd) and `graph.svg` (one-page view) are in this folder.")
        lines.append("")

    report_path = out_dir / "report.md"
    report_info: dict[str, Any] = {}
    if report_path.exists():
        report_info = {"path": "report.md", "bytes": report_path.stat().st_size}
        note = ctx.store.conn.execute(
            "SELECT body FROM notes WHERE run_id = ? AND kind = 'report' ORDER BY id DESC LIMIT 1",
            (ctx.run_id,),
        ).fetchone()
        if note and note["body"]:
            try:
                report_info.update(json.loads(note["body"]))
            except json.JSONDecodeError:
                pass
        lines.append("## Report")
        lines.append("")
        lines.append(f"`report.md` — {report_info.get('words', 0)} words, "
                     f"{report_info.get('citations', 0)} citations, "
                     f"{report_info.get('sections', 0)} sections, "
                     f"{report_info.get('out_of_scope', 0)} out-of-scope verified claims, "
                     f"{report_info.get('unknown_citations', 0)} rejected citation ids.")
        lines.append("")

    if duplicates or rejected:
        lines.append("## Dropped pages")
        lines.append("")
        lines.append("| URL | Reason |")
        lines.append("|---|---|")
        for page in duplicates + rejected:
            lines.append(f"| {page['url'][:110]} | {_reason_label(page.get('run_reason') or page.get('reason'))} |")
        lines.append("")
    lines.append("## Boundary of this milestone")
    lines.append("")
    if report_info:
        lines.append("M4 report emitted: claims are quote-checked, judged by the verifier model, "
                     "and supported evidence is synthesized where available. Unverified or "
                     "rejected claims are recorded rather than presented as findings.")
    elif claims_info["claims"]:
        lines.append("M3 stops after verification: every claim is quote-checked against its stored "
                     "chunk, judged by the verifier model and graphed. The cited report is M4 and "
                     "has not been written for this run yet.")
        if claims_info.get("unverified"):
            lines.append("")
            lines.append(f"{claims_info['unverified']} claim(s) still wait for a verifier verdict; "
                         "`dr resume <run_id>` retries them.")
    else:
        lines.append("M1 stops after embedding: the corpus is searchable, but claims, the claim graph, "
                     "verification, synthesis and the cited report are M2–M4. Nothing below the stored "
                     "chunks has been summarised by a model yet.")
    lines.append("")

    (out_dir / "coverage.md").write_text("\n".join(lines), encoding="utf-8")

    summary: dict[str, Any] = {
        "run_id": ctx.run_id,
        "project": ctx.run["project"],
        "project_dir": ctx.paths.out.as_posix(),
        "question": ctx.cfg.run.question,
        "brief_question": brief.question,
        "status": status,
        "error": error,
        "phase": (ctx.store.run(ctx.run_id) or {}).get("phase"),
        "started_at": ctx.run["created_at"],
        "search_backend": ctx.search.backend(),
        "models": ctx.cfg.models.model_dump(),
        "prompts": prompt_info(ctx.cfg.prompts.dir or None),
        "cache": (
            ctx.llm.cache_report()
            if hasattr(ctx.llm, "cache_report")
            else {}
        ),
        "budget": gate,
        "claims": claims_info,
        "graph": graph_info,
        "extraction": extraction,
        "report": report_info,
        "passes": passes,
        "source_selection": {
            "max_source_tier": max_tier,
            "filtered_by_tier": filtered_tier,
            "filtered_by_domain": filtered_domain,
            "tier_counts": {str(row["tier"]): int(row["n"]) for row in tier_rows},
            "passes": selection_events,
        },
        "gap_coverage": coverage_rows,
        "counts": {
            "subquestions": len(subquestions),
            "candidates": len(candidates),
            "fetched": len(fetched),
            "known": len(known),
            "duplicates": len(duplicates),
            "rejected": len(rejected),
            "chunks": counts["chunks"],
            "vectors": ctx.vstore.count(),
        },
        "subquestions": subquestions,
    }
    (out_dir / "run_manifest.json").write_text(json.dumps(summary, indent=2, default=str),
                                               encoding="utf-8")
    return summary
