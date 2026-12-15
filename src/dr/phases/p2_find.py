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


def _search_all(ctx: Ctx, jobs: list[tuple[dict[str, Any], str]]) -> list[list[Result]]:
    """Run every query, concurrently when ``concurrency.searches`` > 1.

    Results are returned in job order so logging, candidate-cap accounting, and page ids
    stay deterministic regardless of which request finishes first.
    """
    workers = max(1, int(getattr(ctx.cfg.concurrency, "searches", 1)))
    limit = ctx.cfg.search.results_per_query

    def one(query: str) -> list[Result]:
        return ctx.search.search(query, n=limit)

    if workers == 1 or len(jobs) <= 1:
        return [one(query) for _, query in jobs]
    with ThreadPoolExecutor(
        max_workers=min(workers, len(jobs)), thread_name_prefix="dr-search"
    ) as pool:
        return list(pool.map(one, [query for _, query in jobs]))


def run(ctx: Ctx) -> None:
    cfg = ctx.cfg
    subquestions = ctx.store.subquestions(ctx.run_id)
    if not subquestions:
        ctx.log("  no subquestions to search")
        return

    # Candidates are cheap, ingested pages are not: cap the frontier, but never skip a
    # subquestion's queries — a query that returns only known pages still proves coverage.
    candidate_cap = max(int(cfg.budget.max_pages * 2), 8)
    known_in_project = len(ctx.store.project_pages(cfg.run.project))
    added = 0
    filtered_by_tier = 0
    filtered_by_domain = 0
    capped_logged = False

    jobs = [(sq, query) for sq in subquestions for query in sq["queries"]]
    results_per_job = _search_all(ctx, jobs)
    reranker = getattr(ctx, "reranker", None)

    for (sq, query), results in zip(jobs, results_per_job, strict=True):
        if reranker is not None:
            results = reranker.rerank(query, results)
        ctx.store.add_query(ctx.run_id, sq["id"], query, ctx.search.backend(), len(results))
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
            page = ctx.store.conn.execute(
                "SELECT * FROM pages WHERE project = ? AND canon_url = ?",
                (cfg.run.project, canon),
            ).fetchone()
            if page:
                if page["status"] == "fetched":
                    ctx.store.link_run_page(ctx.run_id, page["id"], "known", rank=rank)
                continue
            if added >= candidate_cap:
                if not capped_logged:
                    ctx.log(f"  candidate cap reached ({candidate_cap}); queries continue")
                    capped_logged = True
                continue
            tier = tier_of(canon)
            if tier > cfg.quality.max_source_tier:
                filtered_by_tier += 1
                continue
            if tier == 4 and added >= cfg.budget.max_pages:
                continue  # UGC only once better sources are exhausted
            page_id, created = ctx.store.upsert_page(
                cfg.run.project, result.url, canon, domain, tier, result.title or None
            )
            if created:
                added += 1
            ctx.store.link_run_page(ctx.run_id, page_id, "candidate", rank=rank)

    denied_note = f", {filtered_by_domain} denied by domain" if filtered_by_domain else ""
    ctx.log(f"  {added} new candidates ({known_in_project} pages already in this project, "
            f"{filtered_by_tier} filtered above tier {cfg.quality.max_source_tier}"
            f"{denied_note})")
