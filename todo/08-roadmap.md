# Roadmap — v0.3.0 (Shipped) → v1.0 (Local + Enterprise)

Sizes: S ≤ 0.5 day, M ≤ 2 days, L ≤ 1 week. Each milestone ends with a tag, a changelog
entry, benchmark numbers from `evals/benchmark.jsonl`, and passing CI.

---

## v0.3.0 — "Safe to publish" (SHIPPED 2026-12-16)

**Status:** Complete & published to PyPI (`dr-research==0.3.0`, commit `2805289`).

- [x] Full tree committed, MIT LICENSE, SECURITY, CONTRIBUTING, CODE_OF_CONDUCT, templates
- [x] CI matrix (Linux/Windows, Py 3.11–3.13, ruff, mypy, 80% coverage, package, docs, docker)
- [x] Provider abstraction (`src/dr/providers/`), prompt files (`src/dr/prompts/`), SQLite caches, schema v2 (`dr migrate`)
- [x] `dr init`, `dr doctor`, `dr models`, `dr export`, `dr prompts`, `dr serve --api-only` + webhooks
- [x] Thread-local SQLite + WAL + atomic `BudgetGate` reservations + parallel search
- [x] `examples/sample-run/`, `docs/media/demo.gif`, MkDocs site, 10-case `docs/benchmarks.md`

---

## v0.3.1 — "Zero Rough Edges & Hardcoded Cleanup" (SHIPPED 2026-12-16)

**Status:** Complete & published to PyPI (`dr-research==0.3.1`, commit `97afa88`).

- [x] Fix `src/dr/phases/p1_plan.py`: neutral `_area_queries()` without hardcoded `"India"`.
- [x] Fix `src/dr/doctor.py` and `src/dr/cli.py`: replace `"deepresearch"` with `"dr-research"` and clean missing-model hints.
- [x] Fix `src/dr/cli.py`: close every `Store(...)` via `contextlib.closing`, honor `--to` in `cmd_promote`, fall back to `paths.data_dir` from `run.yaml`.
- [x] Fix `src/dr/web.py`: use `__version__`, add `endpoint` health key (with `lm_studio` alias), reuse fetch SSRF guard in `notify_webhooks()` (`webhooks.allow_private: false`).
- [x] Fix `src/dr/evaluate.py`: bound `nDCG ≤ 1.0`; recalculated stored baseline (`0.81 → 0.72` mean nDCG).
- [x] Fix `src/dr/claims.py` + `src/dr/clean/triples.py`: tier- and verifier-derived confidence; normalized `mark_contested()` ignoring article/same-page duplicates.
- [x] Replace developer-specific model defaults in `src/dr/config.py` with neutral `local-model` placeholders + preflight checks.

**Exit:** Shipped (`306 passed`, ~84.3% coverage, CI 7/7 jobs green, PyPI `0.3.1` verified).

---

## v0.4 — "Competitive Research Quality" (RELEASED 2026-12-18; tag `v0.4.0` pushed and published)

**Theme:** Close the biggest gap vs. ChatGPT/Gemini/Perplexity and `open_deep_research`: turn `dr` from a 1-pass scraper into an **iterative, multi-hop research engine** with clean sources.

- [x] **Iterative Gap-Filling Loop (`P2b`/`P5b`)** — `p5b_gaps.py` computes per-subquestion verified coverage; unresolved subquestions get targeted planner follow-up queries (`planner/gaps.md`) with heuristic fallback and bounded incremental find→fetch→digest→verify passes. Persists `pass_no`/subquestion provenance, deduplicates prior queries, stops on `gap.max_passes`/page/query/budget-gate limits, resumes safely, and reports zero-evidence gaps without manufacturing claims. (Tests: `test_gap_loop.py`.) (L)
- [x] **Pluggable Search Backends** — Brave, Tavily, and Exa adapters alongside SearXNG and DDG in `src/dr/tools/search.py`; `search.backend: composite` merges/deduplicates by canonical URL; `search.language`/`region` replace hardcoded values; per-backend interval limiter and 429/503 `Retry-After` retry. (M)
- [x] **Configurable Domain Authority & Anti-SEO Scoring** — Tier lists moved to packaged `src/dr/data/domain_tiers.yaml`; overrides via `quality.domain_tiers`, `quality.domain_allow`, `quality.deprioritize_patterns`; default SEO/content-farm patterns get tier 4 unless allowed. (M)
- [x] **Resilient Fetch + Optional JS Fallback** — Transient retries with `Retry-After`, per-domain concurrency/interval limiter, optional `fetch.robots`, and opt-in `dr-research[browser]` Playwright fallback for soft-blocked or JS-required pages under the same SSRF checks (no CAPTCHA/paywall bypass). (L)
- [x] **Expose Tunable Extraction/Chunking/Synthesis Knobs** — Chunk size/overlap, semantic-dedup threshold, embed batch budget, extraction batch/chunk/claim/quote limits, verifier batch limits, and `report.reasoning_effort` moved into `digest.*`, `verify.*`, `report.*` config sections. (M)
- [x] **Contradiction-Aware Synthesis** — Writer prompt requires explicit comparison/attribution of conflicting values; code adds attributed, cited conflict prose for verified disagreements across distinct domains and reports coverage gaps. (M)
- [x] **Benchmark Review, Live Scoring & Release** — All 15 new labels in `evals/benchmark.jsonl` (20 cases) + `evals/holdout.jsonl` (5 cases) were maintainer-reviewed, scored on frozen commit `3ed6cee` / `run.bench.yaml` (LM Studio/Groot 125K, DuckDuckGo, isolated projects) on 2026-12-18, published in `docs/benchmarks.md`, committed with results, and tagged `v0.4.0`. (S/M)

**Exit:** measured on one frozen commit/config and published in `docs/benchmarks.md`: 20-case benchmark mean source recall 0.875, nDCG 0.702, claim recall 0.300, quote integrity 0.950 (one `budget_stopped` case with zero verified claims; all 19 completed runs scored 1.00), 32.2 verified claims/run; 5-case holdout mean source recall 0.500, nDCG 0.449, claim recall 0.100, quote integrity 1.000, 30.8 verified claims/run. The gap follow-up pass did not execute because every completed case met its single-subquestion coverage threshold on pass 1. The different model/config/label set makes this a new diagnostic baseline, not a like-for-like improvement claim over v0.3.0. Claim recall **0.50** remains a v0.4-stretch/v0.5 normalization target, not a guarantee. A zero-verified-claim result is acceptable when evidence is genuinely insufficient; the report explains the gap rather than manufacturing claims.

---

## Next focus — validate and distribute v0.4 before building bigger (2026-12-18)

**Theme:** get real evidence and real users instead of adding more surface area.

- [x] Push `main` and tag `v0.4.0`; Release workflow succeeded and published PyPI `dr-research==0.4.0` and GitHub release `v0.4.0` (verified); CI runs on `main`.
- [ ] Share the release with 5–10 users and collect failing research questions, reports, and setup issues.
- [ ] Build a harder multi-hop evaluation set where pass 1 genuinely misses evidence; confirm the bounded gap pass executes live and measure whether final reports improve.
- [ ] Review reports manually on a small realistic set; add a second model and search backend to check robustness, without tuning on the holdout.
- [ ] Fix the measured failures first: expected-domain retrieval misses (`semi-billings-2024`, `unep-plastic-waste`, `ipcc.ch`, `fao.org`), claim extraction/matching (version any matcher change and use realistic multi-claim labels), and the wall-clock checkpoint/overshoot behavior.
- [ ] Keep process light: maintain one short backlog + handoff note; treat older plans as reference.

**Exit:** release is public, real user feedback exists, at least one live run exercises the gap path, and the next changes target documented failures rather than planned features.

---

## v0.5 — "Validated Research Quality" (NEXT; reduced scope)

**Theme:** make the evidence chain reliably better for real questions, then add local workflow features only where users want them.

- [ ] **Evaluation realism & claim matching** — multi-force labels per case, a bounded manual report-quality check, and versioned normalized claim matching evaluated against realistic labels. (M)
- [ ] **Retrieval and extraction fixes** — improve query planning/ranking and primary-source coverage; fix the failure modes shown by the new eval before adding adapters. (M)
- [ ] **Bounded primary-source link traversal (`P3b`)** — follow authoritative links cited by fetched pages within page/SSRF budgets. (M)
- [ ] **Local corpus & grounded `dr ask`** — ingest local PDFs/Markdown/HTML and answer over stored evidence without new web fetches. (L)
- [ ] **UX polish with evidence** — report templates/citation styles, structured progress (`--json` NDJSON), and `dr bench`; add async/concurrency only with a measured speedup. (L)

**Exit:** the harder eval actually exercises follow-up passes and shows measured improvement on realistic questions; local `ingest`/`ask` work offline; any concurrency change demonstrates a repeatable speedup with identical evidence/citation invariants.

---

## v0.6 — "Multi-User Queue, Auth & Dashboard Upgrade" (PARKED until user demand)

**Theme:** Remove the single-worker/no-auth ceiling in `dr serve`/`dr ui` so teams can deploy `dr` on a shared box safely.

- [ ] **Multi-Run Job Queue & Worker Pool** — Replace `ThreadPoolExecutor(max_workers=1)` and HTTP 409 lock in `web.py` with a persistent `jobs` table + configurable worker pool (`server.max_concurrent_runs`) + cancellation/heartbeat recovery for crashed workers. (L)
- [ ] **Authentication & RBAC** — Optional auth modes (`none` for loopback-only local default; `api_key` or `oidc`/JWT for non-loopback). Roles: `admin`, `researcher`, `viewer`. Workspace/project ACLs (`owner_id`, `tenant_id`, `visibility`). Refuses `0.0.0.0` binding unless auth is configured or `--allow-insecure-bind` is explicitly passed. (L)
- [ ] **Per-Tenant / Per-User Quotas & Rate Limits** — Daily/monthly token & run caps per tenant/API key enforced in `BudgetGate`; per-IP/key rate limiting on `/api/runs`. (M)
- [ ] **Dashboard & API Upgrades** — Live SSE log stream (`/api/runs/{id}/stream`), paginated/filtered claim explorer, settings editor (validates YAML), run comparison (`diff`), interactive graph exploration, and `/api/runs` indexed lookup (eliminate O(projects) SQLite directory scan on every request). (L)

**Exit:** concurrent jobs are bounded and recoverable; authorization tests reject unauthorized requests and demonstrate cross-tenant isolation; document the tested deployment capacity instead of claiming a fixed user count before load testing.

---

## v1.0 — "Enterprise-Ready & Dual-Mode Storage" (PARKED until user demand; 3 weeks)

**Theme:** One codebase that runs seamlessly on a laptop (SQLite + LanceDB) OR in an enterprise cluster (Postgres + pgvector + S3 + Redis).

- [ ] **Storage Abstraction (`StoreProtocol`, `VectorStoreProtocol`, `BlobStoreProtocol`, `QueueProtocol`)** — Extract SQLite queries behind repository interfaces; keep `SqliteStore + LanceVStore + LocalBlobStore` as the zero-setup default profile. (L)
- [ ] **Enterprise Storage Backends** — `PostgresStore` (with Alembic/SQL migrations and row-level/tenant scoping), `PgVectorStore` (or Qdrant), `S3BlobStore` for `raw/`/`clean/`/`out/`, and `RedisQueue` (or Postgres `SKIP LOCKED`) for horizontally scaled workers (`dr worker`). (L)
- [ ] **Enterprise Security & Compliance** — Immutable `audit_log` (who ran what, with which prompts/models/sources), outbound SSRF egress proxy allow/deny lists for web fetch + webhooks, PII/secret redaction pipeline, and SBOM/container signing. (M)
- [ ] **Deployment & HA Packaging** — Production `Dockerfile` (API + worker roles), Helm chart / Kubernetes manifests, Prometheus `/metrics` + OpenTelemetry traces across API → queue → worker → LLM calls. (M)
- [ ] **Benchmark & Quality Gate** — Expand `evals/benchmark.jsonl` to **30–50 multi-hop cases**; test suite ≥ 85% coverage + Hypothesis property tests + multi-tenant isolation tests; publish `v1.0.0` with semver guarantee. (M)

**Exit:** the same pipeline behavior is exercised on local and enterprise storage/queue profiles; migrations, backup/restore, security boundaries, and operations are documented and tested. Research targets (including **≥ 0.65 claim recall** and **≥ 0.95 quote integrity**) are evaluated on a corrected, reviewed benchmark plus holdout; they are goals, not substitutes for valid evidence or deployment tests.

---

## Sequencing Logic

1. **Correctness and metric validity before feature expansion (`v0.3.1` → `v0.4`)** — Fix confirmed evaluation and claim-quality defects before tuning against the benchmark.
2. **Research quality before service scale (`v0.4` → `v0.5`)** — Improve evidence acquisition and gap recovery before increasing concurrent workload, and validate with real users before committing to enterprise service scope.
3. **Isolation before enterprise storage (`v0.6` → `v1.0`, parked)** — Define tenant boundaries and protocol contracts only when user demand justifies enterprise deployment; keep local mode zero-daemon.

---

## Directional Quality Targets

These are goals, not promised results. The v0.3.0 labels cover only one or two claims per
case, and nDCG currently has a normalization defect; repair the evaluator and establish a
reviewed holdout before using any target as a release gate. Never suppress a legitimate
zero-evidence outcome to satisfy a metric.

| Metric | v0.3.0 / v0.3.1 (Actual, 10 cases) | v0.4 (Actual, 20 cases; 5-case holdout) | v0.6 (Service) | v1.0 (Reviewed-set goal) |
|---|---|---|---|---|
| Source Recall | 0.80 | 0.875 (holdout 0.500) | Preserve | ≥ 0.90 target |
| **Claim Recall** | **0.20** | **0.300 (holdout 0.100)** | Preserve | **≥ 0.65 stretch target** (30+ reviewed cases + holdout) |
| Quote Integrity | 0.80 (zero-claim cases score 0 by definition) | 0.950 (19/19 with verified claims at 1.00; holdout 1.000) | No regression | ≥ 0.95 target on applicable claims |
| Concurrent Web Runs | 1 (HTTP 409 lock) | 1 | N workers (local queue) | Horizontal `dr worker` pool |
| Auth & Multi-Tenancy | None (loopback) | None (loopback) | API key / OIDC + RBAC | Tenant quotas + Audit log |
| Storage Backends | SQLite + LanceDB + FS | SQLite + LanceDB + FS | SQLite/LanceDB + Job table | Local OR Postgres + pgvector + S3 |
