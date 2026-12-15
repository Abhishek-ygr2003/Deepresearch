# P1 — Performance and Parallelism

**Rule:** parallelize I/O, not inference you can't actually run concurrently. LM Studio
serializes requests; threads around it add latency, not throughput. Measure before/after.

---

## Current state

| Stage | File | Concurrency today |
|---|---|---|
| P2 find | `phases/p2_find.py` | serial over subquestions → queries |
| P3 fetch | `phases/p3_fetch.py` | `ThreadPoolExecutor(max_workers=concurrency.fetches)` (default 3) |
| P4 embed | `phases/p4_digest.py` | serial per page, batches of 1,500 tokens |
| P4 claims | `claims.py` | serial per page/chunk batch |
| P5 verify | `verify.py` | serial batches (≤16 claims / 4 chunks) |
| P6 synth | `report/synth.py` | serial sections |
| Rerank | `rerank.py` | one `predict()` per query, CPU |

---

## 1. Parallel search (do first — safe and effective)

- [ ] Fan out queries with 4–8 workers (async) or a pool.
- [ ] Cap per backend: SearXNG 8, DuckDuckGo 3 (rate limits).
- [ ] Make candidate-cap accounting atomic (currently order-dependent, `p2_find.py:24`).
- [ ] Add per-domain result limits and a global dedupe pass after collection.
- [ ] Log per-query latency and failures; retry once on timeout.

**Expected:** 2–4× on the find stage. **Acceptance:** same candidate set as serial for a
fixed query list (order-insensitive comparison).

---

## 2. Fetch tuning

- [ ] Raise default `concurrency.fetches` to 6; document the polite ceiling.
- [ ] Add `fetch.per_domain` (default 2) and a small delay between same-domain requests.
- [ ] Separate connect/read timeouts; stream with a byte cap (already present — expose it).
- [ ] Retry 429/503 with jitter; respect `Retry-After`.
- [ ] Optional `fetch.robots: true` to honor robots.txt for public deployments.

**Expected:** 1.5–2× on P3. **Acceptance:** no increase in 403/429 rate on a 50-page run.

---

## 3. Embeddings: fewer, bigger calls

**Problem:** `EMBED_TOKEN_BUDGET = 1500` (`p4_digest.py:19`) is far below nomic/bge limits,
and batching is per page.

- [ ] Raise to ~6,000 tokens (config `concurrency.embed_tokens`), verify against your model.
- [ ] Batch across pages: collect chunks from N pages, then embed.
- [ ] Add `concurrency.embeds` (default 1 for LM Studio, 4 for vLLM).
- [ ] Cache embeddings by text hash.

**Expected:** 2–3× fewer requests. **Acceptance:** identical vectors (±1e-6) for the same
text; 30% fewer calls on a fixed corpus.

---

## 4. Parallel LLM stages (only with a concurrent backend)

Gate behind a capability check: `backend.capabilities().concurrent`.

- [ ] P4 claims: parallel over pages, 2–4 workers.
- [ ] P5 verify: parallel over batches, 2–4 workers.
- [ ] P6 synth: parallel over sections, 2–3 workers (each section only sees its claims).
- [ ] Add `concurrency.llm` and `concurrency.per_role` config.
- [ ] Enforce ordering only where required: claim IDs, evidence numbering, and report
  section order must stay deterministic — allocate IDs before fan-out, not during.
- [ ] Budget reservations must land before this (see `02-architecture.md` §3).

**Expected:** 2–4× on P4/P5/P6 with vLLM/TGI or multiple model instances. **Acceptance:**
byte-identical report for a fixed seed and a serial run.

---

## 5. Reranker

- [ ] Batch all candidates per query (already one call — keep it).
- [ ] Add `models.reranker_device` (`cpu|cuda|mps`) and `reranker_batch`.
- [ ] Lazy-load once per process (already), and free it when disabled.
- [ ] Skip reranking when results < 3 (already).

**Acceptance:** no model reload between queries; 2× faster on GPU.

---

## 6. PDF and HTML extraction

- [ ] PDF parsing is CPU/GIL-bound; use a `ProcessPoolExecutor` for > 10 PDFs.
- [ ] Cap pages parsed (`fetch.pdf_max_pages`) and expose it.
- [ ] Skip extraction for content types you don't handle, before download.

**Expected:** 1.5× on PDF-heavy runs.

---

## 7. Measurement harness

- [ ] `scripts/bench.py`: fixed 10-page corpus served from `localhost`, fake model with
  fixed latency, report per-phase p50/p95 and tokens.
- [ ] `dr bench --profile quick|full` prints a table and writes JSON.
- [ ] Track in CI on `main` (non-blocking) and publish in the README.
- [ ] Record baseline numbers now, before any change.

**Acceptance:** every performance PR includes before/after numbers from the same machine.

---

## Priority order

1. SQLite safety + budget reservations (correctness prerequisites)
2. Parallel search
3. Bigger/cross-page embedding batches
4. Prompt + embedding + fetch caches
5. Fetch tuning
6. Parallel LLM stages (only after a concurrent backend is available)
7. Reranker/PDF tuning
