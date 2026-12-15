# Handoff — Resume Here

**Stop point:** 2026-12-15, after finishing the first implementation pass of `todo/`.
**Branch:** `main` · **Remote:** `origin` → `https://github.com/Abhishek-ygr2003/Deepresearch.git`
**Commits added this session:**
- `c0bc52c` `chore: add release scaffolding (MIT license, CI matrix, Docker, community docs)`
- `e18db11` `feat: parallel-safe core, provider config, doctor/init/models/export, full pipeline`
- plus one `docs:` commit containing `todo/MODULES.md` and this file (run `git log -4 --oneline`).

Before this session the repo had a single commit (`6fc5e6b`, 2026-12-10) and 49 uncommitted
files from earlier pipeline/UI work. All of that is now committed.

---

## 1. Resume protocol (read this first if context is running out)

1. Read `todo/HANDOFF.md` (this file) → `todo/MODULES.md` (what is done vs left) →
   `todo/README.md` (plan + definition of done).
2. Run the verification commands in §3; all must pass before new work.
3. Open the first unchecked item in §5 and continue. Update `todo/MODULES.md` statuses and
   append a short dated note to §6 of this file before stopping again.
4. Do **not** re-do items marked **DONE** in `MODULES.md`.

---

## 2. What changed this session (files)

**New**
- `src/dr/doctor.py` — setup diagnostics (`Check`, `run_checks`, `format_checks`, `summarize`).
- `src/dr/init_cmd.py` — config presets, backend URLs, `build_config`, `write_config`.
- `scripts/gen_config_docs.py` — generates `docs/config.md` from pydantic models.
- `docs/config.md` — generated config reference (do not edit by hand).
- `tests/test_concurrency.py`, `tests/test_find_parallel.py`, `tests/test_config_docs.py`,
  `tests/test_cli_tools.py`.
- Release/community files: `LICENSE`, `CONTRIBUTING.md`, `SECURITY.md`,
  `CODE_OF_CONDUCT.md`, `CHANGELOG.md`, `Dockerfile`, `.dockerignore`, `run.docker.yaml`,
  `.github/workflows/{ci,release}.yml`, `.github/ISSUE_TEMPLATE/*`, `.github/PULL_REQUEST_TEMPLATE.md`.
- `todo/` (planning docs created earlier in the same task).

**Modified**
- `src/dr/store.py` — thread-local connections + `busy_timeout`, `close()` all connections,
  `budget_reservations` table, `reserve_tokens` / `release_reservation` / `reserved_tokens`.
- `src/dr/budget.py` — atomic `check_llm` returning reservation id, `release()`, reserved
  tokens in `ratio()`/`snapshot()`; old StubStore tests still pass via fallback.
- `src/dr/llm.py` — `api_key_env` bearer header, reservation release in `finally`, generic
  endpoint errors, LM Studio-only `loaded_context`, removed duplicate pre-check before
  structured retry.
- `src/dr/phases/p2_find.py` — parallel queries via `ThreadPoolExecutor` with
  deterministic serial assembly; `quality.domain_deny`.
- `src/dr/config.py` — new fields + bounds + descriptions for every field.
- `src/dr/cli.py` — `init`, `doctor`, `models`, `export` commands; help text; reserved-token
  line in `dr status`; fixed stale `ui` extra message; parser description generic.
- `src/dr/__init__.py` — version `0.3.0`.
- `pyproject.toml` — version 0.3.0, MIT license, authors, classifiers, URLs, `dev`/`all`
  extras, coverage/ruff/mypy config.
- `README.md` — rewritten (truthful counts, Ollama/LM Studio/Docker quickstarts, limitations).
- `docker-compose.yml` — added `dr` service, healthcheck, volume, host-gateway.
- `src/dr/{cli,store,web,graph,vstore,clean/extract}.py` — annotated safe Bandit false
  positives with `# nosec` + justification comments.

---

## 3. Verification (run from `Deepresearch/`)

```powershell
.\.venv\Scripts\python.exe -m pytest -q
# expected: 134 passed, 2 skipped (skips need docx/reportlab; install ".[exports]" to run)

.\.venv\Scripts\python.exe -m ruff check src tests scripts --select E9,F63,F7,F82
# expected: All checks passed!

.\.venv\Scripts\python.exe -m bandit -r src
# expected: No issues identified

.\.venv\Scripts\python.exe -m pip_audit --progress-spinner off
# expected: No known vulnerabilities found (project itself not on PyPI yet)

.\.venv\Scripts\dr.exe doctor --offline
# expected: 4 ok, 1 warning (exports extra not installed), 0 failures
```

Known baselines (not regressions):
- Full `ruff check src tests scripts` → 51 style findings (pre-existing; mostly `UP017`,
  `UP037`, `B905`, import order).
- `mypy src/dr` → 33 errors in 9 files (pre-existing; synth.py, pipeline datetime shadowing,
  web.py Literal, cli.py Optional narrowing).
- Dev tools were installed into `.venv`: `ruff 0.17.7`, `mypy`, `bandit`, `pip-audit`.

---

## 4. Git / environment notes

- Windows + PowerShell; use `.\.venv\Scripts\python.exe` (venv is `.venv/`).
- Git prints LF→CRLF warnings on Windows; harmless.
- `data/` is git-ignored; it contains 3 existing project DBs (used by `dr doctor`).
- If `git status` is not clean, check for CRLF-only changes before committing.
- Pushed to `origin/main`; latest commit is `a6022c5` and CI for `6b25f4f` is green.
- Docker CLI is not installed on this machine; compose was not run. A machine with Docker
  should run `docker compose up --build` before v0.3.0 is announced.

---

## 5. Next steps, in priority order

### P0 — finish the publishable release (1–2 days)

1. **CI + wheel** — ✅ CI green on `6b25f4f`; wheel built and installed in a clean venv.
   Re-check CI after any new commit (`gh run watch`).
2. **Docker smoke test** — `docker compose up --build` on a machine with Docker (Docker CLI
   was not installed on this machine); check `http://127.0.0.1:8765` and that `dr` reaches
   the host model endpoint.
3. **Real sample run + GIF** — run `run.small.yaml` against a real model, commit
   `examples/sample-run/` (`report.md`, `coverage.md`, `graph.svg`, `run_manifest.json`),
   record a 60s GIF, add screenshots to `docs/media/` and hero section to README.
4. **Fake model server + golden E2E test** — `tests/fixtures/model_server.py` with scripted
   responses and fault injection; run P0→P6 against a local fixture site in `<10s`. This is
   the biggest remaining testing gap.
5. **Curate `evals/benchmark.jsonl`** (10 questions minimum) and publish metrics in
   `docs/benchmarks.md` with hardware + exact command.

### P1 — "anyone can configure it" and architecture (2–4 days)

6. **Per-role provider abstraction** — `src/dr/providers/` with `ChatBackend` protocol,
   `capabilities()`, per-role `backend`/`model`, `api_key_env`; move schema/retry logic into
   backend. Keep old `run.yaml` working via migration.
7. **Prompts as files** — move prompt strings from `claims.py`, `verify.py`,
   `report/synth.py`, `p1_plan.py` into `prompts/<role>/<task>.md`; `prompts.dir` config;
   record prompt version in manifest; `dr prompts list|show`.
8. **Cross-page embedding batches + caching** — raise `EMBED_TOKEN_BUDGET` in
   `phases/p4_digest.py` (currently 1500), add embedding/prompt/fetch caches.
9. **`dr serve` API + webhooks** — reuse FastAPI app in `web.py`; add `POST /runs`,
    `GET /runs/{id}`, `GET /runs/{id}/report`; queue > 1 run in UI worker.
10. **Security tests** — SSRF (IPv6, metadata IP, DNS rebinding, redirect chains),
    size caps, prompt-injection corpus, secret redaction, path traversal.
11. **Docs site** — MkDocs Material, generated config page (already `docs/config.md`),
    quickstart, backends, architecture, troubleshooting/error codes.

### P2 — speed and reach (after P1)

12. Parallel embeddings; benchmark harness `scripts/bench.py` + `dr bench` baseline.
13. Parallel P4/P5/P6 behind a `concurrent` capability (vLLM/TGI), with deterministic IDs;
    reservations already exist.
14. Report templates (executive, due-diligence, lit review), citation styles, `dr ask`,
    local corpus ingestion (`dr ingest`), RSS/arXiv connectors.
15. UI: settings editor, run comparison, live SSE log, claim filters, interactive graph.
16. Packaging: PyPI trusted publisher, GHCR image, `CITATION.cff`, launch posts.

### P3 — deferred

- Multi-user UI, Postgres, Kubernetes, fine-tuned models, mobile, cloud hosting.
- Portfolio site copy fix: `abhishekyadav.app` still says "35 unit tests" for `dr`
  (actual: 134 passed, 2 skipped). Fix in the `portfolio` project.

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
- Verified after pushing: GitHub Actions CI green for `6b25f4f` (all 5 jobs), wheel built
  and installed in a clean venv, `dr --help` and bundled web assets confirmed.
- Not done: real-model run, GIF/sample artifacts, Docker build check (Docker not installed),
  fake model server, mypy/ruff full cleanup, PyPI publish, docs site, provider per-role
  abstraction, prompt files, caches. See `MODULES.md` for the full list.

---

## 7. Context-cut quick facts

- Config defaults live in `src/dr/config.py`; generated docs must be refreshed with
  `python scripts/gen_config_docs.py` whenever fields/descriptions change
  (`tests/test_config_docs.py` enforces it).
- `Store.conn` is a **property** returning a thread-local connection — never reuse a
  connection across threads manually.
- When adding a model call, go through `LLM.chat()` so budget reservation + release +
  ledgering happen automatically; never call `Gate.check_llm()` without releasing.
- Search worker threads only call `ctx.search.search()`; all store/rerank work stays in
  the main thread to preserve deterministic page IDs and ranks.
- `run.small.yaml` = 8 min / 12 pages / 400k tokens / 3 sections. `run.yaml` = 45 min /
  80 pages / 1.5M tokens. `run.docker.yaml` targets `host.docker.internal:1234/v1` and
  `searxng:8080`.
- CI runs ruff only with `--select E9,F63,F7,F82`; full ruff/mypy are not gating yet.
