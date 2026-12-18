"""M3 — verification: the verifier model checks every claim against its own chunk.

The quote gate in `claims.py` proved the words exist. Verification asks the next
question: does the chunk actually *say* the claim? The model answers from the chunk
only; code owns the status, the timestamp and the integrity re-check.
"""

from __future__ import annotations

import json
import re
from typing import TYPE_CHECKING, Any

from .claims import claim_confidence, quote_in_chunk
from .clean.chunk import est_tokens
from .llm import LLMError
from .prompting import load_prompt, resolve_prompt

if TYPE_CHECKING:
    from .pipeline import Ctx

MAX_CLAIMS_PER_CALL = 16
MAX_CHUNKS_PER_CALL = 4
# Start at the client's retry ceiling to avoid replaying verifier prompts that Groot truncates.
MAX_OUTPUT_TOKENS = 8192
RESERVE_TOKENS = MAX_OUTPUT_TOKENS + 900
VERDICTS = ("supported", "partial", "unsupported", "contradicted")
STATUS_OF = {
    "supported": "verified",
    "partial": "partial",
    "unsupported": "unsupported",
    "contradicted": "contradicted",
}

VERIFY_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "results": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "claim": {"type": "integer"},
                    "verdict": {"type": "string",
                                "enum": ["supported", "partial", "unsupported", "contradicted"]},
                    "quote_ok": {"type": "boolean"},
                    "reason": {"type": "string"},
                },
                "required": ["claim", "verdict", "quote_ok", "reason"],
                "additionalProperties": False,
            },
        }
    },
    "required": ["results"],
    "additionalProperties": False,
}

SYSTEM = load_prompt("verifier", "verify")

_WS = re.compile(r"\s+")


def _norm(text: str) -> str:
    return _WS.sub(" ", (text or "")).strip()


def _clamp(text: str, limit: int = 300) -> str:
    return _norm(text)[:limit]


def _claim_text(claim: dict[str, Any]) -> str:
    return (f"{claim['subject']} | {claim['predicate']} | {claim['object']} "
            f"quote: \"{claim['quote']}\"")


def _prompt(chunk_texts: dict[int, str], claims: list[dict[str, Any]]) -> str:
    lines = ["SOURCE CHUNKS"]
    for chunk_id, text in chunk_texts.items():
        lines.extend([f"[CHUNK {chunk_id}]", '"""', text, '"""'])
    lines.extend(["", "CLAIMS"])
    for i, claim in enumerate(claims):
        lines.append(
            f"[{i}] source chunk [{claim['source_chunk']}]: {_claim_text(claim)}"
        )
    lines.append("")
    lines.append("Judge each claim only against the source chunk named on its line.")
    return "\n".join(lines)


def _batches(rows: list[dict[str, Any]], chunk_texts: dict[int, str], usable: int,
             system: str = SYSTEM, max_claims: int = MAX_CLAIMS_PER_CALL,
             max_chunks: int = MAX_CHUNKS_PER_CALL):
    batch: list[dict[str, Any]] = []
    chunk_ids: set[int] = set()
    spent = est_tokens(system) + 600
    for row in rows:
        chunk_id = int(row["source_chunk"] or 0)
        claim_tokens = est_tokens(_claim_text(row))
        chunk_tokens = est_tokens(chunk_texts[chunk_id]) if chunk_id not in chunk_ids else 0
        if batch and (
            len(batch) >= max_claims
            or (chunk_id not in chunk_ids and len(chunk_ids) >= max_chunks)
            or spent + claim_tokens + chunk_tokens > usable
        ):
            yield batch
            batch, chunk_ids, spent = [], set(), est_tokens(system) + 600
            chunk_tokens = est_tokens(chunk_texts[chunk_id])
        batch.append(row)
        chunk_ids.add(chunk_id)
        spent += claim_tokens + chunk_tokens
    if batch:
        yield batch


def _pending(store, project: str) -> list[dict[str, Any]]:
    rows = store.conn.execute(
        "SELECT c.id, c.subject, c.predicate, c.object, c.quote, c.source_chunk,"
        " COALESCE(p.tier, 3) AS tier FROM claims c"
        " LEFT JOIN pages p ON p.id = c.source_page"
        " WHERE c.project = ? AND (c.status IS NULL OR c.status = 'reported')"
        " ORDER BY c.source_chunk, c.id",
        (project,),
    ).fetchall()
    return [dict(r) for r in rows]


def _apply(store, claim_id: int, status: str, reason: str, ts: str,
           confidence: float) -> None:
    store.conn.execute(
        "UPDATE claims SET status = ?, verify_note = ?, verified_at = ?, confidence = ?"
        " WHERE id = ?",
        (status, reason, ts, confidence, claim_id),
    )


def verify_for_project(ctx: Ctx, *, max_claims: int | None = None) -> dict[str, int]:
    """Verify every project claim that still has status 'reported'."""
    store = ctx.store
    project = ctx.cfg.run.project
    rows = _pending(store, project)
    if max_claims:
        rows = rows[:max_claims]

    stats = {"claims": len(rows), "supported": 0, "partial": 0, "unsupported": 0,
             "contradicted": 0, "quote_missing": 0, "no_result": 0, "failed_calls": 0,
             "truncated": 0, "calls": 0}
    if not rows:
        return stats

    loaded = ctx.llm.loaded_context(ctx.cfg.models.verifier)
    window = min(ctx.cfg.models.context_window, loaded or ctx.cfg.models.context_window)
    usable = max(1500, window - RESERVE_TOKENS)
    ctx.log(f"  verifier context {window} tokens -> {usable} usable per batch")

    chunk_texts: dict[int, str] = {}
    valid_rows: list[dict[str, Any]] = []
    for row in rows:
        chunk_id = int(row["source_chunk"] or 0)
        if chunk_id not in chunk_texts:
            chunk = store.chunk(chunk_id)
            if not chunk:
                stats["no_result"] += 1
                continue
            text = chunk["text"]
            text_tokens = est_tokens(text)
            if text_tokens + 800 > usable:
                ctx.log(f"  chunk {chunk_id} needs {text_tokens} tokens; trimming for the verifier")
                text = text[: usable * 4]
            chunk_texts[chunk_id] = text
        valid_rows.append(row)

    verify_cfg = getattr(ctx.cfg, "verify", None)
    max_claims_per_call = int(getattr(verify_cfg, "max_claims_per_call", MAX_CLAIMS_PER_CALL))
    max_chunks_per_call = int(getattr(verify_cfg, "max_chunks_per_call", MAX_CHUNKS_PER_CALL))
    system = resolve_prompt(ctx.cfg, "verifier", "verify", SYSTEM)
    queue = [
        list(batch) for batch in _batches(
            valid_rows, chunk_texts, usable, system,
            max_claims=max_claims_per_call, max_chunks=max_chunks_per_call,
        )
    ]
    while queue:
        batch = queue.pop(0)
        batch_chunk_ids = dict.fromkeys(int(row["source_chunk"] or 0) for row in batch)
        batch_texts = {chunk_id: chunk_texts[chunk_id] for chunk_id in batch_chunk_ids}
        spent_in = (
            est_tokens(system) + 600
            + sum(est_tokens(text) for text in batch_texts.values())
            + sum(est_tokens(_claim_text(claim)) for claim in batch)
        )
        out_budget = max(1600, min(MAX_OUTPUT_TOKENS, window - spent_in))
        try:
            payload, meta = ctx.llm.structured(
                ctx.cfg.models.verifier,
                system,
                _prompt(batch_texts, batch),
                VERIFY_SCHEMA,
                schema_name="verification",
                max_tokens=out_budget,
                phase="p5",
                with_meta=True,
                retry_on_length=False,
                partial_array_key="results",
            )
        except LLMError as exc:
            stats["failed_calls"] += 1
            # A cut-off reply is a budget problem, not a bad claim: halve and retry.
            if len(batch) > 1:
                mid = len(batch) // 2
                queue[:0] = [batch[:mid], batch[mid:]]
                ctx.log(f"  verifier reply unreadable for {len(batch)} claims across "
                        f"{len(batch_texts)} chunks; retrying as {mid}+{len(batch) - mid}")
            else:
                ctx.log(f"  verification failed on chunk {batch[0]['source_chunk']}: "
                        f"{str(exc)[:160]}")
            continue
        stats["calls"] += 1
        truncated = meta.get("finish") == "length"
        if truncated:
            stats["truncated"] += 1
            ctx.log(f"  verifier hit the {out_budget}-token cap; "
                    "keeping valid verdicts and retrying claims without one")

        by_index: dict[int, dict[str, Any]] = {}
        for item in payload.get("results", []):
            try:
                index = int(item.get("claim", -1))
            except (TypeError, ValueError):
                continue
            if 0 <= index < len(batch):
                by_index[index] = item

        missing: list[dict[str, Any]] = []
        for index, claim in enumerate(batch):
            item = by_index.get(index)
            verdict = str((item or {}).get("verdict", "")).strip().lower()
            if not item or verdict not in VERDICTS:
                missing.append(claim)
                continue

            # The quote gate is code-side and uses only this claim's own source chunk.
            claim_chunk = int(claim["source_chunk"] or 0)
            quote_ok = quote_in_chunk(claim["quote"], chunk_texts[claim_chunk])
            if not quote_ok:
                stats["quote_missing"] += 1
                _apply(store, claim["id"], "unsupported",
                       "quote not found in the stored chunk", store.now(),
                       claim_confidence(claim.get("tier"), "unsupported"))
                continue

            reason = _clamp(str(item.get("reason", ""))) or "no reason given"
            _apply(store, claim["id"], STATUS_OF[verdict], reason, store.now(),
                   claim_confidence(claim.get("tier"), verdict))

            stats[verdict] += 1

        if truncated and missing:
            if len(missing) > 1:
                mid = len(missing) // 2
                queue[:0] = [missing[:mid], missing[mid:]]
            elif len(batch) > 1:
                queue.insert(0, missing)
            else:
                stats["no_result"] += len(missing)
        else:
            stats["no_result"] += len(missing)
        store.conn.commit()

    store.conn.commit()
    store.conn.execute(
        "INSERT INTO notes (run_id, ts, kind, body) VALUES (?,?,?,?)",
        (ctx.run_id, store.now(), "verify", json.dumps(stats)),
    )
    store.conn.commit()
    ctx.log(f"  verified: {stats['supported']} supported, {stats['partial']} partial, "
            f"{stats['unsupported']} unsupported, {stats['contradicted']} contradicted, "
            f"{stats['no_result']} without a verdict")
    return stats


def verification_stats(store, project: str) -> dict[str, int]:
    rows = store.conn.execute(
        "SELECT COALESCE(status, 'reported') AS status, COUNT(*) AS n FROM claims"
        " WHERE project = ? GROUP BY COALESCE(status, 'reported')",
        (project,),
    ).fetchall()
    by_status = {row["status"]: int(row["n"]) for row in rows}
    return {
        "verified": by_status.get("verified", 0),
        "partial": by_status.get("partial", 0),
        "unsupported": by_status.get("unsupported", 0),
        "contradicted": by_status.get("contradicted", 0),
        "unverified": by_status.get("reported", 0),
    }
