"""P3 — fetch: parallel download, extract, thin/blocked filtering, simhash near-dup."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import TYPE_CHECKING

from ..clean.simhash import near_duplicate, simhash64
from ..tools.fetch import fetch_and_store

if TYPE_CHECKING:
    from ..pipeline import Ctx


def run(ctx: "Ctx") -> None:
    cfg = ctx.cfg
    store = ctx.store
    candidates = store.candidates(ctx.run_id)

    for page in candidates:
        if page["status"] == "fetched":
            store.link_run_page(ctx.run_id, page["id"], "known")
        elif page["status"] in ("rejected", "duplicate"):
            store.link_run_page(ctx.run_id, page["id"], page["status"], page["reason"])

    todo = [p for p in candidates if p["status"] == "new"]
    remaining = max(0, cfg.budget.max_pages - store.pages_ingested(ctx.run_id))
    todo = todo[:remaining]
    if not todo:
        ctx.log("  nothing to fetch")
        return

    known_hashes = store.hashes(cfg.run.project)
    timeout = max(10.0, cfg.search.timeout_s)
    workers = max(1, cfg.concurrency.fetches)
    accepted = dropped = duplicates = 0

    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = {
            pool.submit(fetch_and_store, page["url"], ctx.paths, timeout=timeout): page
            for page in todo
        }
        for future in as_completed(futures):
            page = futures[future]
            result, sha, wall_ms = future.result()
            ctx.gate.record_fetch(page["url"], result.ok, wall_ms, "p3", result.reason or "")

            if not result.ok:
                store.set_page(page["id"], status="rejected", reason=result.reason or "unknown",
                               fetched_at=store.now())
                store.link_run_page(ctx.run_id, page["id"], "rejected", result.reason)
                dropped += 1
                continue
            if result.chars < cfg.quality.min_extract_chars:
                reason = f"thin:{result.chars}"
                store.set_page(page["id"], status="rejected", reason=reason,
                               chars=result.chars, fetched_at=store.now())
                store.link_run_page(ctx.run_id, page["id"], "rejected", reason)
                dropped += 1
                continue

            fingerprint = simhash64(result.text)
            twin = near_duplicate(fingerprint, known_hashes, threshold=3)
            if twin is not None:
                reason = f"near-dup-of:{twin}"
                store.set_page(page["id"], status="duplicate", reason=reason, simhash=f"{fingerprint:016x}",
                               chars=result.chars, fetched_at=store.now())
                store.link_run_page(ctx.run_id, page["id"], "duplicate", reason)
                duplicates += 1
                continue

            known_hashes.append((page["id"], fingerprint))
            store.set_page(
                page["id"],
                status="fetched",
                sha=sha or "",
                title=(result.title or page["title"] or "")[:300],
                published_date=result.published_date,
                lang=result.lang,
                chars=result.chars,
                simhash=f"{fingerprint:016x}",
                fetched_at=store.now(),
                reason=None,
            )
            store.link_run_page(ctx.run_id, page["id"], "fetched")
            accepted += 1

    ctx.log(f"  fetched {accepted}, rejected {dropped}, duplicate {duplicates}")
