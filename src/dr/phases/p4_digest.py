"""P4 - digest: chunk, embed, chunk-level semantic dedup, upsert to LanceDB."""

from __future__ import annotations

from collections.abc import Iterator
from typing import TYPE_CHECKING

from ..claims import extract_for_project
from ..clean.chunk import chunk_text, est_tokens, sha_of
from ..llm import LLMError
from ..tools.fetch import read_clean

if TYPE_CHECKING:
    from ..pipeline import Ctx

# Embed requests can carry multiple pieces; batch across pages up to this many tokens.
# (Individual pieces are ~700 tokens, well under the per-input cap of 2048 for nomic/bge.)
EMBED_TOKEN_BUDGET = 6000
SEMANTIC_DUP = 0.95


def _batch_entries(
    entries: list[tuple[int, int, str]], token_budget: int | None = None,
) -> Iterator[list[tuple[int, int, str]]]:
    """Group chunk entries from one or more pages under the embed token budget."""
    budget = EMBED_TOKEN_BUDGET if token_budget is None else int(token_budget)
    batch: list[tuple[int, int, str]] = []
    total = 0
    for entry in entries:
        size = est_tokens(entry[2])
        if batch and total + size > budget:
            yield batch
            batch, total = [], 0
        batch.append(entry)
        total += size
    if batch:
        yield batch


def run(ctx: Ctx) -> None:
    cfg = ctx.cfg
    store = ctx.store
    digest = getattr(cfg, "digest", None)
    chunk_tokens = int(getattr(digest, "chunk_tokens", 700))
    chunk_overlap = int(getattr(digest, "chunk_overlap", 80))
    semantic_dup = float(getattr(digest, "semantic_dup", SEMANTIC_DUP))
    embed_budget = int(getattr(digest, "embed_token_budget", EMBED_TOKEN_BUDGET))
    pages = [p for p in store.run_pages(ctx.run_id).get("fetched", []) if p.get("sha")]

    prepared: list[tuple[dict, list[str]]] = []
    for page in pages:
        if store.chunks_for_page(page["id"]):
            continue
        text = read_clean(page["sha"], ctx.paths)
        if not text:
            ctx.log(f"  no clean text for {page['url']}")
            continue
        pieces = chunk_text(text, tokens=chunk_tokens, overlap=chunk_overlap)
        if pieces:
            prepared.append((page, pieces))

    # Embed chunks across page boundaries so small pages share one request.
    entries: list[tuple[int, int, str]] = []
    for page_index, (_, pieces) in enumerate(prepared):
        for piece_index, piece in enumerate(pieces):
            entries.append((page_index, piece_index, piece))
    vectors: dict[tuple[int, int], list[float]] = {}
    for batch in _batch_entries(entries, embed_budget):
        try:
            batch_vectors = ctx.llm.embed([piece for _, _, piece in batch])
        except LLMError as exc:
            pages_in_batch = sorted({page_index for page_index, _, _ in batch})
            urls = ", ".join(prepared[i][0]["url"][:60] for i in pages_in_batch[:2])
            ctx.log(f"  embed failed for {len(batch)} chunks ({urls}): {exc}")
            batch_vectors = []
        if len(batch_vectors) != len(batch):
            ctx.log(
                f"  embed returned {len(batch_vectors)} vectors for {len(batch)} chunks; "
                "skipping the incomplete batch"
            )
            batch_vectors = []
        for (page_index, piece_index, _), batch_vector in zip(
            batch, batch_vectors, strict=False
        ):
            vectors[(page_index, piece_index)] = batch_vector

    total_chunks = total_dups = 0
    for page_index, (page, pieces) in enumerate(prepared):
        stored = 0
        index = len(store.chunks_for_page(page["id"]))
        rows = []
        for piece_index, piece in enumerate(pieces):
            vector = vectors.get((page_index, piece_index))
            if vector is None:
                continue
            similarity, hit = ctx.vstore.max_similarity(vector, k=3)
            if (hit is not None and similarity >= semantic_dup
                    and int(hit.get("page_id", -1)) != page["id"]):
                total_dups += 1
                ctx.log(f"  semantic dup {similarity:.3f}: {piece[:60]!r}")
                continue
            chunk_id = store.add_chunk(cfg.run.project, page["id"], index, piece,
                                       sha_of(piece), est_tokens(piece))
            index += 1
            if not chunk_id:
                continue
            rows.append({
                "id": chunk_id,
                "page_id": page["id"],
                "project": cfg.run.project,
                "text": piece,
                "vector": vector,
            })
            stored += 1
            total_chunks += 1
        if rows:
            try:
                ctx.vstore.add(rows)
            except Exception as exc:  # vectors index SQLite; they are never the source of truth
                ctx.log(f"  vstore add failed ({exc}); chunks kept in SQLite")

        ctx.log(f"  {stored} chunks <- {page['url'][:80]}")

    ctx.log(f"  {total_chunks} chunks stored, {total_dups} semantic duplicates dropped")

    # M2: claim extraction runs over every project page that has chunks but no claims, so a
    # resumed run backfills an M1 corpus instead of re-fetching it.
    extract_for_project(ctx)
