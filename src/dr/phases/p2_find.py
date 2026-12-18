"""P2 — find: run search queries in parallel, then rank and store candidates serially."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from typing import TYPE_CHECKING, Any

from ..clean.canon import canonical_url, domain_of, tier_of
from ..tools.search import Result

if TYPE_CHECKING:
    from ..pipeline import Ctx


def _domain_denied(domain: str, deny: list[str]) -> bool:
    for blocked in deny:
        name = (blocked or "").strip().lower().lstrip(".")
        if name and (domain == name or domain.endswith("." + name)):
            return True
    return False


def _search_all(ctx: Ctx, jobs: list[tuple[dict[str, Any], str, int | None]]) -> list[list[Result]]:
    """Run every query, concurrently when ``concurrency.searches`` > 1.

    Results are returned in job order so logging, candidate-cap accounting, and page ids
    stay deterministic regardless of which request finishes first.
    """
    workers = max(1, int(getattr(ctx.cfg.concurrency, "searches", 1)))
    limit = ctx.cfg.search.results_per_query

    def one(query: str) -> list[Result]:
        return ctx.search.search(query, n=limit)

    if workers == 1 or len(jobs) <= 1:
        return [one(query) for _, query, _ in jobs]
    with ThreadPoolExecutor(
        max_workers=min(workers, len(jobs)), thread_name_prefix="dr-search"
    ) as pool:
        return list(pool.map(one, [query for _, query, _ in jobs]))


def run(ctx: Ctx) -> None:
    cfg = ctx.cfg
    store = ctx.store
    run = store.run(ctx.run_id) or getattr(ctx, "run", None) or {}
    pass_no = int(run.get("pass_no") or 1)
    if isinstance(getattr(ctx, "run", None), dict):
        ctx.run["pass_no"] = pass_no
    subquestions = store.subquestions(ctx.run_id)
    if not subquestions:
        ctx.log("  no subquestions to search")
        return
    by_id = {int(sq["id"]): sq for sq in subquestions}

    if pass_no > 1:
        planned = store.planned_queries(ctx.run_id, pass_no)
        jobs: list[tuple[dict[str, Any], str, int | None]] = []
        for row in planned:
            sq = by_id.get(int(row["subquestion_id"] or 0))
            if sq is not None:
                jobs.append((sq, row["q"], int(row["id"])))
        if not jobs:
            ctx.log(f"  no pending queries planned for pass {pass_no}")
            return
    else:
        jobs = [(sq, query, None) for sq in subquestions for query in sq["queries"]]
    if not jobs:
        ctx.log("  no queries to run")
        return

    # Candidates are cheap, ingested pages are not: cap the frontier, but never skip a
    # subquestion's queries — a query that returns only known pages still proves coverage.
    candidate_cap = max(int(cfg.budget.max_pages * 2), 8)
    known_in_project = len(store.project_pages(cfg.run.project))
    added = 0
    filtered_by_tier = 0
    filtered_by_domain = 0
    capped_logged = False

    results_per_job = _search_all(ctx, jobs)
    reranker = getattr(ctx, "reranker", None)

    for (sq, query, query_id), results in zip(jobs, results_per_job, strict=True):
        if reranker is not None:
            results = reranker.rerank(query, results)
        if query_id is not None:
            store.finish_query(query_id, ctx.search.backend(), len(results))
        else:
            store.add_query(
                ctx.run_id, sq["id"], query, ctx.search.backend(), len(results),
                pass_no=pass_no,
            )
        for rank, result in enumerate(results, 1):
            canon = canonical_url(result.url)
            if not canon.startswith(("http://", "https://")):
                continue
            domain = domain_of(canon)
            if not domain:
                continue
            if _domain_denied(domain, cfg.quality.domain_deny):
                filtered_by_domain += 1
                continue
            page = store.conn.execute(
                "SELECT * FROM pages WHERE project = ? AND canon_url = ?",
                (cfg.run.project, canon),
            ).fetchone()
            if page:
                store.link_run_page_subquestion(
                    ctx.run_id, page["id"], sq["id"], pass_no
                )
                if page["status"] == "fetched":
                    store.link_run_page(
                        ctx.run_id, page["id"], "known", rank=rank, pass_no=pass_no
                    )
                elif page["status"] == "new":
                    store.link_run_page(
                        ctx.run_id, page["id"], "candidate", rank=rank, pass_no=pass_no
                    )
                continue
            if added >= candidate_cap:
                if not capped_logged:
                    ctx.log(f"  candidate cap reached ({candidate_cap}); queries continue")
                    capped_logged = True
                continue
            tier = tier_of(canon, cfg.quality)
            if tier > cfg.quality.max_source_tier:
                filtered_by_tier += 1
                continue
            if tier == 4 and added >= cfg.budget.max_pages:
                continue  # UGC only once better sources are exhausted
            page_id, created = store.upsert_page(
                cfg.run.project, result.url, canon, domain, tier, result.title or None
            )
            if created:
                added += 1
            store.link_run_page_subquestion(ctx.run_id, page_id, sq["id"], pass_no)
            store.link_run_page(run_id=ctx.run_id, page_id=page_id, state="candidate",
                                rank=rank, pass_no=pass_no)

    denied_note = f", {filtered_by_domain} denied by domain" if filtered_by_domain else ""
    ctx.log(f"  {added} new candidates ({known_in_project} pages already in this project, "
            f"{filtered_by_tier} filtered above tier {cfg.quality.max_source_tier}"
            f"{denied_note})")
    tier_counts = {
        str(row["tier"]): int(row["n"])
        for row in store.conn.execute(
            "SELECT p.tier AS tier, COUNT(*) AS n FROM run_pages rp"
            " JOIN pages p ON p.id = rp.page_id WHERE rp.run_id = ?"
            " GROUP BY p.tier",
            (ctx.run_id,),
        ).fetchall()
    }
    store.add_event(
        ctx.run_id, "source_selection",
        f"{added} new candidates; {filtered_by_tier} filtered above tier "
        f"{cfg.quality.max_source_tier}, {filtered_by_domain} filtered by domain",
        phase="p2",
        attributes={
            "pass_no": pass_no,
            "candidate_cap": candidate_cap,
            "cap_reached": capped_logged,
            "max_source_tier": int(cfg.quality.max_source_tier),
            "filtered_by_tier": filtered_by_tier,
            "filtered_by_domain": filtered_by_domain,
            "tier_counts": tier_counts,
            "domain_deny": list(cfg.quality.domain_deny),
            "domain_allow": list(cfg.quality.domain_allow),
            "deprioritize_patterns": list(cfg.quality.deprioritize_patterns),
        },
    )
