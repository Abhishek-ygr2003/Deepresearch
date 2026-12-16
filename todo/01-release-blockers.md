# P0 — v0.3.0 Release Blockers (Done) & v0.3.1 Critical Fixes

---

## Part 1 — v0.3.0 Release Blockers (DONE)

- [x] **1. Commit and publish the real state** — Committed and pushed to `main` (294 tests, web UI, verifier, synthesis, exports, evals).
- [x] **2. License** — MIT `LICENSE`, `pyproject.toml`, README badge.
- [x] **3. CI** — `.github/workflows/{ci,release}.yml` (Linux/Windows matrix, ruff, mypy, pytest ≥ 80%, docs build, package build, docker smoke test).
- [x] **4. Packaging correctness** — Published `dr-research==0.3.0` to PyPI via trusted publishing; `py.typed` and `web/` assets bundled.
- [x] **5. Docker** — `Dockerfile`, `docker-compose.yml` (with SearXNG), `run.docker.yaml`, `.dockerignore`, CI `docker` job green.
- [x] **6. Demo artifact** — `examples/sample-run/`, `docs/media/demo.gif`, 5 dashboard screenshots.
- [x] **7. Truthful docs** — README/docs updated; real 10-case benchmark published in `docs/benchmarks.md`.
- [x] **8. Security baseline** — `SECURITY.md`, `bandit` + `pip-audit` clean, SSRF guard on fetch, key redaction, untrusted-data prompts.

---

## Part 2 — v0.3.1 P0 Rough Edges, Bugs & Hardcoded Footguns (DONE)

These were discovered by direct code audit of v0.3.0 and were fixed before adding iterative search or multi-user architecture. All seven items shipped in v0.3.1 (2026-12-16) with regression tests; the benchmark nDCG values were recalculated on the stored run artifacts (mean 0.81 → 0.72, all other metrics unchanged).

### 1. Remove hardcoded `"India"` query injection (`src/dr/phases/p1_plan.py`) — DONE (v0.3.1)
- **Problem:** `_area_queries()` at `p1_plan.py:49` hardcodes `second = " ".join(words[:6] + ["India", "official", "data"])`. Any non-India research brief whose planner triggers fallback gets silently biased toward India.
- **Do:** Replace hardcoded `"India"` with neutral authoritative suffixes (e.g. `["report", "statistics", "analysis"]`) or scope terms parsed via `brief.parse_brief(question).scope`.
- **Acceptance:** Unit test in `tests/test_plan.py` asserts `_area_queries("European grid storage")` never injects `"India"`. (S)

### 2. Fix stale `"deepresearch"` PyPI package names & uvicorn hint (`src/dr/doctor.py`, `src/dr/cli.py`) — DONE (v0.3.1)
- **Problem:** `doctor.py:120,127,134` and `cli.py:443` tell users `pip install "deepresearch[exports]"` / `"deepresearch[rerank]"`, which installs the wrong third-party PyPI package (`dr-research` is the published package). `cli.py:331,546` tells users to `pip install uvicorn` even though `uvicorn` is a core dependency.
- **Do:** Update all install hints to `dr-research` (`pip install "dr-research[exports]"`, `"dr-research[rerank]"`).
- **Acceptance:** `rg -n "pip install.*deepresearch" src/` returns 0 matches; `tests/test_doctor.py` asserts `dr-research`. (S)

### 3. Fix CLI `Store` connection leaks & `--to` / `--data-dir` bugs (`src/dr/cli.py`) — DONE (v0.3.1)
- **Problem:**
  1. `cmd_research`, `cmd_resume`, `cmd_status`, `cmd_inspect`, `cmd_stop`, `cmd_promote`, and `cmd_projects` open `Store(paths.db)` without `try...finally: store.close()`. On Windows this leaks SQLite handles and WAL files.
  2. `cmd_promote` defines `--to` (`default="library"` at line 611) and ignores `args.to`, hardcoding `library_paths(args.data_dir)` at line 242.
  3. `main()` at line 699 hardcodes `args.data_dir = args.data_dir or "data"` for `status`/`resume`/`inspect`/`stop`/`projects`/`evaluate`/`export`, ignoring `paths.data_dir` if configured in `run.yaml`.
- **Do:** Wrap every `Store(...)` in `contextlib.closing` or `try...finally: store.close()`; pass `slugify(args.to)` to `project_paths(args.data_dir, ...)` when `--to != "library"`; honor `paths.data_dir` from `run.yaml` if present when `--data-dir` is omitted.
- **Acceptance:** Tests for `promote --to custom_lib`, `--data-dir` from `run.yaml`, and zero unclosed SQLite connections on Windows. (S)

### 4. Fix `nDCG > 1.0` math bug (`src/dr/evaluate.py`) — DONE (v0.3.1)
- **Problem:** `evaluate.py:108-126` counts *multiple* pages from the same expected domain in `relevant_ranks` while `ideal` caps at `len(expected_sources)`, producing impossible nDCG scores like `1.50` (`who-malaria-2023`) and `1.43` (`who-obesity-2024`) in `docs/benchmarks.md`.
- **Do:** Deduplicate `ranked_sources` by normalized expected domain (keeping best rank per expected domain) OR compute `ideal` over `len(relevant_ranks)` so `0.0 ≤ nDCG ≤ 1.0` strictly.
- **Acceptance:** Property + unit test in `tests/test_evaluate.py` verifies `0.0 <= nDCG <= 1.0` even when 5 URLs match 1 expected domain. (S)

### 5. Fix constant `0.6` claim confidence & noisy `mark_contested()` (`src/dr/claims.py`, `src/dr/clean/triples.py`) — DONE (v0.3.1)
- **Problem:**
  1. `claims.py:331` inserts every claim with hardcoded `confidence = 0.6`. As a result, `synth.py:233` sorting by `(-confidence, id)` degenerates to raw insertion order (`id`).
  2. `mark_contested()` (`claims.py:386-403`) compares `normalize_text(subject), normalize_text(predicate)` and `normalize_text(object)` **without** stripping leading articles (`a`/`an`/`the`) on `object` and without checking distinct domains. In `examples/sample-run/report.md`, `"Factorial — launched | a 40Ah all-solid-state battery"` and `"Factorial — launched | 40Ah all-solid-state battery"` from the same page were flagged as "contested."
- **Do:**
  - Normalize articles on both `subject` and `object` in `clean/triples.py` and in `mark_contested()`.
  - Only flag `contested = 1` when claims have meaningfully distinct normalized objects (ignoring punctuation/articles/unit formatting variants like `Mn` vs `million`, or ideally confirmed across distinct domains/sources).
  - Compute initial claim confidence dynamically from source tier (`tier=1 → 0.85`, `tier=2 → 0.75`, `tier=3 → 0.60`, `tier=4 → 0.45`) and verifier verdict (`supported` boost vs `partial` penalty).
- **Acceptance:** Regression test with the `Factorial 40Ah` pair proves `contested == 0`; tier-1 claims sort ahead of tier-3 claims in synthesis. (M)

### 6. Fix `web.py` hardcoded version, `"lm_studio"` health key, and webhook SSRF (`src/dr/web.py`) — DONE (v0.3.1)
- **Problem:**
  1. `web.py:91` hardcodes `version="0.3.0"` instead of `__version__`.
  2. `web.py:180,183` returns `"lm_studio": model_info` even when the backend is `ollama`/`vllm`/`openai`/`openrouter`.
  3. `notify_webhooks()` (`web.py:60-74`) calls `httpx.post(url, ...)` without checking the SSRF guard (`clean/extract.py` validates public DNS/IPs and redirects; webhooks do not).
- **Do:** Use `version=__version__`; return `"endpoint": model_info` (keeping `"lm_studio"` as deprecated alias until v0.5); reuse a shared public-IP/redirect SSRF validator for webhooks (controlled by `webhooks.allow_private: false` default for enterprise safety, `true` opt-in for local Docker receivers).
- **Acceptance:** `test_serve.py` verifies SSRF-blocked webhook (`http://169.254.169.254/...`, `http://127.0.0.1:...` when `allow_private=false`) is rejected before any TCP connection. (S)

### 7. Replace developer-specific default model IDs (`src/dr/config.py`) — DONE (v0.3.1)
- **Problem:** `ModelsCfg` (`config.py:136-151`) defaults to `"groot-19b-a3b-261023"`, `"mistralai/ministral-3-14b-reasoning"`, `"swift-1.5-qwen3.8-27b-gsq-rco"`, which exist only on the original author's LM Studio box.
- **Do:** Keep safe, widely recognized neutral defaults or require explicit model config (`dr init` / `run.yaml`), and improve `dr doctor` / `dr research` to fail fast with an actionable `dr models` hint when a configured model ID is missing from `/v1/models`.
- **Acceptance:** Clean `dr doctor` without a `run.yaml` warns clearly instead of probing developer-only model strings. (S)
