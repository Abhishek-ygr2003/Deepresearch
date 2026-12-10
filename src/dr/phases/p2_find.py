"""P2 — find: run every query, canonicalise, rank by source tier, store candidates."""

from __future__ import annotations

from typing import TYPE_CHECKING

from ..clean.canon import canonical_url, domain_of, tier_of

if TYPE_CHECKING:
    from ..pipeline import Ctx


def run(ctx: "Ctx") -> None:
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
    capped_logged = False

    for sq in subquestions:
        for query in sq["queries"]:
            results = ctx.search.search(query, n=cfg.search.results_per_query)
            ctx.store.add_query(ctx.run_id, sq["id"], query, ctx.search.backend(), len(results))
            for result in results:
                canon = canonical_url(result.url)
                if not canon.startswith(("http://", "https://")):
                    continue
                domain = domain_of(canon)
                if not domain:
                    continue
                page = ctx.store.conn.execute(
                    "SELECT * FROM pages WHERE project = ? AND canon_url = ?",
                    (cfg.run.project, canon),
                ).fetchone()
                if page:
                    if page["status"] == "fetched":
                        ctx.store.link_run_page(ctx.run_id, page["id"], "known")
                    continue
                if added >= candidate_cap:
                    if not capped_logged:
                        ctx.log(f"  candidate cap reached ({candidate_cap}); queries continue")
                        capped_logged = True
                    continue
                tier = tier_of(canon)
                if tier == 4 and added >= cfg.budget.max_pages:
                    continue  # UGC only once better sources are exhausted
                page_id, created = ctx.store.upsert_page(
                    cfg.run.project, result.url, canon, domain, tier, result.title or None
                )
                if created:
                    added += 1
                    ctx.store.link_run_page(ctx.run_id, page_id, "candidate")

    ctx.log(f"  {added} new candidates ({known_in_project} pages already in this project)")
