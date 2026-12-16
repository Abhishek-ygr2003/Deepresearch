# Architecture Plan — Research Quality + Dual-Mode (Local & Enterprise)

The v0.3.0 foundation (`P0–P6` state machine, atomic `BudgetGate`, SQLite ledger, quote gate, separate verifier, code-assembled citations) is strong. To close the gap against ChatGPT/Gemini Deep Research, `open_deep_research`, and `gpt-researcher` **and** support both single-user laptops and multi-user enterprise deployments, the architecture needs three deliberate upgrades:

1. **Iterative Multi-Hop Research Loop** (closes the 0.20 claim recall gap)
2. **Pluggable Retrieval, JS Scraping & Clean Async Services** (closes source misses & speed limits)
3. **Storage, Queue & Auth Protocol Layer** (dual-mode: zero-setup Local vs. Enterprise Cluster)

---

## Part 1 — What Landed in v0.3.0 (Done)

- [x] **Provider Abstraction (`src/dr/providers/`)**: `ChatBackend` protocol, `Capabilities`, `OpenAIBackend`, presets (`openai`, `lmstudio`, `ollama`, `vllm`, `openrouter`), per-role `role_overrides`, error key scrubbing, schema-400 fallback.
- [x] **SQLite Thread Safety (`src/dr/store.py`)**: per-thread `threading.local()` connections, `PRAGMA busy_timeout=5000`, `WAL`, explicit `BEGIN IMMEDIATE` transactions.
- [x] **Atomic Budget Reservations (`src/dr/budget.py`)**: `budget_reservations` table checked atomically before dispatch and released in `finally`.
- [x] **SQLite Caches & Schema Migrations (`src/dr/store.py`)**: `llm_cache` + `embedding_cache` with partial-hit embedding batches; `PRAGMA user_version = 2` + `dr migrate`.

---

## Part 2 — Research Quality Architecture (v0.4)

### 2.1 Iterative Gap-Filling Loop (`P2b` / `P5b`)

**Problem:** Today `pipeline.py` runs `P1 → P2 → P3 → P4 → P5 → P6` exactly once. On the
10-case benchmark, two cases had `0.00` source recall and two had zero verified claims.
These results motivate recovery behavior, but do not by themselves prove that a loop will
fix the misses or that zero-claim cases should be forced to produce claims.

**Target Flow:**

```
P0 Intake ─▶ P1 Plan ─▶ [ Pass Loop: pass_no = 1 .. research.max_passes ]
                              │
                              ▼
                        P2 Find ─▶ P3 Fetch ─▶ P4 Digest ─▶ P5 Verify
                              ▲                                 │
                              └──── Gap Analyzer (only if an actionable gap exists,
                                    pass/page/query limits permit work, and
                                    BudgetGate still permits new breadth) ─────────┘
                              │
                              ▼
                        P6 Synthesize (Reconcile + Cite + Append)
```

**Design rules:**
- `BudgetGate` is authoritative: a follow-up that requires new search is allowed only while
  the gate permits new breadth (`level() == 0` under current semantics); stop when the gate
  advances to a more restrictive level or `pass_no` reaches its configured finite maximum.
  Proposed profile defaults are quick `1`, balanced `2`, deep `3`, subject to validation
  against actual budgets. Add per-pass page, query, and wall-clock limits.
- **Gap Analyzer (`src/dr/phases/p5b_gaps.py`)**: detect gaps deterministically from the
  subquestion status, verified evidence, failed searches/fetches, and required evidence
  types. Only then, when useful and budget permits, ask the planner for a small number of
  targeted query reformulations based on prior results and excluded duplicates.
- **Subquestion → evidence linkage:** `queries.subquestion_id` already exists. Add
  subquestion provenance to claims and ensure evidence/claim coverage can be computed per
  planned subquestion rather than inferred from project-level totals.
- **Pass tracking:** `runs.pass_no` already exists (`store.py:22`). Add pass provenance to
  query/run-page records as needed; `run_events.attributes_json` can carry event metadata.
  Avoid redundant schema fields if the existing event payload is sufficient.
- **Safe no-evidence outcome:** if follow-up research still finds no reliable evidence,
  produce an explicit coverage gap/rejected-claims explanation instead of weakening
  verification thresholds or fabricating a minimum claim count.

**Acceptance:** scripted tests prove unresolved subquestions trigger bounded follow-up,
resolved ones do not, and budget/pass limits stop additional calls. Evaluate against a
corrected evaluator and a held-out reviewed set; target improvement over the 0.20 claim
recall baseline without reducing quote integrity or hiding legitimate zero-evidence cases.

---

### 2.2 Pluggable Search, Anti-SEO Quality & JS-Capable Fetching

**Problem:**
1. `tools/search.py` supports only SearXNG + DuckDuckGo HTML (hardcoding `en` / `us-en`), and DDG rate-limits/returns SEO spam.
2. `clean/canon.py` puts programmatic market-research spam (`precedenceresearch.com`, `persistencemarketresearch.com`, etc.) in `tier = 3`, letting them crowd out primary industry/agency sources (`iea.org`, `irena.org`, `who.int`).
3. `clean/extract.py` fails with `soft-block:http-403` or empty text on JS-rendered SPAs (React/Next/Cloudflare-gated docs).

**Target Protocols (`src/dr/tools/`):**
- **`SearchBackend` protocol**:
  - `searxng` (existing, configurable `language`/`categories`/`time_range`)
  - `ddg` (existing, configurable `region`, backoff on HTTP 202/429)
  - `brave` (`BRAVE_API_KEY`) — high precision, fast, official API
  - `tavily` (`TAVILY_API_KEY`) — AI-tuned snippets + domain filters
  - `exa` (`EXA_API_KEY`) — neural/semantic search for technical papers & reports
  - `composite` — e.g. `searxng` + `brave`, deduplicated via `canonical_url()`
- **Configurable Domain Authority & Content-Farm Suppression (`src/dr/clean/canon.py` + `quality` config)**:
  - Externalize tier lists into packaged defaults (`src/dr/data/domain_tiers.yaml`) overridable in `run.yaml` (`quality.domain_allow`, `quality.domain_deny`, `quality.domain_tiers`, `quality.deprioritize_patterns`).
  - Add a heuristic + curated **SEO/content-farm penalty** (e.g., generic market-research templates, keyword-stuffed titles) so primary/academic/regulatory domains always outrank SEO scrapers at `rank` & extraction selection.
- **Two-Stage `Fetcher` (`src/dr/clean/extract.py` + optional `dr[browser]` extra)**:
  - Stage 1: fast `httpx` + `trafilatura` / `pypdf` with SSRF guard + `per_domain` semaphore + `Retry-After` handling + optional `robots.txt` check.
  - Stage 2 (opt-in `fetch.js_fallback: true` via Playwright/Chromium): triggered **only** when Stage 1 sees `enable javascript to continue` or thin SPA shell (`< 400` chars on valid 200 HTML), still routing through a public-IP DNS/redirect SSRF check (never bypassing CAPTCHAs or paywalls!).

---

### 2.3 Tunable Pipeline Constants & Contradiction-Aware Synthesis

**Eliminate hardcoded constants in `claims.py`, `p4_digest.py`, `verify.py`, `synth.py`:**
- Move `tokens=700`, `overlap=80`, `MAX_CHUNKS_PER_PAGE=8`, `MAX_CLAIMS_PER_CHUNK=5`, `MAX_QUOTE_WORDS=20`, `SEMANTIC_DUP=0.95`, `reasoning_effort` into `Config` (`digest.*`, `verify.*`, `report.*`).
- Compute claim `confidence` from `(source_tier_weight, verbatim_quote_quality, verifier_verdict, cross_source_corroboration)` instead of hardcoded `0.6`.
- Upgrade `synth.py` Summary & Section writer prompts to detect conflicting numeric claims across sources (e.g., `$2.22B` vs `$568.5M`) and explicitly report the range and source attribution instead of presenting both as bare facts.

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
