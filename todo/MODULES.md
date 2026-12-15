# Module Tracker — What to Achieve vs What Is Achieved

Status key: **DONE** = implemented and covered by tests · **PARTIAL** = useful subset shipped,
rest listed · **TODO** = not started.

Last updated: 2026-12-15 (after commits `c0bc52c` and `e18db11`).

## At a glance

| # | Module | Status | Achieved | Remaining (next) |
|---|---|---|---|---|
| M1 | Release hygiene & community files | **DONE** | LICENSE (MIT), CONTRIBUTING, SECURITY, CODE_OF_CONDUCT, CHANGELOG, issue/PR templates, `.gitignore` | — |
| M2 | CI, packaging, Docker | **PARTIAL** | CI matrix config; **CI green on GitHub for `6b25f4f`** (Linux 3.11–3.13, Windows 3.12, package build); wheel built and installed in a clean venv (web assets present); release workflow, Dockerfile, `.dockerignore`, compose with SearXNG + `dr`, `run.docker.yaml`, pyproject metadata/extras/URLs | Docker CLI was not installed on this machine, so `docker compose up` is untested; configure PyPI trusted publisher; add `py.typed` + coverage badge |
| M3 | Storage & SQLite safety | **DONE** (core) | Per-thread connections, `busy_timeout=5000`, WAL, close-all, `budget_reservations` table, stress test | `schema_version` + migrations; `dr migrate`; close Store on every CLI path |
| M4 | Budget gate | **PARTIAL** | Atomic token reservation before dispatch; reservation released on success/failure; `tokens_reserved` in status/UI snapshot; StubStore fallback | Per-phase caps, `max_cost_usd`, stale-reservation cleanup, budget burn-down UI |
| M5 | Provider / LLM layer | **PARTIAL** | OpenAI-compatible client works with LM Studio/Ollama/vLLM/OpenRouter via `base_url`; `models.backend` hint; `models.api_key_env` bearer auth; LM Studio discovery guarded | Per-role backends + `ChatBackend` protocol + `capabilities()`; move retries/schema fallback into backend; presets for Ollama/vLLM; `context_window` auto-check |
| M6 | Config & customization | **PARTIAL** | `concurrency.searches`, `quality.domain_deny`, `models.api_key_env`, `models.backend`; field descriptions; generated `docs/config.md` + drift test; `dr init` presets quick/balanced/deep | Prompts directory/versioning; fetch/report/search/cache/plugins/UI config surface; `dr prompts`; Settings editor; config v2 migration table |
| M7 | Search, fetch, ingest | **PARTIAL** | Parallel search preserving deterministic order/rank (`p2_find.py`); domain deny list; existing concurrent fetch + dedup | Fetch tuning (per-domain limits, robots, retries/Retry-After, cache TTL); cross-page embedding batches (`EMBED_TOKEN_BUDGET` 1500 → ~6000); local corpus/URL/RSS ingestion; `dr ask`; source connectors |
| M8 | Pipeline & report | **PARTIAL** (unchanged) | P0–P6 machine, resume/backfill, verifier, synthesis, report/coverage/graph/manifest, rejected appendix, exports (optional extra) | Report templates + citation styles; executive summary; contradiction table; `dr resume --from pN`; cancel mid-HTTP-call; prompt injection hardening; `dr export` tested for pdf/docx/pptx (extras not installed here) |
| M9 | CLI & developer UX | **PARTIAL** | New: `dr init`, `dr doctor` (offline/online/JSON), `dr models`, `dr export`; updated help/UI error message | Rich progress + `--json` events + `--log-file`; `dr status --watch`; `dr serve` API; `dr bench`; `dr migrate`; `dr diff`; `dr clean`; `dr backup/restore` |
| M10 | Web UI | **PARTIAL** (pre-existing) | Loopback FastAPI app with run start/stop/resume/delete, claims, graph, report, exports, events | Settings editor; run comparison; SSE live log; claim explorer filters; graph node click; auth token option for non-loopback |
| M11 | Tests & quality | **PARTIAL** | **134 passed, 2 skipped** in ~6s; new tests for concurrency, reservations, parallel search, config docs drift, CLI tools, api-key header; bandit clean; pip-audit clean; ruff error rules pass | Fake model server (schema reject/500/truncated/slow); golden E2E fixture; hypothesis property tests; SSRF/injection test suite; coverage ≥ 85%; mypy (33 pre-existing errors) |
| M12 | Docs & distribution | **PARTIAL** | README rewrite (truthful numbers, Ollama/Docker quickstarts, limitations); `docs/config.md`; CHANGELOG | `examples/sample-run/`, demo GIF/screenshots, docs site (MkDocs), PyPI + GHCR publish, `CITATION.cff`, launch posts |
| M13 | Evaluation & benchmark | **PARTIAL** (pre-existing) | Deterministic evaluator (`dr evaluate`), template JSONL, saved `evaluation.json` | Curated 10–50 question benchmark with human labels; published metrics/hardware; regression gate in CI |
| M14 | Parallelism | **PARTIAL** | Parallel search (safe, deterministic); concurrent fetches (existing); thread-safe store + reservations (prerequisite) | Benchmark harness (`dr bench`); parallel embeddings; parallel claims/verify/synthesis only behind a `concurrent` backend capability + semaphores |
| M15 | Handoff & tracking | **DONE** | `todo/README.md` plan, this tracker, `todo/HANDOFF.md`, `todo/01..09` detailed plans | Keep statuses updated at each session end |

## Module details

### M1 — Release hygiene ✅

**Goal:** a stranger may legally use and contribute to the repo.

**Achieved**
- `LICENSE` (MIT, 2026 Abhishek Yadav GR), `pyproject.toml` license/author/classifiers/URLs.
- `CONTRIBUTING.md`, `SECURITY.md` (threat model + hardening), `CODE_OF_CONDUCT.md`.
- `.github/ISSUE_TEMPLATE/{bug,feature,setup}.yml`, `.github/PULL_REQUEST_TEMPLATE.md`.
- `CHANGELOG.md` (Keep a Changelog, 0.3.0 unreleased + 0.2.0 baseline).
- `.gitignore` expanded (coverage, ruff/mypy caches, docs site, `.env`).

**Verify:** `git ls-files LICENSE SECURITY.md .github` shows the files.

---

### M2 — CI, packaging, Docker 🟡

**Goal:** every change is tested on Linux + Windows, and releases are one tag away.

**Achieved**
- `.github/workflows/ci.yml`: matrix Linux (3.11/3.12/3.13) + Windows (3.12), ruff
  error rules, pytest with coverage, wheel build + clean-venv `dr --help`.
- `.github/workflows/release.yml`: tag `v*` → build → PyPI trusted publishing → GitHub
  Release with artifacts.
- `Dockerfile` (non-root user, `dr ui` entrypoint), `.dockerignore`,
  `docker-compose.yml` (`dr` + SearXNG + volume + healthcheck), `run.docker.yaml`.
- `[project.optional-dependencies]`: `test`, `dev`, `rerank`, `telemetry`, `exports`, `all`.

- ✅ CI run for `6b25f4f` is green: ubuntu 3.11/3.12/3.13, windows 3.12, package build.
- ✅ `python -m build` succeeds; wheel `deepresearch-0.3.0-py3-none-any.whl` installs in a
  clean venv, `dr --help` works, and `dr/web/{index.html,app.css,app.js}` are bundled.

**Remaining**
- [ ] `docker compose up --build` on a machine with Docker; verify host model reachability
      (Docker CLI was absent on this machine).
- [ ] Configure PyPI trusted publishing (environment `release`) and push a tag.
- [ ] Add `py.typed`, a coverage badge to README, and optionally Windows 3.11/3.13 jobs.

---

### M3 — Storage & SQLite safety ✅ (core)

**Goal:** concurrent phases cannot corrupt state or hit `database is locked`.

**Achieved**
- `Store` opens one SQLite connection **per thread** (`threading.local`), each with
  `busy_timeout=5000`, WAL, `synchronous=NORMAL`, foreign keys.
- `Store.close()` closes every connection opened by any thread; `conn` remains available
  as a property so existing call sites keep working.
- New `budget_reservations` table + index.
- Tests in `tests/test_concurrency.py`: 8 threads × 40 writes, thread-local identity,
  `PRAGMA integrity_check`.

**Remaining**
- [ ] `PRAGMA user_version` schema migrations and `dr migrate`.
- [ ] Audit CLI commands to always close stores (some paths return early).
- [ ] Optional stale-reservation sweep on startup (older than the wall-clock cap).

---

### M4 — Budget gate 🟡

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

### M5 — Provider / LLM layer 🟡

**Goal:** any OpenAI-compatible stack works without code changes.

**Achieved**
- `models.base_url` + `models.backend` (`lmstudio|ollama|vllm|openai|...`) and
  `models.api_key_env` → `Authorization: Bearer $ENV` header (never stored in config).
- Generic endpoint error messages include backend + base URL.
- `loaded_context()` LM Studio probe only runs when `backend == "lmstudio"`.
- `dr models` and `dr doctor` report endpoint reachability and role coverage.

**Remaining**
- [ ] `providers/` package: `ChatBackend` protocol, `capabilities()` (json_schema,
  reasoning, vision, max_context), per-role backend/model mapping.
- [ ] Move schema-fallback, retry-on-length, 5xx retry into the backend.
- [ ] `dr init --backend openai` prompt for `api_key_env`; document OpenRouter/vLLM URLs.
- [ ] Use `models.context_window` in `dr doctor` / planner truncation checks.

---

### M6 — Config & customization 🟡

**Achieved**
- New validated fields: `concurrency.searches`, `quality.domain_deny`,
  `models.api_key_env`, `models.backend`; bounds on numeric fields.
- Every field has a description; `scripts/gen_config_docs.py` renders `docs/config.md`;
  `tests/test_config_docs.py` fails if the docs drift from the pydantic models.
- `dr init` presets (`quick`, `balanced`, `deep`), backend URL table, overwrite guard.

**Remaining** (see `04-ux-and-customization.md` for the full surface)
- [ ] Prompts as files (`prompts.dir`) + `dr prompts list|show|diff` + prompt version in manifest.
- [ ] Fetch/search/report/cache/plugin/UI config sections with real wiring.
- [ ] Preset files (`presets/*.yaml`) usable from `dr research --preset`.
- [ ] `dr migrate` for old configs (currently `migrate_persisted_config` only on resume).

---

### M7 — Search, fetch, ingest 🟡

**Achieved**
- `p2_find.py` runs all sub-question queries through a `ThreadPoolExecutor` sized by
  `concurrency.searches` (default 4), while logging, candidate-cap accounting, reranking,
  and page creation remain serial in original query order → deterministic `run_pages`,
  `queries`, and page IDs.
- `quality.domain_deny` skips domains and subdomains before page creation.
- Tests in `tests/test_find_parallel.py` verify concurrency, order determinism, serial
  mode, and deny filtering.

**Remaining**
- [ ] Raise `EMBED_TOKEN_BUDGET` (1500 → ~6000) and batch embeddings across pages.
- [ ] Fetch tuning: per-domain concurrency, Retry-After, robots option, cache TTL.
- [ ] Local corpus ingestion (`dr ingest`), URL lists, RSS, sitemap crawl, YouTube captions.
- [ ] Search backend rate-limit ceilings per provider (SearXNG 8 / DDG 3).
- [ ] `dr ask <run>` RAG over an existing corpus.

---

### M8 — Pipeline & report 🟡 (pre-existing core, untouched)

**Achieved (from earlier work):** phase machine with resume/backfill and always-on
report emission; planner/extractor/writer/verifier roles; quote checks; coverage report;
claim graph; `report/` synthesis; exports module; telemetry; reranker; web UI.
**New adjacent additions:** report export CLI works for `md` without extras; PDF/DOCX/PPTX
raise a clean install hint when the optional extra is missing.

**Remaining**
- [ ] Report templates (technical/executive/due-diligence/lit review) + citation styles.
- [ ] `dr resume <id> --from p4|p5|p6`.
- [ ] Cancellation propagation into in-flight HTTP calls.
- [ ] Prompt-injection test corpus + hardening.
- [ ] Verify exports in CI where `[exports]` is installed.

---

### M9 — CLI & developer UX 🟡

**Achieved**
- `dr init` (flags: `-o/--output`, `--backend`, `--base-url`, `--model`, `--embedder`,
  `--question`, `--preset`, `--api-key-env`, `--force`).
- `dr doctor` (checks Python, data dir writable, endpoint + role models, SearXNG/DDG,
  lancedb/exports/rerank/api-key env, project DB integrity; `--offline`, `--json`).
- `dr models` (role table + available IDs; `--json`; clean error with fix hint).
- `dr export <run_id> --format pdf|docx|pptx|md [-o PATH]`.
- Help text and `--data-dir` handling updated; fixed stale "install the 'ui' extra" error.

**Remaining**
- [ ] `dr serve` API (reuse `web.py`), webhooks.
- [ ] Rich progress bar + `--json` NDJSON events + `--log-file`; `dr status --watch`.
- [ ] `dr bench`, `dr diff`, `dr clean`, `dr backup`/`dr restore`, `dr migrate`.
- [ ] `dr research --preset` + interactive `dr init` wizard.

---

### M10 — Web UI 🟡 (pre-existing, untouched)

**Remaining:** settings editor writing validated YAML; run comparison; live SSE log;
claim explorer filters; interactive graph; benchmark dashboard; optional auth token for
non-loopback binding (keep loopback default).

---

### M11 — Tests & quality 🟡

**Achieved**
- 134 passed, 2 skipped (optional `docx`/`reportlab` extras missing) in ~6s.
- New test files: `tests/test_concurrency.py`, `tests/test_find_parallel.py`,
  `tests/test_config_docs.py`, `tests/test_cli_tools.py`.
- `bandit -r src` → no issues (6 safe spots annotated with justification).
- `pip-audit` → no known vulnerabilities (project itself not on PyPI yet).
- `ruff check src tests scripts --select E9,F63,F7,F82` → all checks passed.
- Dev tools installed in `.venv` (ruff 0.17.7, mypy, bandit, pip-audit).

**Remaining**
- [ ] Full `ruff check` cleanup: 51 style findings (mostly `UP017 timezone.utc → UTC`,
      `UP037` quoted annotations, `B905 zip(strict=)`, import order).
- [ ] `mypy src/dr`: 33 pre-existing errors (synth.py, pipeline.py datetime shadowing,
      web.py Literal type, cli.py Optional narrowing). Not enforced yet.
- [ ] Fake model server with fault injection; golden end-to-end run on local fixture site.
- [ ] Hypothesis property tests for `clean/`, `budget.py`, `config.py`.
- [ ] SSRF/IPv6/redirect tests, prompt-injection tests, secret-redaction tests.
- [ ] Coverage report and ≥ 85% target.

---

### M12 — Docs & distribution 🟡

**Achieved**
- README rewritten: positioning, pipeline table, three quickstart paths (LM Studio,
  Ollama, Docker), command list, config highlights, evaluation, tests, layout, UI,
  limitations, license.
- `docs/config.md` generated; CHANGELOG, CONTRIBUTING, SECURITY, CODE_OF_CONDUCT.

**Remaining**
- [ ] `examples/sample-run/` from a real `run.small.yaml` run + 60s GIF + screenshots.
- [ ] MkDocs site (getting started, config, backends, prompts, architecture, API, FAQ).
- [ ] Publish to PyPI as `deepresearch` (verify name availability) and GHCR image.
- [ ] Curate `evals/benchmark.jsonl`, publish `docs/benchmarks.md`.
- [ ] Launch posts (Show HN, r/LocalLLaMA, LinkedIn) and README badges.
- [ ] Update portfolio site copy (still says "35 unit tests"; actual is 134 passed + 2 skipped).

---

### M13 — Evaluation 🟡 (pre-existing)

**Achieved:** `src/dr/evaluate.py`, `evals/benchmark.template.jsonl`, `dr evaluate`,
deterministic metrics (recall, precision@k, MRR, nDCG, claim P/R/F1, quote integrity).

**Remaining:** curated human-labelled benchmark; published results with hardware; CI
regression gate; known-failures section.

---

### M14 — Parallelism 🟡

| Stage | Status |
|---|---|
| P2 search | ✅ parallel via `concurrency.searches`, deterministic assembly |
| P3 fetch | ✅ existing `ThreadPoolExecutor(concurrency.fetches)` |
| P4 embed | ⬜ cross-page batches, raise token budget, cache |
| P4 claims | ⬜ only after concurrent backend + reservations (reservations ✅) |
| P5 verify | ⬜ same |
| P6 synth | ⬜ same; allocate IDs before fan-out |
| Benchmark | ⬜ `scripts/bench.py` / `dr bench` with baseline numbers |

---

### M15 — Handoff & tracking ✅

- `todo/README.md` — master plan and definition of done.
- `todo/MODULES.md` — this file (achieved vs remaining per module).
- `todo/HANDOFF.md` — exact resume point, commands, commit list, next steps.
- `todo/01..09-*.md` — detailed work items with acceptance criteria.

**Rule for the next session:** update the status column here and append a dated entry to
`HANDOFF.md` before stopping.
