"""M2 — claim extraction: chunk -> claim cards, with code-side quote validation.

The model never emits ids, dates or statuses: code adds them, because every field the
model fills is a field it can hallucinate (§10.2).
"""

from __future__ import annotations

import json
import re
from typing import TYPE_CHECKING, Any

from .clean.chunk import est_tokens
from .clean.triples import key_of, normalize_triple
from .llm import LLMError
from .prompting import load_prompt, resolve_prompt
from .vstore import VStoreError

if TYPE_CHECKING:
    from .pipeline import Ctx

BATCH_CHUNKS = 2
MAX_CHUNKS_PER_PAGE = 8
MAX_CLAIMS_PER_CHUNK = 5
MAX_QUOTE_WORDS = 20
MIN_QUOTE_CHARS = 15
# Groot often uses more than 4,200 completion tokens before finishing extraction. Start at the
# client's retry ceiling so a truncated reply does not require replaying the same prompt.
MAX_OUTPUT_TOKENS = 8192
BATCH_RESERVE_TOKENS = MAX_OUTPUT_TOKENS + 800

CLAIM_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "claims": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "chunk": {"type": "integer"},
                    "subject": {"type": "string"},
                    "predicate": {"type": "string"},
                    "object": {"type": "string"},
                    "quote": {"type": "string"},
                },
                "required": ["chunk", "subject", "predicate", "object", "quote"],
                "additionalProperties": False,
            },
        }
    },
    "required": ["claims"],
    "additionalProperties": False,
}

SYSTEM = load_prompt("extractor", "claims")

TIER_CONFIDENCE = {1: 0.85, 2: 0.75, 3: 0.60, 4: 0.45}
VERDICT_DELTA = {"supported": 0.10, "partial": -0.10,
                  "unsupported": -0.25, "contradicted": -0.35}

_WS = re.compile(r"\s+")


def claim_confidence(tier: int | None, verdict: str | None = None) -> float:
    """Initial confidence from source tier, adjusted by the verifier verdict."""
    try:
        base = TIER_CONFIDENCE.get(int(tier or 3), 0.60)
    except (TypeError, ValueError):
        base = 0.60
    delta = VERDICT_DELTA.get(verdict or "", 0.0)
    return round(min(0.99, max(0.05, base + delta)), 2)


def _norm(text: str) -> str:
    return _WS.sub(" ", (text or "")).strip()


def quote_in_chunk(quote: str, chunk_text: str) -> bool:
    """The citation gate: the quote has to actually exist in the chunk.

    Whitespace is collapsed and case ignored (models recapitalise and re-wrap), but the
    words themselves must be present — no paraphrase, no stitching.
    """
    q = _norm(quote).strip("\"'“”")
    if len(q) < MIN_QUOTE_CHARS:
        return False
    return q.lower() in _norm(chunk_text).lower()


def _next_evidence_number(store, project: str) -> int:
    row = store.conn.execute(
        "SELECT MAX(CAST(SUBSTR(evidence_id, 4) AS INTEGER)) FROM claims"
        " WHERE project = ? AND evidence_id LIKE 'EV-%'",
        (project,),
    ).fetchone()
    return int(row[0] or 0) + 1


def _existing_keys(store, project: str) -> set[str]:
    rows = store.conn.execute(
        "SELECT subject, predicate, object FROM claims WHERE project = ?", (project,)
    ).fetchall()
    return {key_of(r["subject"], r["predicate"], r["object"]) for r in rows}


def _batches(chunks: list[dict[str, Any]], usable_tokens: int,
             batch_chunks: int = BATCH_CHUNKS):
    batch: list[dict[str, Any]] = []
    total = 0
    for chunk in chunks:
        size = est_tokens(chunk["text"])
        if batch and (total + size > usable_tokens or len(batch) >= batch_chunks):
            yield batch
            batch, total = [], 0
        batch.append(chunk)
        total += size
    if batch:
        yield batch


def _prompt(page: dict[str, Any], chunks: list[dict[str, Any]]) -> str:
    lines = [
        f"PAGE: {page.get('title') or page.get('url')}",
        f"URL: {page.get('url')}",
        f"PUBLISHED: {page.get('published_date') or 'unknown'}",
        "",
        "CHUNKS",
    ]
    for i, chunk in enumerate(chunks):
        lines.append(f"[{i}] {chunk['text']}")
    return "\n\n".join(lines)


def _rank_chunk_ids(ctx: Ctx, page_id: int, chunks: list[dict[str, Any]],
                    query_vectors: list[list[float]],
                    max_chunks: int = MAX_CHUNKS_PER_PAGE) -> tuple[set[int], bool]:
    if len(chunks) <= max_chunks:
        return {int(chunk["id"]) for chunk in chunks}, False
    if not query_vectors:
        return {int(chunk["id"]) for chunk in chunks[:max_chunks]}, True

    distances: dict[int, float] = {}
    try:
        for vector in query_vectors:
            for hit in ctx.vstore.search(
                vector, k=max_chunks, where=f"page_id = {page_id}"
            ):
                chunk_id = int(hit["id"])
                distance = float(hit.get("_distance", 1.0))
                distances[chunk_id] = min(distance, distances.get(chunk_id, 1.0))
    except VStoreError as exc:
        ctx.log(f"  chunk relevance ranking failed for page {page_id}: {exc}")
        return {int(chunk["id"]) for chunk in chunks[:max_chunks]}, True

    ranked = sorted(
        (chunk for chunk in chunks if int(chunk["id"]) in distances),
        key=lambda chunk: (distances[int(chunk["id"])], int(chunk["idx"])),
    )
    ranking_fallback = len(ranked) < max_chunks
    selected = ranked[:max_chunks]
    if len(selected) < max_chunks:
        selected_ids = {int(chunk["id"]) for chunk in selected}
        selected.extend(
            chunk for chunk in chunks
            if int(chunk["id"]) not in selected_ids
        )
        selected = selected[:max_chunks]
    if not ranked:
        ctx.log(f"  no indexed chunks for page {page_id}; using the first "
                f"{max_chunks} chunks")
        return {int(chunk["id"]) for chunk in selected}, True
    return {int(chunk["id"]) for chunk in selected}, ranking_fallback


def extract_for_project(ctx: Ctx, *, max_pages: int | None = None) -> dict[str, int]:
    """Extract claims from every pending source chunk in the project."""
    store = ctx.store
    project = ctx.cfg.run.project
    rows = store.conn.execute(
        "SELECT p.* FROM pages p"
        " WHERE p.project = ? AND p.status = 'fetched'"
        "   AND EXISTS (SELECT 1 FROM chunks c WHERE c.page_id = p.id"
        "               AND c.claim_status = 'pending')"
        " ORDER BY p.id",
        (project,),
    ).fetchall()
    pages = [dict(r) for r in rows]
    if max_pages:
        pages = pages[:max_pages]

    digest = getattr(ctx.cfg, "digest", None)
    batch_chunks = int(getattr(digest, "batch_chunks", BATCH_CHUNKS))
    max_chunks_per_page = int(getattr(digest, "max_chunks_per_page", MAX_CHUNKS_PER_PAGE))
    max_claims_per_chunk = int(getattr(digest, "max_claims_per_chunk", MAX_CLAIMS_PER_CHUNK))
    max_quote_words = int(getattr(digest, "max_quote_words", MAX_QUOTE_WORDS))
    stats = {"pages": 0, "proposed": 0, "accepted": 0, "quote_rejected": 0,
             "empty_rejected": 0, "duplicates": 0, "truncated": 0, "failed_chunks": 0,
             "skipped_chunks": 0, "ranking_fallback_pages": 0,
             "batch_chunks": batch_chunks,
             "max_claims_per_chunk": max_claims_per_chunk,
             "max_quote_words": max_quote_words,
             "max_chunks_per_page": max_chunks_per_page}
    if not pages:
        return stats

    prior_claims = store.conn.execute(
        "SELECT COUNT(*) FROM claims WHERE run_id = ?", (ctx.run_id,)
    ).fetchone()[0]
    prior_complete_chunks = store.conn.execute(
        "SELECT COUNT(*) FROM chunks WHERE project = ? AND claim_status = 'complete'",
        (project,),
    ).fetchone()[0]
    store.conn.execute(
        "INSERT INTO notes (run_id, ts, kind, body) VALUES (?,?,?,?)",
        (ctx.run_id, store.now(), "claims_profile", json.dumps({
            "batch_chunks": batch_chunks,
            "max_claims_per_chunk": max_claims_per_chunk,
            "max_quote_words": max_quote_words,
            "prior_claims": int(prior_claims),
            "prior_complete_chunks": int(prior_complete_chunks),
        })),
    )
    store.conn.commit()

    query_vectors: list[list[float]] = []
    if any(len(store.chunks_for_page(page["id"])) > max_chunks_per_page for page in pages):
        subquestions = store.subquestions(ctx.run_id)
        queries = [item["question"] for item in subquestions] or [ctx.cfg.run.question]
        try:
            query_vectors = ctx.llm.embed(queries)
        except LLMError as exc:
            ctx.log(f"  chunk relevance embeddings unavailable ({exc}); using source order")

    seen = _existing_keys(store, project)
    evidence = _next_evidence_number(store, project)

    # Batch against the context the model is actually loaded with: LM Studio JIT-loads at its
    # own default, which can be half of models.context_window, and an over-long prompt silently
    # truncates instead of failing.
    loaded = ctx.llm.loaded_context(ctx.cfg.models.extractor)
    window = min(ctx.cfg.models.context_window, loaded or ctx.cfg.models.context_window)
    usable = max(1200, window - BATCH_RESERVE_TOKENS)
    ctx.log(f"  extractor context {window} tokens -> {usable} usable per batch")

    for page in pages:
        all_chunks = store.chunks_for_page(page["id"])
        pending = [chunk for chunk in all_chunks if chunk["claim_status"] == "pending"]
        if not pending:
            continue
        selected_ids, ranking_fallback = _rank_chunk_ids(
            ctx, page["id"], all_chunks, query_vectors, max_chunks=max_chunks_per_page
        )
        link = store.conn.execute(
            "SELECT rps.subquestion_id, rps.pass_no FROM run_page_subquestions rps"
            " LEFT JOIN subquestions s ON s.id = rps.subquestion_id"
            " WHERE rps.run_id = ? AND rps.page_id = ?"
            " ORDER BY s.ordinal, rps.subquestion_id LIMIT 1",
            (ctx.run_id, page["id"]),
        ).fetchone()
        claim_subquestion = int(link["subquestion_id"]) if link else None
        claim_pass = int(link["pass_no"]) if link else int(
            (getattr(ctx, "run", None) or {}).get("pass_no") or 1
        )
        if ranking_fallback:
            stats["ranking_fallback_pages"] += 1
        skipped = [chunk for chunk in pending if int(chunk["id"]) not in selected_ids]
        if skipped:
            store.conn.executemany(
                "UPDATE chunks SET claim_status = 'skipped', claim_error = ? WHERE id = ?",
                [("outside the source's relevance-ranked chunk limit", chunk["id"])
                 for chunk in skipped],
            )
            store.conn.commit()
            stats["skipped_chunks"] += len(skipped)
            ctx.log(f"  skipped {len(skipped)} low-ranked chunks from {page['url'][:70]}")
        chunks = [chunk for chunk in pending if int(chunk["id"]) in selected_ids]
        if not chunks:
            continue
        stats["pages"] += 1
        before = stats["accepted"]

        system = resolve_prompt(ctx.cfg, "extractor", "claims", SYSTEM)
        queue = [list(b) for b in _batches(chunks, usable, batch_chunks)]
        while queue:
            batch = queue.pop(0)
            # output budget cannot eat into the prompt we just sent
            spent_in = sum(est_tokens(c["text"]) for c in batch) + est_tokens(system) + 600
            out_budget = max(1200, min(MAX_OUTPUT_TOKENS, window - spent_in))
            try:
                payload, meta = ctx.llm.structured(
                    ctx.cfg.models.extractor,
                    system,
                    _prompt(page, batch),
                    CLAIM_SCHEMA,
                    schema_name="claims",
                    max_tokens=out_budget,
                    phase="p4",
                    with_meta=True,
                    retry_on_length=False,
                    partial_array_key="claims",
                )
            except LLMError as exc:
                # a cut-off reply is not a bad page: the batch was too big for the budget
                stats["truncated"] += 1
                if len(batch) > 1:
                    mid = len(batch) // 2
                    queue[:0] = [batch[:mid], batch[mid:]]
                    ctx.log(f"  batch of {len(batch)} came back unreadable on "
                            f"{page['url'][:40]}; retrying as {mid}+{len(batch) - mid}")
                else:
                    store.conn.execute(
                        "UPDATE chunks SET claim_status = 'failed', claim_error = ? WHERE id = ?",
                        (str(exc)[:500], batch[0]["id"]),
                    )
                    store.conn.commit()
                    stats["failed_chunks"] += 1
                    ctx.log(f"  extraction failed on {page['url'][:60]}: {exc}")
                continue
            if meta.get("finish") == "length":
                stats["truncated"] += 1
                ctx.log(f"  output hit the {out_budget}-token cap on {page['url'][:40]}; "
                        "keeping valid claims and retrying chunks with none")

            per_chunk: dict[int, int] = {}
            for raw in payload.get("claims", []):
                stats["proposed"] += 1
                try:
                    idx = int(raw.get("chunk", -1))
                except (TypeError, ValueError):
                    idx = -1
                if idx < 0 or idx >= len(batch):
                    stats["empty_rejected"] += 1
                    continue
                if per_chunk.get(idx, 0) >= max_claims_per_chunk:
                    stats["empty_rejected"] += 1
                    continue

                subject = _norm(raw.get("subject", ""))
                predicate = _norm(raw.get("predicate", ""))
                obj = _norm(raw.get("object", ""))
                quote = _norm(raw.get("quote", ""))
                if not (subject and predicate and obj and quote):
                    stats["empty_rejected"] += 1
                    continue
                if len(quote.split()) > max_quote_words:
                    stats["empty_rejected"] += 1
                    continue

                chunk = batch[idx]
                if not quote_in_chunk(quote, chunk["text"]):
                    stats["quote_rejected"] += 1
                    continue

                key = key_of(subject, predicate, obj)
                if key in seen:
                    stats["duplicates"] += 1
                    continue

                store.conn.execute(
                    "INSERT INTO claims (project, run_id, subject, predicate, object, quote, kind,"
                    " confidence, source_page, source_chunk, evidence_id, status, contested,"
                    " subquestion_id, pass_no, created_at)"
                    " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (project, ctx.run_id, subject, predicate, obj, quote,
                     "fact", claim_confidence(page.get("tier")), page["id"], chunk["id"],
                     f"EV-{evidence:05d}", "reported", 0, claim_subquestion, claim_pass,
                     store.now()),
                )
                evidence += 1
                seen.add(key)
                per_chunk[idx] = per_chunk.get(idx, 0) + 1
                stats["accepted"] += 1

            if meta.get("finish") == "length":
                accepted_chunks = [
                    chunk for idx, chunk in enumerate(batch) if per_chunk.get(idx, 0) > 0
                ]
                empty_chunks = [
                    chunk for idx, chunk in enumerate(batch) if per_chunk.get(idx, 0) == 0
                ]
                store.conn.executemany(
                    "UPDATE chunks SET claim_status = 'complete', claim_error = ? WHERE id = ?",
                    [("partial claims salvaged from an output-limited response", chunk["id"])
                     for chunk in accepted_chunks],
                )
                if empty_chunks:
                    if len(empty_chunks) == 1 and len(batch) == 1:
                        store.conn.execute(
                            "UPDATE chunks SET claim_status = 'failed', claim_error = ? WHERE id = ?",
                            ("model output reached token limit without a usable claim",
                             empty_chunks[0]["id"]),
                        )
                        stats["failed_chunks"] += 1
                    elif len(empty_chunks) > 1:
                        mid = len(empty_chunks) // 2
                        queue[:0] = [empty_chunks[:mid], empty_chunks[mid:]]
                    else:
                        queue.insert(0, empty_chunks)
                store.conn.commit()
            else:
                store.conn.executemany(
                    "UPDATE chunks SET claim_status = 'complete', claim_error = NULL WHERE id = ?",
                    [(chunk["id"],) for chunk in batch],
                )
                store.conn.commit()

        ctx.log(f"  +{stats['accepted'] - before} claims <- {page['url'][:70]}")

    mark_contested(store, project)
    store.conn.execute(
        "INSERT INTO notes (run_id, ts, kind, body) VALUES (?,?,?,?)",
        (ctx.run_id, store.now(), "claims", json.dumps(stats)),
    )
    store.conn.commit()
    ctx.log(f"  claims: {stats['accepted']} accepted, {stats['quote_rejected']} failed the "
            f"quote check, {stats['duplicates']} duplicates, {stats['failed_chunks']} chunks failed, "
            f"{stats['skipped_chunks']} skipped")
    return stats


def mark_contested(store, project: str) -> int:
    """Same (subject, predicate) with different objects: both sides are kept and flagged."""
    rows = store.conn.execute(
        "SELECT id, subject, predicate, object, source_page FROM claims WHERE project = ?",
        (project,),
    ).fetchall()
    groups: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for row in rows:
        subject, predicate, _ = normalize_triple(
            row["subject"], row["predicate"], row["object"]
        )
        groups.setdefault((subject, predicate), []).append(dict(row))
    flagged = 0
    for claims in groups.values():
        objects = {
            normalize_triple(c["subject"], c["predicate"], c["object"])[2]
            for c in claims
        }
        sources = {c["source_page"] for c in claims if c["source_page"] is not None}
        if len(objects) > 1 and len(sources) > 1:
            for claim in claims:
                store.conn.execute("UPDATE claims SET contested = 1 WHERE id = ?", (claim["id"],))
                flagged += 1
    store.conn.commit()
    return flagged


def claim_stats(store, project: str) -> dict[str, int]:
    row = store.conn.execute(
        "SELECT COUNT(*) AS total, COALESCE(SUM(contested),0) AS contested FROM claims WHERE project = ?",
        (project,),
    ).fetchone()
    pages = store.conn.execute(
        "SELECT COUNT(DISTINCT source_page) FROM claims WHERE project = ?", (project,)
    ).fetchone()[0]
    statuses = {r["status"]: int(r["n"]) for r in store.conn.execute(
        "SELECT COALESCE(status, 'reported') AS status, COUNT(*) AS n FROM claims"
        " WHERE project = ? GROUP BY COALESCE(status, 'reported')", (project,)
    ).fetchall()}
    return {
        "claims": int(row["total"]),
        "contested": int(row["contested"]),
        "pages_with_claims": int(pages),
        "verified": statuses.get("verified", 0),
        "partial": statuses.get("partial", 0),
        "unsupported": statuses.get("unsupported", 0),
        "contradicted": statuses.get("contradicted", 0),
        "unverified": statuses.get("reported", 0),
    }
