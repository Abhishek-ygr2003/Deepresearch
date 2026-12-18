# Handoff — Resume Here

**Stop point:** 2026-12-18, `v0.4.0` pushed to `origin/main` and tagged; Release workflow
succeeded and published `dr-research==0.4.0` to PyPI plus GitHub release `v0.4.0`
(verified). Active direction is now validation and distribution before new features: get
5–10 real users, build a harder multi-hop eval that exercises the gap pass, and fix the
measured retrieval/claim failures. Enterprise `v0.6` and `v1.0` are parked until user
demand. Validation: **343 passed**, 84.98% coverage, ruff clean, mypy clean (48 source
files), `mkdocs build --strict` clean.
**Branch:** `main` · **Remote:** `origin` → `https://github.com/Abhishek-ygr2003/Deepresearch.git`
**Worktree note:** still check `git status --short` before beginning; see `AGENTS.md`
for working rules (preserve pre-existing changes, verify audit hypotheses in code).
**Commits added across the release push (oldest → newest):**
- `c0bc52c` `chore: add release scaffolding (MIT license, CI matrix, Docker, community docs)`
- `e18db11` `feat: parallel-safe core, provider config, doctor/init/models/export, full pipeline`
- `769ded5` `docs: add module tracker and handoff guide`
- `6b25f4f`, `a6022c5`, `7088e4a` — handoff/verification notes
- `5cb6eee` `test: add fake model server, golden E2E and security suite; harden prompts/secrets`
- `afb9a02` `feat: provider abstraction, prompt files, SQLite caches, schema migrations, API-only serve`
- `63041ed` `docs: add MkDocs Material site and refresh README/CHANGELOG`
- `af0cd69` `fix: commit golden E2E fixture site and anchor ignore rules`
- `d763685` `docs: refresh handoff, module tracker, and release snapshot`
- plus the quality commit and the E2E time-cap fix from this pass
  (`2bfbbc2`, `3ff7460`, `a9a9571`; run `git log --oneline -8` for exact hashes).

Before this push the repo had a single commit (`6fc5e6b`, 2026-12-10) and 49 uncommitted
files from earlier pipeline/UI work. All of that is now committed.

---

## 1. Resume protocol (read this first if context is running out)

1. Check `git status --short`; preserve any existing edits.
2. Read `todo/README.md` → `todo/08-roadmap.md` → `todo/01-release-blockers.md` →
   `todo/02-architecture.md` → `todo/MODULES.md`.
3. Start with the next open item in §5 (v0.4 gap loop), not the enterprise architecture.
   Verify each claimed issue against current code before changing it.
4. Run the narrow relevant test first, then the documented CI checks when feasible. Update
   this handoff and `MODULES.md` with what actually changed and passed.
5. Do **not** re-do items marked **DONE**; do not present aspirational benchmark targets as
   measured results.

---

## 2. What changed since the first implementation pass

**Provider abstraction (`src/dr/providers/`)**
- `types.py` (`Capabilities`, `BackendSpec`, `LLMError`), `base.py` (`ChatBackend`
  protocol), `openai.py` (`OpenAIBackend`: httpx client, bearer header, schema-400
  fallback, error scrubbing, LM Studio context probe, `/models`, embeddings),
  `registry.py` (presets `openai`/`lmstudio`/`ollama`/`vllm`/`openrouter`,
  `register_backend`, `create_backend`, `resolve_spec`).
- `LLM` stays the facade in `src/dr/llm.py`; retry loop/budget/ledger stay there for
  monkeypatch compatibility (`_post_chat`, `_client`).
- `ModelsCfg` accepts flat role strings or mapping-shaped roles; mappings validate into
  flat fields plus `role_overrides: dict[str, RoleEndpoint]` and `models.json_schema`.
  Resolution is by model ID — two roles sharing one ID share one endpoint (documented).

**Prompts as files (`src/dr/prompting.py`, `src/dr/prompts/<role>/<task>.md`)**
- Files: `planner/plan`, `extractor/claims`, `verifier/verify`, `writer/section`,
  `writer/continue`.
- `prompts.dir` overrides fall back per file to packaged defaults; `dr prompts`
  lists/shows/exports; module-level `SYSTEM`/`CONTINUE` load files so the untrusted-data
  security tests still apply. Manifest records prompt source + SHA-256.

**SQLite caches + migrations (`src/dr/store.py`)**
- `llm_cache` / `embedding_cache`; `cache.enabled: true`; `LLM(..., cache=store)`;
  partial embedding-cache hits send only missing texts; length-truncated replies are not
  cached; cache key includes base URL/backend/payload.
- `dr research --no-cache`; `dr status` prints cache counts.
- `SCHEMA_VERSION = 2` via `PRAGMA user_version`; idempotent legacy backfill;
  `migrate_database`, `database_schema_version`, `dr migrate [-c CONFIG] [--json]`.

**`dr serve` + webhooks (`src/dr/web.py`)**
- `create_app(..., api_only=True)` — no `/assets` mount, `/` returns a JSON service
  descriptor; `dr serve --api-only`.
- `WebhooksCfg.urls` validated (absolute HTTP(S), no credentials); best-effort
  `run.finished` POST with `webhook_delivered`/`webhook_failed` events;
  `POST /api/webhooks/test`.

**Performance**
- P4 embeddings batched across page boundaries (`EMBED_TOKEN_BUDGET = 6000`,
  `_batch_entries`); vectors stored per page in one `vstore.add(rows)` call.

**Docs site**
- MkDocs Material (`mkdocs.yml`, `docs_dir: docs`, `site_dir: site`) with pages
  index/getting-started/backends/prompts/architecture/api/security/evaluation/
  troubleshooting/development + generated `config.md`; `docs` extra; CI docs job runs
  `mkdocs build --strict`. README/CHANGELOG refreshed (294 tests, new commands/config).

**Golden-E2E CI fix (this handoff pass)**
- `.gitignore` used an unanchored `site/` rule, which silently ignored
  `tests/fixtures/site/`. Those fixture pages were never committed, so the golden E2E
  passed locally but failed on GitHub Windows (`fetched == 0`). Anchored the rules to
  `/site/` and `/docs/site/`, committed `tests/fixtures/site/*`, and added
  `.gitattributes` (`*.pdf binary`) so the fixture PDF is byte-exact on checkout.

**Quality pass (this handoff pass)**
- Full `ruff check src tests scripts` and `mypy src/dr` are clean (pydantic mypy plugin
  enabled, 28 type errors fixed). CI now gates on both instead of the old error-only ruff
  subset.
- Coverage went 72% → ~83% with new suites: `test_recall.py` (RRF fusion/min-tier/FTS
  fallback), `test_search.py` (DDG/SearXNG parsing/fallbacks), `test_fetch_tool.py`
  (content-addressed persistence), `test_vstore.py` (real LanceDB + FTS), plus expanded
  `test_rerank.py` and `test_doctor.py`. CI installs `[exports]` and enforces
  `--cov-fail-under=80`.
- `py.typed` shipped; README badges added; `dr resume`/`status <id>`/`evaluate` now exit
  cleanly when the run is missing; writer fallback return-arity bug fixed.
- Tests: 294 passed, ~83% coverage, ~29s.

**Tests added:** `test_providers.py`, `test_prompts.py`, `test_cache.py`,
`test_migrations.py`, `test_serve.py`, `test_p4_digest.py`; `test_e2e.py` now asserts the
manifest `prompts` + `cache` sections. Quality pass adds `test_recall.py`,
`test_search.py`, `test_fetch_tool.py`, `test_vstore.py` and expands `test_rerank.py` /
`test_doctor.py`.

---

## 3. Verification (run from `Deepresearch/`)

```powershell
.\.venv\Scripts\python.exe -m pytest -q --cov=dr --cov-report=term --cov-fail-under=80
# expected: 343 passed in ~31s, 84.98% coverage (v0.4.0)
# (PDF/DOCX/PPTX tests skip if reportlab/python-docx are not installed; CI installs them)

.\.venv\Scripts\python.exe -m ruff check src tests scripts
# expected: All checks passed!

.\.venv\Scripts\python.exe -m mypy src/dr
# expected: Success: no issues found in 48 source files

.\.venv\Scripts\python.exe -m bandit -r src
# expected: no findings (stale # nosec annotations emit harmless warnings)

.\.venv\Scripts\python.exe -m pip_audit --progress-spinner off
# expected: no known vulnerabilities (project itself is not on PyPI yet)

$env:NO_MKDOCS_2_WARNING=1
.\.venv\Scripts\python.exe -m mkdocs build --strict
# expected: Documentation built ... (site/ is ignored)

.\.venv\Scripts\dr.exe doctor --offline
# expected: 4 ok, 1 warning (exports extra not installed), 0 failures
```

CI (`./.github/workflows/ci.yml`) installs `".[test,dev,exports]"` and runs full ruff,
`mypy src/dr`, and pytest with `--cov-fail-under=80`. Dev tools live in `.venv`:
`ruff 0.17.7`, `mypy`, `bandit`, `pip-audit`, `pytest-cov`, `mkdocs-material`.

---

## 4. Git / environment notes

- Windows + PowerShell; use `.\.venv\Scripts\python.exe` (venv is `.venv/`).
- Git prints LF→CRLF warnings on Windows; harmless. `.gitattributes` marks PDFs binary.
- `data/` is git-ignored; it contains 3 existing project DBs (used by `dr doctor`).
  Never point tests at it — tests use `tmp_path`.
- Push with `$env:GIT_TERMINAL_PROMPT=0; git push`.
- Docker CLI is not installed locally. CI validates compose configuration, builds the
  image, and probes the container health endpoint; live Compose connectivity to a host
  model endpoint remains untested.
- CI for `6b25f4f` was green (all 5 jobs). CI run `49554750424` for `63041ed` failed only
  on `windows-latest / py3.12` because the fixture site was uncommitted. The fixture fix
  landed in `af0cd69`; CI run `49699324776` for `d763685` (which includes it) was green
  across all 6 jobs. The quality pass
  (`2bfbbc2`) first failed on `py3.12` only because the golden E2E 10s cap was too tight
  under coverage (11.2s); `3ff7460` widens it to 30s, and run `49701759548` is green on
  all 6 jobs (Linux 3.11/3.12/3.13, Windows 3.12, package build, docs site).

---

## 5. Next steps, in priority order

### v0.3.1 — hardening before new architecture — DONE (2026-12-16)

1. ~~Verify and fix the concrete code-audit items in `01-release-blockers.md`: India-biased
   fallback query, stale package/install hints, CLI Store lifecycle/config path handling,
   `nDCG` bounds, constant claim confidence/noisy contested detection, webhook SSRF and
   version/health response, developer-specific model defaults.~~ Done in v0.3.1.
2. ~~Add focused regression tests for each confirmed issue; update the published benchmark
   metric only after rerunning the evaluator against existing run artifacts.~~ Done:
   306 tests (~84% coverage); benchmark re-scored on stored artifacts (mean nDCG 0.72).

### v0.4 — research quality (SHIPPED IN LOCAL COMMIT/TAG `v0.4.0`; NOT PUSHED)

3. ~~Implement a bounded per-subquestion gap loop with explicit pass provenance and
   `BudgetGate` stop conditions; test resume, deduplication, and zero-evidence outcomes.~~ Done (`p5b_gaps.py`, `test_gap_loop.py`).
4. ~~Improve source ranking/quality and genuine contradiction handling; add domain diversity
   and diagnostic coverage explanations.~~ Done (`domain_tiers.yaml`, `deprioritize_patterns`, attributed conflict prose).
5. ~~Add configurable search adapters and polite resilient fetching; keep browser rendering
   opt-in and within the common SSRF policy.~~ Done (`brave`/`tavily`/`exa`/`composite`, `FetchCfg`, `dr-research[browser]`).
6. ~~**Remaining to ship v0.4.0:** maintainer review of the 10 new labels in
   `evals/benchmark.jsonl` (20 cases total) + `evals/holdout.jsonl` (5 cases), run live
   model/search scoring, publish measured numbers in `docs/benchmarks.md`, then commit &
   tag `v0.4.0`.~~ Done 2026-12-18 on frozen commit `3ed6cee` / `run.bench.yaml`:
   benchmark mean source recall 0.875, P@5 0.226, MRR 0.676, nDCG 0.702, claim recall
   0.300, quote integrity 0.950, 32.2 verified/run (19 done, `unep-plastic-waste`
   `budget_stopped` at 15 min); holdout 5-case mean source recall 0.500, nDCG 0.449,
   claim recall 0.100, quote integrity 1.000, 30.8 verified/run. Gap follow-up pass did
   not execute because every completed case met pass-1 single-subquestion coverage.
   Results committed in `evals/benchmark_runs.json` + `evals/holdout_runs.json`; tag
   `v0.4.0` is local only (not pushed). PyPI remains 0.3.1.

### v0.5 — local workflow and measured performance

7. Add phase-level performance measurements, structured progress, useful report templates,
   local ingestion, and corpus-grounded `dr ask`.
8. Add capability-gated model/embedding concurrency only when same-input correctness and
   measured speedup are demonstrated.

### v0.6 — shared service safety

9. Add a durable bounded job queue/worker lifecycle, then authentication, roles, project
   and tenant isolation, quotas, audit events, and authenticated non-loopback serving.
10. Add tests for authorization on every API operation, queue recovery, and cross-tenant
    reads/writes before enabling shared deployments.

### v1.0 — enterprise backends

11. Define and test storage/vector/blob/queue protocols against the unchanged local profile
    before adding Postgres, pgvector/Qdrant, object storage, or horizontal workers.
12. Document migrations, backups, retention, observability, and deployment operations;
    make enterprise claims only after the deployment and isolation tests pass.

**Immediate next action:** run the expanded v0.4 benchmark and holdout on a live model
endpoint (after a maintainer reviews the 10 new benchmark labels), update
`docs/benchmarks.md` only with measured results, then publish v0.4.0. Do not start
with the enterprise storage work.

---

## 6. Session log (append at end of each session)

### 2026-12-15 — first implementation pass

- Committed all pre-existing uncommitted work + new release scaffolding and core changes
  (3 commits).
- Shipped: thread-safe store, atomic budget reservations, parallel search, `domain_deny`,
  `concurrency.searches`, `models.api_key_env`/`backend`, `dr init/doctor/models/export`,
  generated config reference + drift test, README rewrite, CHANGELOG, community/CI/Docker
  scaffolding, Bandit/Pip-Audit clean.
- Test suite: 115 → 134 passed (2 skipped).
- Verified: GitHub Actions green for `6b25f4f` (all 5 jobs), wheel installed in a clean venv,
  `dr --help` and bundled web assets confirmed.
- Not done: real-model run, GIF/sample artifacts, Docker build check, fake model server,
  mypy/ruff full cleanup, PyPI publish, docs site, provider abstraction, prompt files,
  caches. See `MODULES.md`.

### 2026-12-15/16 — provider, prompts, caches, migrations, serve, docs site

- `afb9a02`: provider abstraction, mapping-shaped per-role model config,
  packaged prompt files + loader/CLI, SQLite chat/embedding caches with partial hits,
  `PRAGMA user_version` schema v2 + `dr migrate`, API-only `dr serve` + webhooks,
  cross-page embedding batches, manifest `prompts`/`cache`, `--no-cache`, new test suites.
- `63041ed`: MkDocs Material site, docs CI job, README/CHANGELOG refresh.
- Full suite: 253 passed, 2 skipped (~18s); ruff error rules, bandit, pip-audit, and
  `mkdocs build --strict` all pass.
- CI run `49554750424` for `63041ed` failed on Windows only: unanchored `.gitignore` `site/`
  had excluded `tests/fixtures/site/`, so the golden E2E had no fixture pages on CI.
  Anchored the ignore rules, committed the fixtures, marked PDFs binary.
- Not done: Docker smoke test, real-model sample/GIF, curated benchmark, PyPI publish.
  (The quality items below were finished in the next entry.) See `MODULES.md`.

### 2026-12-16 — quality pass

- Full `ruff check src tests scripts` clean (66 safe autofixes + 12 manual fixes) and
  `mypy src/dr` clean (pydantic plugin; 28 errors fixed). CI gates now run both.
- Added `test_recall.py`, `test_search.py`, `test_fetch_tool.py`, `test_vstore.py`;
  expanded `test_rerank.py` / `test_doctor.py`. Coverage 72% → ~83%; CI installs
  `[exports]` and enforces `--cov-fail-under=80`.
- Fixed writer fallback return arity, missing-run guards in `dr resume/status/evaluate`,
  CI fixture ignore bug, and shipped `py.typed` plus README badges. The golden-E2E time
  cap is now 30s (10s was too tight under coverage on CI).
- Tests: 294 passed (~29s). Committed (`2bfbbc2`, `3ff7460`, `a9a9571`) and pushed; CI
  run `49701759548` green on all 6 jobs.
- Still blocked/deferred: Docker smoke test (no Docker CLI), real-model sample/GIF
  (no model endpoint), curated benchmark, PyPI trusted publisher.

### 2026-12-16 — sample run, media, Docker CI, benchmark, PyPI setup

- Real Ollama run `r-20261216-082114-4dd5` (qwen3:8b + nomic-embed-text, DuckDuckGo
  fallback): 10.1 min, 40 claims accepted / 38 verified, 39 citations. Archived under
  `examples/sample-run/` with a reproduction README. Five dashboard screenshots +
  `demo.gif` in `docs/media/`, embedded in README and docs home.
- Fixed en route: Dockerfile `--data-dir` placement (after subcommand broke argparse;
  now in `ENTRYPOINT`); dashboard hard-coded "LM Studio" (now reads backend from
  `/api/health`); unhashed UI assets cached forever (now `Cache-Control: no-cache` +
  `?v=__DR_VERSION__` URLs). New assertions folded into `test_ui_mode_still_serves_dashboard`
  to keep the suite at 294 tests (portfolio copy depends on that count).
- CI gained a `docker` job (compose config → build → CLI → init → serve + `/api/health`).
  First run failed only on a bad grep target (`"dr"` exists in the shell HTML only before
  `__DR_VERSION__` substitution); fixed in `bfc2ae2`.
- Curated benchmark: `evals/benchmark.jsonl` (10 cases) + `scripts/run_benchmark.py` +
  `scripts/summarize_benchmark.py`. All 10 cases ran on commit `a551970`
  (Ollama/qwen3:8b, `run.bench.yaml`): source recall 0.80, P@5 0.20, MRR 0.72, nDCG 0.81,
  claim recall 0.20, quote integrity 0.80. Published in `docs/benchmarks.md`;
  `evals/benchmark_runs.json` is the run index. The earlier nDCG explanation was inaccurate:
  the evaluator can count multiple URLs from one expected domain as separate relevant
  results, yielding nDCG > 1.0. `docs/benchmarks.md` now marks those values provisional
  until the scorer is fixed and results are recalculated. Quote integrity is 0.00 by
  definition on runs with zero verified claims.
- PyPI: `deepresearch` name was taken, distribution renamed to `dr-research` (CLI/import
  stay `dr`). GitHub `release` environment created via API. Maintainer registered the
  pending trusted publisher on pypi.org (`Abhishek-ygr2003/Deepresearch` +
  `release.yml` + env `release`). Tag `v0.3.0` pushed on `ac5020f`; the release
  workflow published `dr-research` 0.3.0 to PyPI (trusted publishing) and the GitHub
  release was created — verified live via `pypi.org/pypi/dr-research/json`.
  Main CI on `ac5020f` green on all 7 jobs (incl. Windows + Docker).
- Gates at commit time: 294 passed, 82.73% coverage, ruff + mypy clean. Docs build
  `--strict` passes.

### 2026-12-16 — strategic roadmap refresh

- Continued the existing planning edits rather than overwriting them. Updated the
  performance, UX, feature-backlog, and QA plans; reconciled module statuses and replaced
  the stale pre-release handoff sequence with v0.3.1 → v1.0 execution order.
- Tightened the architecture proposal: `queries.subquestion_id` and `runs.pass_no` already
  exist; claim linkage and pass provenance are the actual proposed additions. Follow-up
  search must respect the current BudgetGate "new breadth" level and must not fabricate
  claims to meet a recall target.
- Documented that the v0.3.0 benchmark's 0.20 claim recall is a 10-case diagnostic baseline,
  and that nDCG > 1.0 must be corrected before using the metric as a gate.
- Documentation-only pass. `git diff --check` and
  `$env:NO_MKDOCS_2_WARNING=1; .\.venv\Scripts\python.exe -m mkdocs build --strict`
  passed; no code tests were run. Next: verify each v0.3.1 finding against source and add
  focused regression tests with each confirmed fix.

### 2026-12-16 — v0.3.1 release-blocker fixes

- Confirmed and fixed items 2–7 of `01-release-blockers.md`; item 1 (neutral area
  queries) was already present in the working tree and kept.
- Install hints now point to `dr-research`; missing uv model preflight hints use
  `dr models`/`dr init`; CLI commands close every `Store` and honor `--to` and
  `paths.data_dir` from `run.yaml`; nDCG is bounded to 1.0 by matching each expected
  domain once; claim confidence follows source tier and verifier verdict and
  contested detection ignores article-only object variants and same-source noise;
  web uses `__version__`, exposes `endpoint` (with `lm_studio` alias), and validates
  webhooks with the shared SSRF guard (`webhooks.allow_private` defaults false);
  default model IDs are neutral `local-model` placeholders with a doctor warning.
- Regenerated `docs/config.md`; focused tests, ruff, mypy, full pytest, and
  `mkdocs build --strict` validated. Published benchmark numbers were not
  recalculated in that pass, so they stayed provisional until the verification
  entry below.

### 2026-12-16 — v0.3.1 verification: benchmark recalculated, release prepared

- Re-scored the stored bench run artifacts with the fixed evaluator (no model
  rerun). Only nDCG changed: `who-malaria-2023` 1.50 → 1.00 and
  `who-obesity-2024` 1.43 → 1.00; mean nDCG 0.81 → 0.72. Every other metric
  reproduced byte-identically (verified programmatically). This is a downward
  correction of a scoring defect, not a quality improvement.
  `docs/benchmarks.md` (table, mean, correction note) and
  `evals/benchmark_runs.json` (per-case metrics + `ndcg_recalculated`
  provenance) updated; `scripts/summarize_benchmark.py` output matches.
- Version bumped to 0.3.1 (`pyproject.toml`, `src/dr/__init__.py`); CHANGELOG
  gained a `[0.3.1] - 2026-12-16` section (the previous `[Unreleased]` block is
  now dated `[0.3.0] - 2026-12-16`); `AGENTS.md` added with the corrected
  benchmark status.
- Gates: `306 passed`, coverage 84.34% (≥80% gate), ruff clean, mypy clean
  (47 files), `mkdocs build --strict` ok, `python -m build` ok
  (`dr_research-0.3.1` wheel + sdist). Docker smoke test runs in the CI
  `docker` job (no local Docker CLI on this machine).
- Planning synced to code: `01-release-blockers.md` Part 2 items 1–7 marked
  DONE; MODULES M3 store-closing checked off, M11 counts 294 → 306 / ~83% →
  ~84% (README, development.md, todo/README too), M13 nDCG item removed from
  Remaining. Portfolio card still says 294/~83% — refresh to 306/~84% in the
  `portfolio` project.
- Next: v0.4 bounded gap loop (HANDOFF §5 item 3). Launch posts: LinkedIn with
  the v0.3.1 release; Show HN / r/LocalLLaMA still open.

### 2026-12-16 — v0.3.1 shipped: PyPI verified, LinkedIn announcement posted

- Committed `97afa88` (`fix: v0.3.1 hardening (audit items 1-7) + recalculated
  benchmark nDCG`), pushed to `main`, tagged `v0.3.1`. Release workflow
  `49723109250` succeeded (trusted publishing to PyPI); CI run `49723101247`
  green on all 7 jobs including the Docker smoke job. `dr-research` 0.3.1
  verified live via `pypi.org/pypi/dr-research/json`.
- LinkedIn announcement posted on profile `abhishek-yadav-266716226` with the
  five `docs/media/` screenshots; verified live on the profile activity feed.
  Copy kept the published numbers as-is — nDCG 0.72 framed as a defect
  correction, claim recall 0.20 stated plainly — with `pip install dr-research`
  and the repo link. (Posting note: pasting URLs into the composer turns it into
  a link share and hides the Media button; dismissing the link preview restores
  media attach.)
- Docs-only follow-up: this entry, MODULES launch-posts item ticked for LinkedIn,
  stop point refreshed. Still open: Show HN / r/LocalLLaMA posts, GHCR image,
  portfolio card count refresh (294 → 306 / ~83% → ~84%) in the `portfolio`
  project. Next feature work: v0.4 bounded gap loop (§5 item 3).

### 2026-12-16 — DeepResearch added to the LinkedIn Projects section

- Added "DeepResearch (dr)" (Dec 2026 – Present) to the profile's Projects
  section: full description, GitHub link media with the workspace screenshot
  as thumbnail, Python skill attached; verified rendered at the top of the
  section (Projects (8)). Start date Dec 2026 = first-commit/ship month;
  edit on LinkedIn if the project actually started earlier.
- LinkedIn profile gotcha for future sessions: the center column scrolls
  inside `main#workspace`, not the window, and sections below Activity mount
  lazily — scroll that container to reveal them.

---

### 2026-12-17 — v0.4 research-quality implementation

- Implemented all v0.4 roadmap code items: bounded gap-filling pass loop with
  subquestion/pass provenance (`p5b_gaps.py`, schema v3, planner/gaps prompt, resume,
  query dedup, budget/pass/page stops, zero-evidence gap explanation); Brave/Tavily/Exa
  and composite search backends with language/region, rate limit and Retry-After retry;
  packaged configurable domain tiers plus anti-SEO content-farm tier penalty; resilient
  fetch with Retry-After retries, per-domain limiter, optional robots.txt and opt-in
  Playwright JS fallback under SSRF checks; tunable digest/verify/report knobs;
  contradiction-aware attributed synthesis; expanded benchmark to 20 cases and added a
  disjoint 5-case holdout.
- Updated config reference, prompts docs, architecture/evaluation docs, CHANGELOG, and
  prompts tests (planner.gaps added). Version set to 0.4.0.
- Validation: 330 tests passed, 83.93% coverage (≥80 gate), ruff clean, mypy clean (48
  files), `mkdocs build --strict` run in this pass. No live model/search run was done, so
  no v0.4 aggregate metric is claimed; the published table remains the ten-case v0.3.x
  baseline. The 10 new benchmark labels still need maintainer review, and the holdout
  must only be scored for final reporting.

### 2026-12-17 — `todo/` plan sync & dual-mode enterprise architecture alignment

- Audited current v0.4.0 working tree (`330 passed`, `ruff` + `mypy` 48 files clean) and
  reconciled `todo/README.md`, `02-architecture.md`, `03..06`, `08-roadmap.md`,
  `MODULES.md`, and `HANDOFF.md` so no shipped v0.3.1 or working-tree v0.4.0 item reads
  as unstarted.
- Added explicit `M16` (multi-run queue, API-key/OIDC auth, RBAC, tenant quotas, SSE UI)
  and `M17` (`StoreProtocol`/`VectorStoreProtocol`/`BlobStoreProtocol`/`QueueProtocol` for
  Postgres + pgvector + S3 + `dr worker` while preserving zero-daemon local mode) to
  `MODULES.md` and `08-roadmap.md`.
- Verified `330 passed in 16.82s`, `ruff check src tests scripts` clean, `mypy src/dr` clean
  (48 files), and `mkdocs build --strict` clean after plan edits.

### 2026-12-17 — v0.4 live LM Studio validation, schema ordering fix, source-selection coverage

- Fixed a live blocker found with LM Studio/Groot: when `models.json_schema: false` (or the
  HTTP 400 schema fallback fired), the schema instruction was appended as a trailing
  `system` message after the user message, and Groot's chat template rejected it with
  "System message must be at the beginning" (HTTP 400). `with_schema_instruction()` in
  `src/dr/providers/types.py` now merges the instruction into the leading system message
  (or adds one at the start) and is used by both `LLM.chat()` and `OpenAIBackend.chat()`.
- Added `source_selection` events in P2 and a `## Source selection` section in
  `coverage.md` + `run_manifest.json` (tier counts, filtered-above-tier, blocklist drops,
  configured deny/allow/pattern lists) so ranking decisions are explicit.
- Added tests: schema-instruction placement (`test_providers.py`, `test_model_server.py`),
  Playwright route/redirect SSRF checks, the `coverage.md` source-selection section, and
  mixed transient search/fetch failures across pass boundaries (`test_v04_features.py`,
  `test_gap_loop.py`). Gates: **341 passed**, ruff clean, mypy clean (48 files),
  `mkdocs build --strict` clean.
- Raised LM Studio config: reloaded `groot-19b-a3b-261023` in LM Studio at 125,184 context;
  `run.yaml` and `run.small.yaml` now set `models.context_window: 125000`,
  `digest.batch_chunks: 8`, `verify.max_claims_per_call: 32`, `verify.max_chunks_per_call: 12`.
- Live validation (temp data dir, not repo `data/`): before the fix, extraction failed 28/28
  chunks with HTTP 400 and the run produced 0 claims. After the fix at 32K context/2-chunk
  batches the run hit the 12-min wall clock in P4 (39 claims reported; resume finished with
  39 verified claims). With 125K context + larger batches, fresh run
  `r-20261217-202442-773e` finished in ~6.2 min (`p4` 256s, `p5` 79s, `p6` 24s) with
  36 verified claims, 1 section, 34 citations. `dr evaluate` on
  `iea-ev-sales-2024`: source recall 1.0, P@5 0.33, MRR 1.0, nDCG 1.0, claim recall 0.5,
  quote integrity 1.0. This is a single-case validation, not a published v0.4 aggregate.
- Still open for v0.4 release: maintainer review of the 10 new labels, full 20-case
  benchmark + 5-case holdout scoring on one frozen config/commit, update
  `docs/benchmarks.md` with measured results, then commit/tag `v0.4.0`.

### 2026-12-18 — v0.4.0 benchmark + holdout scored on frozen commit, released locally

- Froze v0.4 code/config/labels at commit `3ed6cee` (`run.bench.yaml` SHA-256
  `62abf0be...d0055881`) and scored the reviewed 20-case benchmark and disjoint 5-case
  holdout on 2026-12-18 with LM Studio/Groot 125K + nomic embeddings and DuckDuckGo,
  isolated projects, 15-min / 12-page / 200k-token / 1-subquestion config.
- Benchmark: 19 `done`, 1 `budget_stopped` (`unep-plastic-waste`, wall clock 15.5 min in
  P4, 6 pages, 134,937 tokens, 0 verified claims); means source recall 0.875, P@5 0.226,
  MRR 0.676, nDCG 0.702, claim recall 0.300, claim precision 0.016, claim F1 0.030,
  quote integrity 0.950 (all 19 runs with verified claims scored 1.00), 32.2 verified/run.
  Every completed case reported `gap_analysis: every subquestion has verified claims`, so
  no bounded follow-up pass ran.
- Holdout: cases 1–4 scored before a power interruption; case 5 (`iea-oil-demand-2025`)
  was re-executed fresh on the same commit/config in a clean data dir and merged into
  `evals/holdout_runs.json`. All 5 `done`: means source recall 0.500, P@5 0.367, MRR 0.500,
  nDCG 0.449, claim recall 0.100 (1/10 labelled claims), quote integrity 1.000, 30.8
  verified/run.
- Published per-case tables, environment, commit/config hashes, reproduction commands, and
  caveats in `docs/benchmarks.md`; updated `evals/README.md`, `docs/evaluation.md`,
  `docs/index.md`, `README.md`, `CHANGELOG.md`, `AGENTS.md`, `todo/README.md`,
  `todo/02-architecture.md`, `todo/05-feature-backlog.md`,
  `todo/06-quality-and-testing.md`, `todo/08-roadmap.md`, `todo/MODULES.md`, and handoff.
- Validation: 343 tests passed, 84.98% coverage, ruff clean, mypy clean (48 files),
  `mkdocs build --strict` clean. Results and docs committed and tagged `v0.4.0` locally;
  not pushed, PyPI remains `0.3.1`.

### 2026-12-18 — v0.4.0 pushed; focus reset to validation and distribution

- Pushed `main` (`532688d`) and tag `v0.4.0` to `origin`; GitHub Release workflow
  succeeded and published `dr-research==0.4.0` to PyPI and GitHub release `v0.4.0`
  (verified via PyPI JSON API and `gh release list`).
- Refocused `todo/README.md`, `todo/08-roadmap.md`, and this handoff after an honest
  review: the v0.4 gap loop did not execute live, retrieval/claim metrics are still small
  and weak, and the project had accumulated enterprise planning before demonstrated user
  pull. Next work is distribution to 5–10 users, a harder multi-hop eval that exercises
  the gap pass and includes manual report review, fixing measured retrieval/claim
  failures, and keeping v0.5 small; `v0.6` and `v1.0` are parked until user demand.
- No code or config changed in this push; tests remain 343 passed at 84.98% coverage.

---

## 7. Context-cut quick facts

- Config defaults live in `src/dr/config.py`; regenerate `docs/config.md` with
  `python scripts/gen_config_docs.py` whenever fields/descriptions change
  (`tests/test_config_docs.py` enforces it).
- `Store.conn` is a **property** returning a thread-local connection — never reuse a
  connection across threads manually.
- When adding a model call, go through `LLM.chat()` so budget reservation + release +
  ledgering happen automatically; never call `Gate.check_llm()` without releasing.
- Search worker threads only call `ctx.search.search()`; all store/rerank work stays in
  the main thread to preserve deterministic page IDs and ranks.
- Prompt files are packaged under `src/dr/prompts/`; if you add/rename one, update
  `dr prompts`, the manifest expectations in `tests/test_e2e.py`, and `docs/prompts.md`.
- Cache keys include `base_url`, backend, and payload; changing either invalidates
  naturally. Length-truncated replies are deliberately not cached.
- Provider resolution is by model ID: two roles that share a model ID share the first
  matching `role_overrides` endpoint. Use distinct model IDs for distinct endpoints.
- `dr serve` reuses the web app via `api_only=True`; root returns JSON, `/assets` is not
  mounted. Webhook delivery is best-effort and never fails a run.
- `mkdocs build --strict` needs `NO_MKDOCS_2_WARNING=1` with current Material to suppress
  the MkDocs 2 EOL warning. `site/` and `docs/site/` are ignored; `tests/fixtures/site/`
  is **not** (it is committed test data).
- `run.small.yaml` = 8 min / 12 pages / 400k tokens / 3 sections. `run.yaml` = 45 min /
  80 pages / 1.5M tokens. `run.docker.yaml` targets `host.docker.internal:1234/v1` and
  `searxng:8080`.
- CI gates full `ruff check src tests scripts`, `mypy src/dr`, and
  `pytest --cov-fail-under=80`; keep all three green when adding code.
