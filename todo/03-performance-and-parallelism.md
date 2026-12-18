# P1/P2 — Performance, Throughput, and Scale

This plan improves latency without trading away deterministic evidence, budget limits, or
polite fetching. The current benchmark is a research-quality benchmark, not a performance
baseline; do not claim a speedup until runs are measured on the same machine and config.
See `02-architecture.md` for service boundaries and `08-roadmap.md` for release sequence.

## Current state

| Stage | Current implementation | Remaining |
|---|---|---|
| P2 search | Queries run concurrently (`concurrency.searches`); v0.4.0 adds Brave/Tavily/Exa/`composite`, configurable language/region, per-backend interval limit, and 429/503 `Retry-After` retries with deterministic query-order assembly. | Measure phase latency (`dr bench`) and tune per-backend ceilings under load. |
| P3 fetch | Concurrent fetches (`concurrency.fetches`) with SSRF checks; v0.4.0 adds `fetch.per_domain`, `min_interval_s`, `Retry-After` retries, optional `robots.txt`, and opt-in Playwright JS fallback (`dr-research[browser]`). | Fetch HTTP cache (`ETag`/`Last-Modified`/TTL) and dedicated browser concurrency cap. |
| P4 embeddings | Cross-page batching uses `digest.embed_token_budget` (default 6,000 tokens); embedding cache supports partial hits. | Concurrent embedding requests only for backends that declare support. |
| P4 claims / P5 verify / P6 synth | Serial today; chunk/claim/verify limits are now configurable (`digest.*`, `verify.*`, `report.*`); calls go through `LLM.chat()` and atomic budget reservations. | Capability-gated concurrency with deterministic IDs and result ordering. |
| Web runs | `dr serve` currently allows one active run (`max_workers=1`). | Persistent queue and bounded workers (`server.max_concurrent_runs`); see v0.6 architecture work. |

## 1. Establish a reproducible performance baseline (M)

- [ ] Add a local benchmark harness for a fixed fixture corpus and scripted model endpoint.
- [ ] Report per-phase wall time (p50/p95 where repeated), request counts, tokens, cache
  hits, and peak concurrent fetch/model requests as JSON plus a readable table.
- [ ] Keep latency results separate from `docs/benchmarks.md`, which evaluates retrieval,
  claims, and citations.
- [ ] Record hardware, Python version, config, model/backend, cache state, and commit with
  every published result.

**Acceptance:** repeated runs with the same fixture/config produce the same evidence and
report; performance changes include before/after results from the same environment.

## 2. Search and fetch throughput without nondeterminism (M — Core in v0.4.0)

- [x] Preserve parallel search and ordered result assembly; v0.4.0 adds per-backend rate
  limiting (`search.min_interval_s`) and bounded 429/503 retries (`Retry-After`).
- [x] Add per-domain fetch limits (`fetch.per_domain`, `fetch.min_interval_s`) and honor
  `Retry-After`; keep total pages, bytes, and wall time bounded by config.
- [x] Make search/fetch failures visible in the coverage report and run events (`coverage.md`).
- [x] Keep JS/browser fetching optional (`fetch.js_fallback`, `dr-research[browser]`), isolated,
  and behind the same SSRF/redirect policy as ordinary fetches (no CAPTCHA/paywall bypass).
- [ ] Add fetch HTTP response cache (`ETag`/`Last-Modified`/TTL) so iterative follow-up
  passes and restarts avoid re-downloading unchanged pages.

**Acceptance:** fixed candidate input yields deterministic page/rank order; fixture tests
prove rate limits and retry bounds; SSRF tests cover redirects and browser requests.

## 3. Embedding batching and concurrency (S)

- [x] Batch embeddings across pages and reuse cached vectors.
- [ ] Add `concurrency.embeds` only after capability discovery and backend-specific limits
  are reliable; default to serial for local single-slot inference servers.
- [ ] Preserve text-to-vector association when batches complete out of order.

**Acceptance:** same input yields identical stored vectors and chunk associations; fake
backend tests prove the configured concurrency ceiling and partial-cache behavior.

## 4. Capability-gated LLM parallelism (L)

- [ ] Add per-role semaphores for claim extraction, verification, and independent report
  sections; default to one request for local/unknown backends.
- [ ] Keep every call on `LLM.chat()` so token reservation, ledgering, retries, and error
  scrubbing remain centralized.
- [ ] Allocate stable claim/evidence identifiers before fan-out and persist results in a
  stable order, independent of completion order.
- [ ] Propagate stop requests and deadlines to in-flight HTTP calls; do not start work when
  the remaining budget cannot safely cover it.

**Acceptance:** scripted concurrent and serial runs produce the same ordered evidence,
citations, and report; concurrent budget tests never exceed configured caps.

## 5. Multi-run service throughput (L)

- [ ] Replace the in-memory single-worker executor with the durable job queue described in
  `02-architecture.md`; add bounded worker count, heartbeats, cancellation, and recovery.
- [ ] Isolate per-run resources and ensure one worker cannot observe another tenant's
  configuration, pages, claims, or artifacts.
- [ ] Expose queue depth, active workers, phase duration, and failure counts without
  recording prompts, secrets, or source text as metrics labels.

**Acceptance:** integration tests submit concurrent jobs, restart workers mid-run, and prove
no duplicate execution, budget overspend, or cross-tenant access.

## Priority

1. Establish an apples-to-apples performance baseline.
2. Improve source acquisition reliability and report failures clearly.
3. Keep local-model inference serial by default; add bounded concurrency only when measured.
4. Build queue/worker scale after tenant isolation and authorization requirements are clear.
