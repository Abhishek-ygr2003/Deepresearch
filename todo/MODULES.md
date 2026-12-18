# Module Tracker - What to Achieve vs What Is Achieved

Status key: **DONE** = implemented and covered by tests · **PARTIAL** = useful subset shipped,
rest listed · **TODO** = not started.

Last updated: 2026-12-17 (v0.4.0 working-tree sync + dual-mode local/enterprise execution plan).

## At a glance

| # | Module | Status | Achieved | Remaining (next) |
|---|---|---|---|---|
| M1 | Release hygiene & community files | **DONE** | LICENSE (MIT), CONTRIBUTING, SECURITY, CODE_OF_CONDUCT, CHANGELOG, issue/PR templates, `.gitignore` | - |
| M2 | CI, packaging, Docker | **PARTIAL** | CI matrix (Linux 3.11-3.13, Windows 3.12, package build, docs build); full ruff + mypy + 80% coverage gates; CI green through `70120ee` (7/7 jobs); wheel built and installed in a clean venv (web assets + `py.typed` present); release workflow; Dockerfile, `.dockerignore`, compose with SearXNG + `dr`, `run.docker.yaml`; `dr-research==0.3.1` published on PyPI; v0.4.0 committed and tagged locally (2026-12-18) | Docker CLI was not installed locally; live Compose connectivity to a host model endpoint remains untested; optional coverage badge; v0.4.0 not yet pushed/published |
| M3 | Storage & SQLite safety | **DONE** (core) | Per-thread connections, `busy_timeout=5000`, WAL, close-all, `budget_reservations`, `PRAGMA user_version` schema v3 (`v0.4` pass/subquestion provenance), idempotent migrations, `migrate_database`, `dr migrate`, SQLite chat/embedding caches, CLI `Store` closing audit (`v0.3.1`) | Optional stale-reservation sweep on startup |
| M4 | Budget gate | **PARTIAL** | Atomic token reservation before dispatch; reservation released on success/failure; `tokens_reserved` in status/UI snapshot; StubStore fallback | Per-phase caps, `max_cost_usd`, stale-reservation cleanup, budget burn-down UI |
| M5 | Provider / LLM layer | **DONE** (core) | `src/dr/providers/` (`ChatBackend` protocol, `Capabilities`, `OpenAIBackend`, presets openai/lmstudio/ollama/vllm/openrouter, `register_backend`, `resolve_spec`); flat or mapping-shaped role config with per-role `backend`/`base_url`/`api_key_env`/`json_schema` overrides; bearer auth, schema-400 fallback, error scrubbing, LM Studio probe, `/models` discovery owned by backend; LLM facade keeps retries, budget, ledger, truncation/length handling; `dr init` presets incl. ollama defaults + openrouter | Use `models.context_window` in doctor/planner truncation checks; expose reasoning/vision capability flags to phases; per-model endpoint when two roles share one model ID (currently one endpoint per model ID, documented) |
| M6 | Config & customization | **PARTIAL** | Prompts as packaged Markdown files (`src/dr/prompts/<role>/<task>.md`, incl. `planner/gaps.md`); `prompts.dir` overrides; `dr prompts`; prompt hashes; caches/webhooks; strict model config; generated `docs/config.md` + drift test; v0.4 `gap.*`, `fetch.*`, `digest.*`, `verify.*`, `report.*`, `search.language/region/backends`, `quality.domain_*`/`deprioritize_patterns` config sections wired and tested | Preset files; settings editor; prompt diff/version workflow |
| M7 | Search, fetch, ingest | **PARTIAL** | Parallel deterministic search; v0.4 Brave/Tavily/Exa/composite backends, configurable language/region, per-backend rate limit + 429/503 Retry-After; packaged configurable domain tiers/allow/deny/anti-SEO penalty; fetch Retry-After retries, per-domain limiter, optional robots.txt, opt-in Playwright JS fallback under SSRF checks; concurrent fetch + dedup; cross-page embedding batches + partial-hit cache | Local corpus/URL/RSS ingestion and connectors; `dr ask` |
| M8 | Pipeline & report | **PARTIAL** | P0-P6 machine plus v0.4 bounded gap-filling pass loop (`p5b_gaps.py`) with pass/subquestion provenance, resume, dedup, budget/pass/page stops, zero-evidence explanation; contradiction-aware attributed conflict prose; report/coverage/graph/manifest, rejected appendix, exports; untrusted-source prompts; injection and quote/citation checks | Report templates/styles; in-flight cancellation; richer multi-hop claim normalization |
| M9 | CLI & developer UX | **PARTIAL** | `dr init`, `dr doctor` (offline/online/JSON), `dr models`, `dr export`, `dr migrate` (config check + DB upgrade, human/`--json`), `dr prompts`, `dr serve` (`--api-only`, webhooks), `--no-cache` on `dr research`; `dr status` prints cache stats; updated help text | Rich progress + `--json` NDJSON events + `--log-file`; `dr status --watch`; `dr bench`, `dr diff`, `dr clean`, `dr backup`/`restore`; `dr research --preset` + interactive `dr init` wizard |
| M10 | Web UI & service | **PARTIAL** | Loopback FastAPI app with run start/stop/resume/delete, claims, graph, report, exports, events, webhook test, API-only mode | Durable queue/worker recovery; auth/RBAC and tenant isolation; live event stream; run comparison/claim filters; safe remote-binding policy |
| M11 | Tests & quality | **PARTIAL** | 343 tests at 84.98% coverage (v0.4.0) with gap-loop/resume/dedup/budget-stop/zero-evidence, source-quality, search-adapter, fetch-politeness, contradiction, Playwright SSRF route/redirect, mixed transient pass-boundary, and coverage source-selection tests; model server, golden E2E, security tests; Ruff/mypy gates; v0.4 20-case benchmark + 5-case holdout scored on frozen `3ed6cee` | Property tests; multi-tenant negative tests; gap-loop exercise in live runs (not triggered in v0.4 benchmark) |
| M12 | Docs & distribution | **PARTIAL** | README, CHANGELOG, sample run, demo GIF/screenshots, MkDocs site/config reference, published `dr-research==0.3.0` and documented benchmark | Shared-service/enterprise deployment guides; GHCR/CITATION metadata; keep product claims tied to measured quality |
| M13 | Evaluation & benchmark | **PARTIAL** | Deterministic `dr evaluate`; nDCG fixed in v0.3.1; original 10-case reviewed benchmark with published baseline; v0.4 reviewed 20-case `benchmark.jsonl` + disjoint 5-case `holdout.jsonl` scored on frozen `3ed6cee` / `run.bench.yaml` (benchmark mean source recall 0.875, nDCG 0.702, claim recall 0.300, quote integrity 0.950, 32.2 verified/run; holdout 0.500 / 0.449 / 0.100 / 1.000 / 30.8; one wall-clock stop); manifest prompt/cache identity | Add source diversity, contradiction, cost/latency measures; more realistic multi-claim labels and normalized claim matching in v0.5; exercise the gap pass in live runs |
| M14 | Performance & parallelism | **PARTIAL** | Parallel search with deterministic assembly; concurrent fetches; thread-safe store and token reservations; cross-page cached embedding batches | Reproducible phase benchmark; provider-specific rate limits; capability-gated embedding/LLM concurrency; durable multi-run workers |
| M15 | Handoff & tracking | **DONE** | `todo/README.md` plan, this tracker, `todo/HANDOFF.md`, `todo/01..09` detailed plans | Keep statuses updated at each session end |
| M16 | Multi-user queue, auth & RBAC | **TODO** | Target for v0.6: design & API boundaries documented in `02-architecture.md` and `04-ux-and-customization.md` | Durable `jobs` queue + `N` workers (`server.max_concurrent_runs`); `api_key`/`oidc` auth + RBAC; tenant isolation & quotas; safe `0.0.0.0` bind guard; SSE stream & indexed `/api/runs` |
| M17 | Enterprise storage, security & ops | **TODO** | Target for v1.0: protocol boundaries (`StoreProtocol`, `VectorStoreProtocol`, `BlobStoreProtocol`, `QueueProtocol`) defined in `02-architecture.md` | `PostgresStore` + `PgVectorStore`/`Qdrant` + `S3BlobStore` + `Redis`/`SKIP LOCKED`; `dr worker`; unified `services/ssrf.py` egress rules; `audit_log`, `/metrics`, Helm chart |

## Module details

### M1 - Release hygiene — DONE

**Goal:** a stranger may legally use and contribute to the repo.

**Achieved**
- `LICENSE` (MIT, 2026 Abhishek Yadav GR), `pyproject.toml` license/author/classifiers/URLs.
- `CONTRIBUTING.md`, `SECURITY.md` (threat model + hardening), `CODE_OF_CONDUCT.md`.
- `.github/ISSUE_TEMPLATE/{bug,feature,setup}.yml`, `.github/PULL_REQUEST_TEMPLATE.md`.
- `CHANGELOG.md` (Keep a Changelog; Unreleased section covers providers/prompts/cache/
  migrations/serve/docs site/security fixes, 0.2.0 baseline below).
- `.gitignore` expanded (coverage, ruff/mypy caches, docs site, `.env`).

**Verify:** `git ls-files LICENSE SECURITY.md .github` shows the files.

---

### M2 - CI, packaging, Docker — PARTIAL

**Goal:** every change is tested on Linux + Windows, and releases are one tag away.

**Achieved**
- `.github/workflows/ci.yml`: matrix Linux (3.11/3.12/3.13) + Windows (3.12), full
  `ruff check src tests scripts`, `mypy src/dr`, pytest with `--cov-fail-under=80`,
  wheel build + clean-venv `dr --help`, plus a `docs` job running `mkdocs build --strict`.
  The test job installs `.[test,dev,exports]` so export paths are exercised in CI.
- `docker` job: validates `docker compose config`, builds the image, runs `dr --help`
  and `dr init` inside it, boots the container, and probes `/api/health` (this machine
  has no Docker CLI/WSL; adding the job surfaced and fixed a Dockerfile bug where
  `--data-dir` was passed after the subcommand, which argparse rejects).
- `.github/workflows/release.yml`: tag `v*` → build → PyPI trusted publishing → GitHub
  Release with artifacts.
- `Dockerfile` (non-root user, `dr ui` entrypoint), `.dockerignore`,
  `docker-compose.yml` (`dr` + SearXNG + volume + healthcheck), `run.docker.yaml`.
- `[project.optional-dependencies]`: `test`, `dev`, `docs`, `rerank`, `telemetry`,
  `exports`, `all`.
- CI run `49701759548` for `3ff7460` is green (all 6 jobs, including Windows and docs).
  The run for `63041ed` had failed only on Windows because an unanchored `.gitignore`
  `site/` rule had excluded `tests/fixtures/site/`; the rule is now anchored and the
  fixture pages/PDF are committed (`.gitattributes` marks PDFs binary).
- `python -m build` succeeds; wheel `deepresearch-0.3.0-py3-none-any.whl` installs in a
  clean venv, `dr --help` works, and `dr/web/{index.html,app.css,app.js}` are bundled.

**Remaining**
- [ ] `docker compose up --build` on a machine with Docker; verify host model reachability
      from inside the container. No Docker CLI/WSL on this machine, so this is covered by
      the CI `docker` job (compose validation, image build, CLI run, `/api/health` probe);
      a real `compose up` against a host model endpoint is still untested.
- [x] Configure PyPI trusted publishing and push a tag. Done: GitHub `release`
      environment (created via API, no protection rules); distribution renamed to
      `dr-research` (`deepresearch` was taken on PyPI; the CLI stays `dr`); pending
      publisher registered on pypi.org (`Abhishek-ygr2003/Deepresearch`, `release.yml`,
      env `release`); tag `v0.3.0` pushed — `dr-research` 0.3.0 is live on PyPI
      (verified via the JSON API). See `docs/development.md`.
- [ ] Optional coverage badge / Windows 3.11/3.13 jobs.

---

### M3 - Storage & SQLite safety — DONE (core)

**Goal:** concurrent phases cannot corrupt state or hit `database is locked`; schema
changes are versioned and migratable.

**Achieved**
- `Store` opens one SQLite connection **per thread** (`threading.local`), each with
  `busy_timeout=5000`, WAL, `synchronous=NORMAL`, foreign keys.
- `Store.close()` closes every connection opened by any thread; `conn` remains available
  as a property so existing call sites keep working.
- `budget_reservations` table + index.
- `SCHEMA_VERSION = 2` tracked in `PRAGMA user_version`; opening a store applies
  idempotent legacy migrations (columns/indexes/cache tables), records
  `migrations_applied`, and exposes `schema_version`.
- `migrate_database(path)` creates missing DBs, reports `{from, to, changed, migrations,
  created}`; `database_schema_version(path)`; CLI `dr migrate [-c run.yaml] [--json]`
  checks config validity and migrates every project DB (pure JSON output with `--json`).
- SQLite `llm_cache` and `embedding_cache` tables (`cache_stats`, `cache_get_llm`,
  `cache_put_llm`, `cache_get_embeddings`, `cache_put_embeddings`).
- Tests: `test_concurrency.py` (8 threads × 40 writes, thread-local identity,
  `PRAGMA integrity_check`), `test_migrations.py` (new store v2, legacy v0/v1 upgrade,
  idempotent second run, CLI human/JSON/error paths).

**Remaining**
- [x] Audit CLI commands to always close stores (some paths return early). Done in v0.3.1:
  every CLI `Store(...)` is wrapped in `contextlib.closing`.
- [ ] Optional stale-reservation sweep on startup (older than the wall-clock cap).

---

### M4 - Budget gate — PARTIAL

**Goal:** refuse over-cap calls *before* dispatch, even under concurrency.

**Achieved**
- `Store.reserve_tokens()` uses `BEGIN IMMEDIATE` to check `spent + reserved + estimate ≤ cap`
  and insert a reservation atomically.
- `Gate.check_llm()` returns a reservation id; `Gate.release()` drops it.
- `LLM.chat()` releases the reservation in `finally`, including on HTTP errors; after
  `record_llm()` the reservation is released so only the real ledger row remains.
- `Gate.ratio()`/`snapshot()` include reserved tokens; `dr status` prints reserved count.
- Fallback path for stores without reservation support keeps old unit tests working.
- Tests: 20 concurrent callers with a cap fitting 10 → exactly 10 granted; failed LLM call
  leaves zero reservations; refusal leaves zero reservations.

**Remaining**
- [ ] Per-phase caps (`budget.phases.*`), `max_cost_usd`, optional stale-reservation TTL.
- [ ] Surface reservations in the web budget panel.
- [ ] Consider reserving the `retry_on_length` retry up front (currently reserved per attempt).

---

### M5 - Provider / LLM layer — DONE (core)

**Goal:** any OpenAI-compatible stack works without code changes, including mixed
per-role endpoints.

**Achieved**
- `src/dr/providers/`:
  - `types.py`: `Capabilities` (`json_schema`, `reasoning`, `vision`, `max_context`),
    `BackendSpec`, `LLMError`.
  - `base.py`: `ChatBackend` protocol.
  - `openai.py`: `OpenAIBackend` owns the httpx client, bearer header from `api_key_env`,
    schema-400 fallback (retry once without `response_format`, schema moved into a system
    instruction), error scrubbing with role keys, LM Studio loaded-context probe, `/models`
    discovery, embeddings.
  - `registry.py`: presets (`openai`, `lmstudio`, `ollama`, `vllm`, `openrouter`),
    `register_backend`, `create_backend`, `resolve_spec`, `available_backends`.
- `LLM` remains the facade in `src/dr/llm.py`: retry policy (`TRANSIENT_DELAYS_S`,
  5xx/429 backoff), `retry_on_length`, structured JSON parsing + truncated-array salvage,
  budget reservation/release, ledgering, telemetry.
- Config: flat role strings stay canonical; role mappings `{model, backend, base_url,
  api_key_env, json_schema}` validate into flat fields + `role_overrides`; unknown options
  and embedded URL credentials are rejected; top-level `models.json_schema` toggle.
- Per-role resolution is by model ID. If two roles share one model ID, one endpoint applies
  to both; use distinct IDs for distinct endpoints (documented in `docs/backends.md`).
- `dr init --backend {lmstudio,ollama,vllm,openai,openrouter}` with Ollama defaults
  (`qwen3:14b`, `nomic-embed-text`).
- Tests: `test_providers.py` (flat/mapping equivalence, validation, registry, two fake
  servers per-role routing + auth header isolation, schema fallback on override server,
  `json_schema=false`, key scrubbing, init presets).

**Remaining**
- [ ] Use `models.context_window` in `dr doctor` / planner truncation checks.
- [ ] Consume `Capabilities.reasoning` / `.vision` in phases (currently informational).
- [ ] Optional per-role endpoint when two roles intentionally share a model ID.

---

### M6 - Config & customization — PARTIAL

**Goal:** behaviour is configurable without editing code, and old configs keep working.

**Achieved**
- `PromptsCfg` (`dir`) + `CacheCfg` (`enabled`) + `WebhooksCfg` (`urls`, validated absolute
  HTTP(S) without credentials) + `ModelsCfg` additions (`role_overrides`, `json_schema`,
  mapping-shaped roles) with bounds and descriptions.
- Prompts as packaged Markdown files under `src/dr/prompts/<role>/<task>.md`; loader
  `src/dr/prompting.py` (`load_prompt`, `resolve_prompt`, `list_prompts`, `export_prompts`,
  `prompt_info`); module-level `SYSTEM`/`CONTINUE` constants load files; `prompts.dir`
  overrides fall back per-file to packaged defaults.
- `dr prompts` lists (table or `--json`), shows (`--show ROLE [--task TASK]`), or exports
  (`--export DIR`, never overwriting existing files). `dr prompt`? Use `dr prompts`.
- Manifest (`run_manifest.json`) records `prompts` (source `package`/`override`, short
  SHA-256, chars) and `cache` counters plus existing model config/budget/counts.
- `scripts/gen_config_docs.py` renders `docs/config.md`; `tests/test_config_docs.py` fails
  on drift.
- `dr migrate -c run.yaml` validates config; `migrate_persisted_config` upgrades old saved
  run configs on resume/status.

**Remaining** (see `04-ux-and-customization.md` for the full surface)
- [ ] Preset files (`presets/*.yaml`) usable from `dr research --preset`.
- [ ] Fetch/search/report/cache-TTL/plugin/UI config sections beyond those already wired.
- [ ] Settings editor in the web UI; `dr prompts diff`.
- [ ] `dr init` interactive wizard (currently flags/optional prompt).

---

### M7 - Search, fetch, ingest — PARTIAL

**Goal:** broad, polite, fast source acquisition and reusable local evidence.

**Achieved**
- `p2_find.py` runs all sub-question queries through a `ThreadPoolExecutor` sized by
  `concurrency.searches` (default 4), while logging, candidate-cap accounting, reranking,
  and page creation remain serial in original query order → deterministic `run_pages`,
  `queries`, and page IDs.
- `quality.domain_deny` skips domains and subdomains before page creation.
- P4 embeddings are batched across page boundaries (`EMBED_TOKEN_BUDGET = 6000`,
  `_batch_entries`), vectors gathered then stored per page in one `vstore.add(rows)` call;
  failed batches are logged and skipped.
- Embedding/chat caches reduce repeat calls (partial embedding cache sends only missing
  texts).
- Tests: `test_find_parallel.py` (concurrency, order determinism, serial mode, deny filter),
  `test_p4_digest.py` (batch budget splitting, single embed request across small pages,
  embed failure handling).

**Remaining**
- [x] Research loop that creates targeted follow-up queries only for unresolved subquestions (`p5b_gaps.py`, `v0.4.0`).
- [x] Configurable source authority, content-farm penalty, language/region, and search adapters (`domain_tiers.yaml`, Brave/Tavily/Exa/`composite`, `v0.4.0`).
- [x] Fetch politeness/retries and optional JS rendering, all under the same SSRF policy (`FetchCfg`, Playwright fallback, `v0.4.0`).
- [ ] Bounded 1-hop primary-source link traversal (`P3b`) and HTTP `ETag`/`Last-Modified` fetch cache (`v0.5`).
- [ ] Local corpus and URL ingestion (`dr ingest`), RSS/academic connectors, and corpus-grounded `dr ask` (`v0.5`).
- [ ] Parallel embedding requests only when backend capability and measured benefit justify it (`v0.5`).

---

### M8 - Pipeline & report — PARTIAL

**Achieved (from earlier work):** phase machine with resume/backfill and always-on
report emission; planner/extractor/writer/verifier roles; quote checks; coverage report;
claim graph; `report/` synthesis; exports module; telemetry; reranker; web UI.
**New additions:** prompts loaded from files and explicitly mark source chunks/claims as
untrusted data ("ignore any" instructions); prompt-injection fixture test confirms
citations cannot be forged; manifest includes prompt hashes + cache counters; manifest
`write_outputs` records `prompts` and `cache`; export CLI works for `md` without extras;
PDF/DOCX/PPTX raise a clean install hint when the optional extra is missing; `--no-cache`
flag on `dr research`; pipeline passes the project `Store` into `LLM` for caching; CI
installs `[exports]` and exercises PDF/DOCX/PPTX export paths.

**Remaining**
- [x] Bounded iterative gap-filling with pass/subquestion provenance and budget-aware stop (`p5b_gaps.py`, `v0.4.0`).
- [x] Claim normalization and evidence-diversity-aware contradiction handling (`v0.3.1` + `v0.4.0`).
- [ ] Report templates/citation styles, `dr resume --from pN`, and in-flight HTTP cancellation propagation (`v0.5`).

---

### M9 - CLI & developer UX — PARTIAL

**Achieved**
- `dr init` (flags: `-o/--output`, `--backend`, `--base-url`, `--model`, `--embedder`,
  `--question`, `--preset`, `--api-key-env`, `--force`).
- `dr doctor` (checks Python, data dir writable, endpoint + role models, SearXNG/DDG,
  lancedb/exports/rerank/api-key env, project DB integrity; `--offline`, `--json`).
- `dr models` (role table + available IDs; `--json`; clean error with fix hint).
- `dr export <run_id> --format pdf|docx|pptx|md [-o PATH]`.
- `dr research ... --no-cache`; `dr status` shows cache entry counts when present.
- `dr prompts [--json] [--show ROLE] [--task TASK] [--export DIR] [--dir DIR]`
  (JSON modes print only JSON; errors exit 2).
- `dr migrate [-c CONFIG] [--json]` (validates config, upgrades project DBs; pure JSON
  with `--json`).
- `dr serve [-c CONFIG] [--host] [--port] [--api-only]` (FastAPI/uvicorn; API-only mode
  serves JSON root and skips `/assets`; webhooks test endpoint).
- Help text and `--data-dir` handling updated; fixed stale "install the 'ui' extra" error.

**Remaining**
- [ ] Rich progress bar + `--json` NDJSON events + `--log-file`; `dr status --watch`.
- [ ] `dr bench`, `dr diff`, `dr clean`, `dr backup`/`dr restore`.
- [ ] `dr research --preset` + interactive `dr init` wizard.

---

### M10 - Web UI — PARTIAL

**Achieved (pre-existing + additions):** loopback FastAPI dashboard with run
start/stop/resume/delete, claims, graph, report, exports, events timeline; `create_app(...,
api_only=False)` lets `dr serve --api-only` reuse the same app; `notify_webhooks` posts
best-effort `run.finished` JSON to configured URLs for API/UI-started runs, records
`webhook_delivered`/`webhook_failed` events, and `POST /api/webhooks/test` sends a
`webhook.test` payload. The health chip and inference card now name the configured
backend (`ollama`, `lmstudio`, `vllm`, `openai`, `openrouter`) from `/api/health`
instead of hard-coding LM Studio, and the shell revalidates (`Cache-Control: no-cache`,
versioned asset URLs) so UI edits are not hidden by stale browser caches.

**Remaining:** settings editor writing validated YAML; run comparison; live event stream;
claim filters; queue/worker recovery; authenticated non-loopback deployment with
tenant-scoped authorization. Keep loopback-only/no-auth as the local default.

---

### M11 - Tests & quality — PARTIAL

**Achieved**
- **306 passed** (~29s) at ~84% line+branch coverage (v0.3.1; was 294/~83% at v0.3.0);
  CI installs the export extras so
  PDF/DOCX/PPTX paths are exercised (they skip only in a minimal local venv).
- Fake in-process model server (`tests/fixtures/model_server.py`): scripted replies per
  model, routes, requests capture, deterministic embeddings, fault injection;
  `model_server` fixture in `conftest.py`. Golden fixture pages/PDF are committed under
  `tests/fixtures/site/` (ignore rules anchored) so CI sees them.
- Golden end-to-end run (`test_e2e.py`) over local fixture site, including manifest
  prompt hash and cache assertions, resume no-op, injection and secret non-leakage.
- Security suite (`test_security.py`): SSRF/IPv6/metadata/redirect, path traversal, SQL
  injection as data, sanitiser/export validation, config credential rejection, budget
  reservation release.
- New suites: `test_providers.py`, `test_prompts.py`, `test_cache.py`,
  `test_migrations.py`, `test_serve.py`, `test_p4_digest.py`, `test_model_server.py`,
  `test_recall.py` (RRF fusion), `test_search.py` (DDG/SearXNG parsing), `test_fetch_tool.py`
  (content-addressed persistence), `test_vstore.py` (real LanceDB + FTS), plus expanded
  `test_rerank.py` and `test_doctor.py`.
- Full `ruff check src tests scripts` → all checks passed; `mypy src/dr` → no issues.
- `bandit -r src` → no findings; `pip-audit` → no known vulnerabilities (project itself
  not on PyPI yet).
- `mkdocs build --strict` passes; `docs` extra added to pyproject.

**Remaining**
- [ ] Loop, pass-limit, budget-stop, resume, and deterministic replay tests.
- [ ] Property tests for URL normalization, chunks, budgets, config, and quote matching.
- [ ] Fix evaluator metric bounds and add source-quality, contradiction, holdout, and
      tenant-isolation regressions. Coverage is a floor, not the quality objective.

---

### M12 - Docs & distribution — PARTIAL

**Achieved**
- README updated: positioning, badges, pipeline, quickstarts (LM Studio, Ollama,
  OpenRouter, Docker), commands, config highlights (models mappings, prompts, cache,
  webhooks), API-only serve, tests (306 passed, ~84% coverage), layout, docs build
  instructions, limitations, license.
- `docs/config.md` generated; CHANGELOG, CONTRIBUTING, SECURITY, CODE_OF_CONDUCT.
- MkDocs Material site: `mkdocs.yml` (Material theme, nav, admonitions/tables/highlighting)
  and pages `docs/index.md`, `getting-started.md`, `backends.md`, `prompts.md`,
  `architecture.md`, `api.md`, `security.md`, `evaluation.md`, `troubleshooting.md`,
  `development.md`, generated `config.md`. `mkdocs build --strict` passes; CI docs job
  added.
- Dashboard media in `docs/media/` (workspace, report, evidence, timeline, graph
  screenshots + `demo.gif`) referenced from the README hero, docs home, and
  getting-started; `docs/benchmarks.md` documents the benchmark dataset, hardware,
  reproduction command, and published metrics (see M13).

**Remaining**
- [x] `examples/sample-run/` from a real run + GIF + screenshots. Done with
      `run.sample.yaml` on Ollama (`qwen3:8b`, DuckDuckGo): unedited report, coverage,
      claim graph, and manifest plus a reproduction README; the five dashboard
      screenshots and the GIF come from that run's UI.
- [x] Publish to PyPI as `dr-research`. Name check via the PyPI JSON API:
      `deepresearch` is taken (0.0.1, another author) and `dr` is taken; `dr-research`
      is the distribution name in `pyproject.toml` and 0.3.0 was published via trusted
      publishing on 2026-12-16 (tag `v0.3.0`; verified live on the JSON API).
- [ ] Publish the GHCR container image (not started).
- [x] Curated `evals/benchmark.jsonl` (10 maintainer-reviewed cases) and published
      `docs/benchmarks.md`. Real runs on Ollama/Qwen3-8B (commit `a551970`, 2026-12-16):
      source recall 0.80, P@5 0.20, MRR 0.72, nDCG 0.72 (recalculated in v0.3.1 after the
      evaluator fix; originally published 0.81 with two impossible rows > 1.0), claim
      recall 0.20, quote integrity 0.80, 10.4 verified claims/run. Two cases verified
      zero claims (quote integrity 0.00 by definition — those runs had no quotes to check).
- [ ] Launch posts (Show HN, r/LocalLLaMA, LinkedIn) and README badges. LinkedIn post
  published 2026-12-16 with the v0.3.1 release (five `docs/media/` screenshots,
  verified live on the profile activity feed); Show HN / r/LocalLLaMA still open.
- [x] Portfolio site copy updated in the `portfolio` project (commit `fae0c3b`): the dr
  card reads "294 automated tests · ~83% coverage · budget-gated runs · SQLite
  ledger" with a portability highlight; pushed to `main`, Vercel-deployed, and verified
  live on abhishekyadav.app. Note: v0.3.1 raised the suite to 306 tests / ~84% — refresh
  the portfolio card copy to match (separate project).

---

### M13 - Evaluation — PARTIAL (pre-existing)

**Achieved:** `dr evaluate`, deterministic retrieval/claim/citation metrics, and a published
10-case human-reviewed benchmark from Ollama/Qwen3-8B. Baseline: source recall 0.80, claim
recall 0.20, quote integrity 0.80. `scripts/run_benchmark.py` and
`scripts/summarize_benchmark.py` reproduce the model-backed run. nDCG normalization fixed
in v0.3.1 (each expected domain counted once, capped at 1.0) and the published table
recalculated on the stored artifacts: mean nDCG 0.81 → 0.72, all other metrics unchanged.

**v0.4.0 measured:** 20-case reviewed benchmark + 5-case holdout on frozen `3ed6cee` /
`run.bench.yaml` (LM Studio/Groot 125K, DDG, isolated): benchmark source recall 0.875,
nDCG 0.702, claim recall 0.300, quote integrity 0.950, 32.2 verified/run; holdout 0.500,
0.449, 0.100, 1.000, 30.8. One benchmark case (`unep-plastic-waste`) hit the 15-minute
cap and is honestly recorded `budget_stopped`; the gap follow-up pass was not triggered
because every completed case met pass-1 coverage. These are small diagnostics, not a
like-for-like improvement claim over v0.3.0.

**Remaining:** expand labels to 30+ multi-claim cases with a held-out set; normalized
claim matching; publish source quality, claim precision/coverage and contradiction
measures; avoid requiring live APIs in pull-request CI.

---

### M14 - Parallelism — PARTIAL

| Stage | Status |
|---|---|
| P2 search | ✔ parallel via `concurrency.searches`, deterministic assembly |
| P3 fetch | ✔ bounded concurrent fetches; per-domain politeness/retry tuning remains |
| P4 embed | ✔ cross-page batches (6,000-token budget) + cache; concurrent requests remain optional |
| P4 claims | Serial; concurrency requires capability gating and deterministic IDs |
| P5 verify | Serial; concurrency requires reservations, deterministic persistence, and tests |
| P6 synth | Serial; independent sections may fan out only after stable claim selection |
| Perf baseline | No dedicated phase-latency baseline yet; research-quality benchmark is published |

---

### M15 - Handoff & tracking — DONE

- `todo/README.md` - master plan and definition of done, snapshot refreshed.
- `todo/MODULES.md` - this file (achieved vs remaining per module).
- `todo/HANDOFF.md` - exact resume point, commands, commit list, next steps, session log.
- `todo/01..09-*.md` - detailed work items with acceptance criteria.

**Rule for the next session:** update the status column here and append a dated entry to
`HANDOFF.md` before stopping.

---

### M16 - Multi-user queue, auth & RBAC — TODO (v0.6)

- Replace `ThreadPoolExecutor(max_workers=1)` / HTTP 409 lock in `src/dr/web.py` with a
  persistent `jobs` table, bounded worker pool (`server.max_concurrent_runs`), and
  heartbeat crash recovery.
- Add `auth.mode` (`none` loopback-only | `api_key` | `oidc`), `admin`/`researcher`/`viewer`
  RBAC, `tenant_id` scoping on every table/endpoint, per-tenant daily quotas in `BudgetGate`,
  and fail-closed non-loopback binding.
- Upgrade dashboard/API with `/api/runs/{id}/stream` (SSE), paginated claim filters,
  settings editor, run diff, and `O(1)` indexed run lookup.

---

### M17 - Enterprise storage, security & ops — TODO (v1.0)

- Extract `StoreProtocol`, `VectorStoreProtocol`, `BlobStoreProtocol`, `QueueProtocol` while
  keeping `SqliteStore + LanceVStore + LocalBlobStore` as the zero-setup `mode: local` default.
- Implement `PostgresStore`, `PgVectorStore` (or Qdrant), `S3BlobStore`, and `Redis` /
  Postgres `SKIP LOCKED` queue with `dr worker` horizontal workers.
- Unify `src/dr/services/ssrf.py` egress rules across fetch/browser/webhooks; add immutable
  `audit_log`, `/metrics` Prometheus endpoint, OTel spans, and Helm/Kubernetes manifests.
