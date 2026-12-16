# Handoff — Resume Here

**Stop point:** 2026-12-16, after provider/prompts/cache/migrations/serve work, the docs site,
and the golden-E2E fixture CI fix.
**Branch:** `main` · **Remote:** `origin` → `https://github.com/Abhishek-ygr2003/Deepresearch.git`
**Commits added across the release push (oldest → newest):**
- `c0bc52c` `chore: add release scaffolding (MIT license, CI matrix, Docker, community docs)`
- `e18db11` `feat: parallel-safe core, provider config, doctor/init/models/export, full pipeline`
- `769ded5` `docs: add module tracker and handoff guide`
- `6b25f4f`, `a6022c5`, `7088e4a` — handoff/verification notes
- `5cb6eee` `test: add fake model server, golden E2E and security suite; harden prompts/secrets`
- `afb9a02` `feat: provider abstraction, prompt files, SQLite caches, schema migrations, API-only serve`
- `63041ed` `docs: add MkDocs Material site and refresh README/CHANGELOG`
- plus two commits from this handoff pass: the E2E fixture fix and the refreshed `todo/`
  docs (run `git log --oneline -4` for exact hashes).

Before this push the repo had a single commit (`6fc5e6b`, 2026-12-10) and 49 uncommitted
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
  `mkdocs build --strict`. README/CHANGELOG refreshed (253 tests, new commands/config).

**Golden-E2E CI fix (this handoff pass)**
- `.gitignore` used an unanchored `site/` rule, which silently ignored
  `tests/fixtures/site/`. Those fixture pages were never committed, so the golden E2E
  passed locally but failed on GitHub Windows (`fetched == 0`). Anchored the rules to
  `/site/` and `/docs/site/`, committed `tests/fixtures/site/*`, and added
  `.gitattributes` (`*.pdf binary`) so the fixture PDF is byte-exact on checkout.

**Tests added:** `test_providers.py`, `test_prompts.py`, `test_cache.py`,
`test_migrations.py`, `test_serve.py`, `test_p4_digest.py`; `test_e2e.py` now asserts the
manifest `prompts` + `cache` sections.

---

## 3. Verification (run from `Deepresearch/`)

```powershell
.\.venv\Scripts\python.exe -m pytest -q
# expected: 253 passed, 2 skipped in ~18s (skips need docx/reportlab)

.\.venv\Scripts\python.exe -m ruff check src tests scripts --select E9,F63,F7,F82
# expected: All checks passed!

.\.venv\Scripts\python.exe -m bandit -r src
# expected: No issues identified

.\.venv\Scripts\python.exe -m pip_audit --progress-spinner off
# expected: No known vulnerabilities found (project itself not on PyPI yet)

$env:NO_MKDOCS_2_WARNING=1
.\.venv\Scripts\python.exe -m mkdocs build --strict
# expected: Documentation built ... (docs/ site/ ignored)

.\.venv\Scripts\dr.exe doctor --offline
# expected: 4 ok, 1 warning (exports extra not installed), 0 failures
```

Known baselines (not regressions):
- Full `ruff check src tests scripts` → ~51 style findings (pre-existing; mostly `UP017`,
  `UP037`, `B905`, import order).
- `mypy src/dr` → ~33 errors in 9 files (pre-existing; synth.py, datetime shadowing,
  web.py Literal, cli.py Optional narrowing).
- Dev tools live in `.venv`: `ruff 0.17.7`, `mypy`, `bandit`, `pip-audit`, `mkdocs-material`.

---

## 4. Git / environment notes

- Windows + PowerShell; use `.\.venv\Scripts\python.exe` (venv is `.venv/`).
- Git prints LF→CRLF warnings on Windows; harmless. `.gitattributes` marks PDFs binary.
- `data/` is git-ignored; it contains 3 existing project DBs (used by `dr doctor`).
  Never point tests at it — tests use `tmp_path`.
- Push with `$env:GIT_TERMINAL_PROMPT=0; git push`.
- Docker CLI is not installed on this machine; compose has never been run. A machine with
  Docker should run `docker compose up --build` before v0.3.0 is announced.
- CI for `6b25f4f` was green (all 5 jobs). CI run `49554750424` for `63041ed` failed only
  on `windows-latest / py3.12` because the fixture site was uncommitted; the fixture fix
  commit should turn it green. Verify with `gh run list` / `gh run watch`.

---

## 5. Next steps, in priority order

### P0 — finish the publishable release

1. **Confirm CI green** on the fixture-fix + handoff commits (`gh run list --limit 3`,
   `gh run watch <id> --exit-status`). If Windows still fails, reproduce from a fresh clone
   (`git clone` to `%TEMP%` and run the E2E test) rather than trusting the working tree.
2. **Docker smoke test** — `docker compose up --build` on a machine with Docker; check
   `http://127.0.0.1:8765` and that `dr` reaches the host model endpoint. (Docker CLI absent
   here.)
3. **Real sample run + GIF** — run `run.small.yaml` against a real model server, commit
   `examples/sample-run/` (`report.md`, `coverage.md`, `graph.svg`, `run_manifest.json`),
   record a 60s GIF, add screenshots to `docs/media/` and a hero section to README.
   (No LM Studio/Ollama/vLLM/SearXNG endpoint in this environment.)
4. **Curate `evals/benchmark.jsonl`** (≥10 questions) and publish metrics in
   `docs/benchmarks.md` with hardware + exact command. Do not fabricate numbers.
5. **PyPI trusted publisher** — configure the `release` environment, then tag `v0.3.0`.

### P1 — "anyone can configure it" and architecture

6. ✅ Per-role provider abstraction (see `MODULES.md` M5 for what remains).
7. ✅ Prompts as files (`MODULES.md` M6).
8. ✅ Cross-page embedding batches + caches (`M7`).
9. ✅ `dr serve` API-only + webhooks (`M9`/`M10`).
10. ✅ Security suite (`M11`).
11. ✅ Docs site (`M12`).

### P2 — speed and reach

12. Parallel embeddings; benchmark harness `scripts/bench.py` + `dr bench` baseline.
13. Parallel P4/P5/P6 behind a `concurrent` capability (vLLM/TGI), deterministic IDs;
    reservations already exist.
14. Report templates (executive, due-diligence, lit review), citation styles, `dr ask`,
    local corpus ingestion (`dr ingest`), RSS/arXiv connectors.
15. UI: settings editor, run comparison, live SSE log, claim filters, interactive graph.
16. Packaging: GHCR image, `CITATION.cff`, launch posts.

### P3 — deferred

- Multi-user UI, Postgres, Kubernetes, fine-tuned models, mobile, cloud hosting.
- Portfolio site copy fix: `abhishekyadav.app` still says "35 unit tests" for `dr`
  (actual: 253 passed, 2 skipped). Fix in the `portfolio` project.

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
- Not done: Docker smoke test, real-model sample/GIF, curated benchmark, PyPI publish,
  full ruff/mypy cleanup, coverage ≥85%. See `MODULES.md`.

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
- CI gates ruff only with `--select E9,F63,F7,F82`; full ruff/mypy are not gating yet.
