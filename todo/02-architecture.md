# Architecture Plan — Research Quality + Dual-Mode (Local & Enterprise)

The v0.3.0 foundation (`P0–P6` state machine, atomic `BudgetGate`, SQLite ledger, quote gate, separate verifier, code-assembled citations) is strong. To close the gap against ChatGPT/Gemini Deep Research, `open_deep_research`, and `gpt-researcher` **and** support both single-user laptops and multi-user enterprise deployments, the architecture needs three deliberate upgrades:

1. **Iterative Multi-Hop Research Loop** (closes the 0.20 claim recall gap)
2. **Pluggable Retrieval, JS Scraping & Clean Async Services** (closes source misses & speed limits)
3. **Storage, Queue & Auth Protocol Layer** (dual-mode: zero-setup Local vs. Enterprise Cluster)

---

## Part 1 — What Landed in v0.3.x & v0.4.0

- [x] **Provider Abstraction (`src/dr/providers/`)**: `ChatBackend` protocol, `Capabilities`, `OpenAIBackend`, presets (`openai`, `lmstudio`, `ollama`, `vllm`, `openrouter`), per-role `role_overrides`, error key scrubbing, schema-400 fallback.
- [x] **SQLite Thread Safety (`src/dr/store.py`)**: per-thread `threading.local()` connections, `PRAGMA busy_timeout=5000`, `WAL`, explicit `BEGIN IMMEDIATE` transactions.
- [x] **Atomic Budget Reservations (`src/dr/budget.py`)**: `budget_reservations` table checked atomically before dispatch and released in `finally`.
- [x] **SQLite Caches & Schema Migrations (`src/dr/store.py`)**: `llm_cache` + `embedding_cache` with partial-hit embedding batches; `PRAGMA user_version = 3` (`v0.4` pass/subquestion provenance) + `dr migrate`.
- [x] **v0.3.1 Hardening**: neutral `_area_queries`, `Store.close()` across CLI, `nDCG ≤ 1.0`, dynamic tier/verdict claim confidence, normalized `mark_contested`, webhook SSRF validator (`webhooks.allow_private: false`).
- [x] **v0.4.0 Research-Quality Architecture (measured on frozen `3ed6cee`)**: `src/dr/phases/p5b_gaps.py` bounded gap loop + `planner/gaps.md`; Brave/Tavily/Exa/`composite` search adapters; `src/dr/data/domain_tiers.yaml` + anti-SEO scoring; `FetchCfg` politeness/retries + opt-in Playwright JS fallback (`dr-research[browser]`); `digest.*`/`verify.*`/`report.*` config sections; contradiction-aware synthesis.

---

## Part 2 — Research Quality Refinements (v0.4 Measured + v0.5 Follow-ups)

### 2.1 Iterative Gap-Filling Loop (`P5b` — Implemented, Measured with Zero Triggers)

**What is built (`src/dr/phases/p5b_gaps.py`, `src/dr/pipeline.py`):**
`pipeline.py` now runs bounded passes (`gap.max_passes`, `gap.max_pages_per_pass`, `gap.max_queries_per_subquestion`) gated by `BudgetGate.level() == 0`. `p5b_gaps.py` computes per-subquestion verified-claim coverage using `claims.subquestion_id` and `run_page_subquestions`, invokes `planner/gaps.md` (with heuristic fallback), deduplicates prior queries, and stops cleanly with explicit coverage-gap reporting when evidence is absent.

**Remaining in v0.5 to close the remaining gap vs. frontier Deep Research:**
- [ ] **Bounded 1-hop primary-source link traversal (`P3b`):** when a high-tier summary/news article cites an authoritative PDF or report URL (e.g., `.gov`, `.edu`, `iea.org`, `irena.org`), allow bounded same-run follow-up ingestion within `budget.max_pages`.
- [x] **v0.4 benchmark & holdout scoring:** scored on frozen `3ed6cee` / `run.bench.yaml` on 2026-12-18; results in `docs/benchmarks.md`. Caveat: every completed case met its single-subquestion coverage threshold on pass 1, so the gap loop did not execute in these runs; it remains unit/integration-tested (`tests/test_gap_loop.py`).

### 2.2 Shared SSRF Helper & Retrieval Polish

- [ ] **Extract `src/dr/services/ssrf.py`:** unify the public-IP/DNS/redirect validation currently shared from `clean/extract.py` (used by both `extract.py` and `web.py:notify_webhooks`) into a standalone security module with configurable enterprise CIDR/domain egress rules (`network.egress_deny_cidrs`, `network.allow_domains`).
- [ ] **Local Corpus & Connectors (`v0.5`):** add `SourceConnector` protocol (`dr ingest ./dir`, `--urls`, RSS/Atom, arXiv/PubMed) and `dr ask <run>` hybrid-RAG query mode over stored claims/chunks.

---

## Part 3 — Async Execution & Clean Service Composition (v0.5)

**Problem:** `pipeline.py` imports `VStore`, `Search`, `LLM`, `CrossEncoderReranker` directly, mixes construction with orchestration, and runs P4/P5/P6 serially.

**Target:**
```
src/dr/
  services/
    context.py     RunContext (config, store, vstore, blobs, llm, search, fetcher, gate, emit)
    factory.py     build_context() from mode: local | enterprise
    ssrf.py        Shared SSRF validator (used by fetchers AND webhooks AND browser hook)
```
- Migrate `OpenAIBackend` and `Fetcher` to `httpx.AsyncClient` so `CLI` (`asyncio.run()`) and `FastAPI` share non-blocking I/O.
- Gate concurrent P4/P5/P6 fan-out behind `backend.capabilities().concurrent` + `asyncio.Semaphore(cfg.concurrency.llm)` + pre-allocated deterministic `EV-` IDs so local serialized servers (LM Studio / Ollama 1-slot) don't thrash while vLLM / OpenAI / OpenRouter scale 2–4× faster.
- Support cooperative cancellation via `asyncio.Task` / `httpx` request cancellation when `stop_requested` triggers.

---

## Part 4 — Dual-Mode Architecture: Single-User Local + Multi-User / Enterprise (v0.6 → v1.0)

**Core Principle:** Never force a solo developer on a laptop to install Postgres, Redis, or Kubernetes—and never force a team/enterprise to share one unauthenticated single-threaded SQLite process. Both modes must execute the **exact same `pipeline.py`** through abstract storage/queue/auth protocols.

```
                     ┌───────────────────────────────────────────┐
                     │          FastAPI API / CLI (`dr`)         │
                     │  Auth Middleware (None | API Key | OIDC)  │
                     │  RBAC (tenant_id, project ACL, quotas)    │
                     └─────────────────────┬─────────────────────┘
                                           │ submit / status / stream
                                           ▼
                     ┌───────────────────────────────────────────┐
                     │       QueueProtocol (Run Job Queue)       │
                     ├─────────────────────┬─────────────────────┤
                     │ Local Mode:         │ Enterprise Mode:    │
                     │ SQLite jobs table + │ Postgres SKIP LOCKED│
                     │ N worker threads    │ or Redis + dr worker│
                     └─────────────────────┬─────────────────────┘
                                           │ executes RunContext
                                           ▼
        ┌─────────────────────────────────────────────────────────────────────┐
        │                  Core Pipeline (`p0`..`p6` + Gap Loop)              │
        └───┬──────────────────────────┬───────────────────────────┬──────────┘
            │                          │                           │
            ▼                          ▼                           ▼
   ┌─────────────────┐       ┌───────────────────┐       ┌───────────────────┐
   │  StoreProtocol  │       │VectorStoreProtocol│       │ BlobStoreProtocol │
   ├─────────────────┤       ├───────────────────┤       ├───────────────────┤
   │ Local: Sqlite   │       │ Local: LanceDB    │       │ Local: Filesystem │
   │ Ent:   Postgres │       │ Ent:   pgvector / │       │ Ent:   S3 / MinIO │
   │        (RLS/FK) │       │        Qdrant     │       │                   │
   └─────────────────┘       └───────────────────┘       └───────────────────┘
```

### 4.1 Multi-User Queue & Worker Isolation (`v0.6`)
- Replace `ThreadPoolExecutor(max_workers=1)` and `if active: raise 409` in `src/dr/web.py` with a persistent `jobs` table (`job_id, run_id, tenant_id, user_id, status, worker_id, heartbeat_at, attempts, max_attempts, queued_at`).
- Support `server.max_concurrent_runs` (default `1` on laptop presets, `4–16` on server/enterprise).
- **Worker crash recovery:** On startup or heartbeat timeout (`> 60s`), mark orphaned `running` jobs as `interrupted`/`queued` so `dr resume` / worker restarts pick them up cleanly.
- **Fast `/api/runs` lookup:** Replace `list_projects(root)` sequential directory scan (`_find_run` in `web.py:37`) with a global run index (or unified multi-project/tenant DB schema) so API responses stay `O(1)` at 10,000+ runs.

### 4.2 Authentication, Tenancy & Quotas (`v0.6`)
- **`auth.mode`:**
  - `none` (default **only** when bound to `127.0.0.1` / `::1`)
  - `api_key` (hashed bearer tokens with `tenant_id`, `role`, `scopes`, expiration)
  - `oidc` (JWT verification against enterprise IdP JWKS endpoint — Auth0, Okta, Keycloak, Azure AD)
- **Safety guard:** `dr serve --host 0.0.0.0` **refuses to start** if `auth.mode == "none"` unless `--allow-insecure-bind` is explicitly supplied.
- **Data Scoping & RBAC:**
  - Every table (`runs`, `projects`, `pages`, `chunks`, `claims`, `budget_ledger`, `audit_log`) gains `tenant_id` and `created_by`.
  - Roles: `viewer` (read reports/claims), `researcher` (start/stop runs, export, promote within tenant), `admin` (manage keys, tenant quotas, config, delete workspaces).
- **Tenant Quotas:** `BudgetGate` enforces **both** per-run caps (`max_tokens`, `max_pages`) and per-tenant rolling caps (`daily_tokens`, `max_concurrent_runs`).

### 4.3 Enterprise Storage, Security & Observability (`v1.0`)
- **`StoreProtocol` (`src/dr/storage/`)**: keep `SqliteStore` for `local` profile; add `PostgresStore` (asyncpg / psycopg3 + Alembic migrations) using identical repository methods and strict `tenant_id` scoping.
- **`VectorStoreProtocol`**: keep `LanceVStore` for `local`; add `PgVectorStore` (using the same Postgres cluster) or `QdrantVStore`.
- **`BlobStoreProtocol`**: keep `LocalBlobStore` (`raw/`, `clean/`, `out/`) for `local`; add `S3BlobStore` (S3 / MinIO / GCS) with tenant-prefixed keys and presigned export downloads.
- **Unified SSRF Egress Policy (`src/dr/services/ssrf.py`)**: share one IPv4/IPv6 + DNS-rebinding-safe egress validator across `extract.py`, Playwright browser hooks, and `notify_webhooks()`, with configurable `network.egress_deny_cidrs` / `network.allow_domains` for corporate firewalls.
- **Compliance & Telemetry**:
  - Append-only `audit_log` recording `(ts, tenant_id, user_id, action, resource_id, config_hash, ip)`.
  - `/metrics` Prometheus endpoint (active jobs, queue depth, phase latency histograms, token burn rate, cache hit ratio, 403/429 scrape error rates) + OpenTelemetry context propagation across API → Queue → Worker → LLM.
