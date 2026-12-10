"""P4 — digest: chunk, embed, chunk-level semantic dedup, upsert to LanceDB."""

from __future__ import annotations

from typing import TYPE_CHECKING, Iterator

from ..claims import extract_for_project
from ..clean.chunk import chunk_text, est_tokens, sha_of
from ..llm import LLMError
from ..tools.fetch import read_clean

if TYPE_CHECKING:
    from ..pipeline import Ctx

# nomic-embed-text and bge-m3 both cap around 2048 tokens; stay under it per request
EMBED_TOKEN_BUDGET = 1500
SEMANTIC_DUP = 0.95


def _batches(pieces: list[str]) -> Iterator[list[str]]:
    batch: list[str] = []
    total = 0
    for piece in pieces:
        size = est_tokens(piece)
        if batch and total + size > EMBED_TOKEN_BUDGET:
            yield batch
            batch, total = [], 0
        batch.append(piece)
        total += size
    if batch:
        yield batch


def run(ctx: "Ctx") -> None:
    cfg = ctx.cfg
    store = ctx.store
    pages = [p for p in store.run_pages(ctx.run_id).get("fetched", []) if p.get("sha")]

    total_chunks = total_dups = 0
    for page in pages:
        if store.chunks_for_page(page["id"]):
            continue
        text = read_clean(page["sha"], ctx.paths)
        if not text:
            ctx.log(f"  no clean text for {page['url']}")
            continue
        pieces = chunk_text(text, tokens=700, overlap=80)
        if not pieces:
            continue

        stored = 0
        index = len(store.chunks_for_page(page["id"]))
        for batch in _batches(pieces):
            try:
                vectors = ctx.llm.embed(batch)
            except LLMError as exc:
                ctx.log(f"  embed failed on {page['url']}: {exc}")
                break
            rows = []
            for piece, vector in zip(batch, vectors):
                similarity, hit = ctx.vstore.max_similarity(vector, k=3)
                if (hit is not None and similarity >= SEMANTIC_DUP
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
