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

## v0.3.1 — "Zero Rough Edges & Hardcoded Cleanup" (3–4 days)

**Theme:** Fix every concrete bug, stale string, connection leak, and hardcoded assumption found in code audit before adding new complexity.

- [ ] Fix `src/dr/phases/p1_plan.py:49`: remove hardcoded `["India", "official", "data"]` in `_area_queries()`; derive neutral query terms from the brief/question. (S)
- [ ] Fix `src/dr/doctor.py` (`120,127,134`) and `src/dr/cli.py` (`443,331,546`): replace `"deepresearch"` with `"dr-research"` and remove misleading `"install uvicorn"` hint. (S)
- [ ] Fix `src/dr/cli.py`: wrap all `Store(...)` instances in `try/finally: store.close()`; honor `--to` in `cmd_promote`; resolve `paths.data_dir` from `run.yaml` consistently. (S)
- [ ] Fix `src/dr/web.py`: use `__version__` instead of `"0.3.0"`; rename `/api/health` `"lm_studio"` field to `"endpoint"` (keep alias for backward compat); add SSRF guard to `notify_webhooks()`. (S)
- [ ] Fix `src/dr/evaluate.py:108-126`: cap `nDCG` ≤ 1.0 (deduplicate domain hits or compute ideal DCG over matching hits). (S)
- [ ] Fix `src/dr/claims.py` + `src/dr/clean/triples.py`: stop assigning constant `0.6` confidence (compute score from source tier + quote match + verifier verdict); strip articles on `object` in `mark_contested` and skip same-domain near-identical paraphrases. (M)
- [ ] Externalize `ModelsCfg` defaults (remove developer-specific `groot-19b` / `swift-1.5` defaults or make `dr init` / clear error prompt on unconfigured models). (S)

**Exit:** no confirmed CLI connection leaks; evaluator metrics stay in `[0, 1]`; regressions cover query fallback, confidence/contested normalization, webhooks, and defaults; all relevant CI checks pass. Do not use a raw test-count increase as an exit criterion.

---

## v0.4 — "Competitive Research Quality" (2 weeks)

**Theme:** Close the biggest gap vs. ChatGPT/Gemini/Perplexity and `open_deep_research`: turn `dr` from a 1-pass scraper into an **iterative, multi-hop research engine** with clean sources.

- [ ] **Iterative Gap-Filling Loop (`P2b`/`P5b`)** — After P4/P5, compute per-subquestion coverage (verified claims count + relevance). For any subquestion below threshold (and within budget), planner generates targeted follow-up queries (`pass_no = 2..max_passes`) and runs incremental find→fetch→digest→verify. (L)
- [ ] **Pluggable Search Backends** — `SearchBackend` protocol in `src/dr/tools/search.py`: add Brave Search API, Tavily, and Exa alongside SearXNG & DDG; remove hardcoded `"en"`/`"us-en"` (drive from `search.language`/`region`); per-backend rate-limiting & 429 retry. (M)
- [ ] **Configurable Domain Authority & Anti-SEO Scoring** — Move `_PRIMARY`/`_REPUTABLE`/`_UGC` out of `clean/canon.py` into data/config (`quality.domain_tiers`, `quality.domain_allow`); penalize or down-rank known SEO content farms (e.g., programmatic market-research spam) unless explicitly allowed. (M)
- [ ] **Resilient Fetch + Optional JS Fallback** — Respect `Retry-After`, add `fetch.per_domain` rate limiter, optional `fetch.robots`, and optional `dr[browser]` Playwright fallback when `soft-block:http-403` or `"enable javascript"` is detected. (L)
- [ ] **Expose Tunable Extraction/Chunking/Synthesis Knobs** — Move `700/80` chunk size, `MAX_CHUNKS_PER_PAGE`, `SEMANTIC_DUP`, `MAX_CLAIMS_PER_CHUNK`, `reasoning_effort` out of module constants into `Config`. (M)
- [ ] **Contradiction-Aware Synthesis** — Update writer prompts & `p6_synth.py` so conflicting verified numbers across distinct domains are explicitly compared/attributed in prose instead of juxtaposed blindly. (M)

**Exit:** corrected metrics are reproducible against the v0.3.0 baseline; the 10-case diagnostic set shows improvement without quote-integrity regression, and an independently reviewed holdout shows no material regression. A zero-verified-claim result is acceptable when the evidence is genuinely insufficient; the report must explain the gap rather than manufacture claims. Treat **0.50 claim recall** as a stretch target on the diagnostic set, not a guarantee or general quality claim.

---

## v0.5 — "Fast, Inspectable, Extensible Corpus" (2 weeks)

**Theme:** Throughput on concurrent backends, rich report formats, and local corpus workflows.

- [ ] **Async Service Layer & Concurrent LLM Stages** — `httpx.AsyncClient` in `OpenAIBackend`; `RunContext` + `services/` builder; parallel P4 extraction, P5 verification, and P6 synthesis gated behind `Capabilities.concurrent` + per-role semaphores + pre-allocated deterministic `EV-` IDs. (L)
- [ ] **Parallel Embedding Requests** — Fan out `EMBED_TOKEN_BUDGET` batches concurrently when backend supports concurrency. (S)
- [ ] **Local Corpus & Connectors** — `dr ingest ./dir` / `--urls`, RSS/Atom feeds, arXiv/PubMed connectors, and `dr ask <run_id> "..."` (grounded QA over stored claims/chunks without new web fetch). (L)
- [ ] **Report Templates & Citation Styles** — `report.template` (`technical`, `executive`, `due_diligence`, `lit_review`) and `report.citation_style` (`numeric`, `author_year`, `footnote`). (M)
- [ ] **UX & Observability** — Rich live terminal progress, `--json` NDJSON event stream, `dr bench`, `dr diff`, `dr clean`, `dr backup/restore`, `dr resume --from pN`, and cancel mid-HTTP-request propagation. (L)

**Exit:** measured phase-level baseline exists; concurrent endpoints show a repeatable speedup over serial execution with identical evidence/citation invariants; `dr ingest` + `dr ask` work offline. Report results and hardware rather than assuming a universal 2–3× gain.

---

## v0.6 — "Multi-User Queue, Auth & Dashboard Upgrade" (2–3 weeks)

**Theme:** Remove the single-worker/no-auth ceiling in `dr serve`/`dr ui` so teams can deploy `dr` on a shared box safely.

- [ ] **Multi-Run Job Queue & Worker Pool** — Replace `ThreadPoolExecutor(max_workers=1)` and HTTP 409 lock in `web.py` with a persistent `jobs` table + configurable worker pool (`server.max_concurrent_runs`) + cancellation/heartbeat recovery for crashed workers. (L)
- [ ] **Authentication & RBAC** — Optional auth modes (`none` for loopback-only local default; `api_key` or `oidc`/JWT for non-loopback). Roles: `admin`, `researcher`, `viewer`. Workspace/project ACLs (`owner_id`, `tenant_id`, `visibility`). Refuses `0.0.0.0` binding unless auth is configured or `--allow-insecure-bind` is explicitly passed. (L)
- [ ] **Per-Tenant / Per-User Quotas & Rate Limits** — Daily/monthly token & run caps per tenant/API key enforced in `BudgetGate`; per-IP/key rate limiting on `/api/runs`. (M)
- [ ] **Dashboard & API Upgrades** — Live SSE log stream (`/api/runs/{id}/stream`), paginated/filtered claim explorer, settings editor (validates YAML), run comparison (`diff`), interactive graph exploration, and `/api/runs` indexed lookup (eliminate O(projects) SQLite directory scan on every request). (L)

**Exit:** concurrent jobs are bounded and recoverable; authorization tests reject unauthorized requests and demonstrate cross-tenant isolation; document the tested deployment capacity instead of claiming a fixed user count before load testing.

---

## v1.0 — "Enterprise-Ready & Dual-Mode Storage" (3 weeks)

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
2. **Research quality before service scale (`v0.4` → `v0.6`)** — Improve evidence acquisition and gap recovery before increasing concurrent workload.
3. **Isolation before enterprise storage (`v0.6` → `v1.0`)** — Define tenant boundaries and protocol contracts before adding database/blob/queue implementations; keep local mode zero-daemon.

---

## Directional Quality Targets

These are goals, not promised results. The v0.3.0 labels cover only one or two claims per
case, and nDCG currently has a normalization defect; repair the evaluator and establish a
reviewed holdout before using any target as a release gate. Never suppress a legitimate
zero-evidence outcome to satisfy a metric.

| Metric | v0.3.0 (Actual) | v0.4 (Diagnostic-set goal) | v0.6 (Service) | v1.0 (Reviewed-set goal) |
|---|---|---|---|---|
| Source Recall | 0.80 | Improve without reducing quality | Preserve | ≥ 0.90 target |
| **Claim Recall** | **0.20** | **≥ 0.50 stretch target** | Preserve | **≥ 0.65 stretch target** (30+ reviewed cases + holdout) |
| Quote Integrity | 0.80 (zero-claim cases score 0 by definition) | No regression | No regression | ≥ 0.95 target on applicable claims |
| Concurrent Web Runs | 1 (HTTP 409 lock) | 1 | N workers (local queue) | Horizontal `dr worker` pool |
| Auth & Multi-Tenancy | None (loopback) | None (loopback) | API key / OIDC + RBAC | Tenant quotas + Audit log |
| Storage Backends | SQLite + LanceDB + FS | SQLite + LanceDB + FS | SQLite/LanceDB + Job table | Local OR Postgres + pgvector + S3 |
