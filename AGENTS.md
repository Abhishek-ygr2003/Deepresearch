# Agent Guide

## Project

`dr` (`dr-research` on PyPI) is a Python 3.11+ local-first research CLI and web UI. Its
P0-P6 pipeline searches and fetches sources, extracts and verifies quote-backed claims,
then assembles cited reports. SQLite stores project/run state and the audit ledger; LanceDB
stores vectors. Local mode must stay usable without Postgres, Redis, or Kubernetes.

The current release is v0.3.1. The published 10-case benchmark is a diagnostic baseline,
not proof of broad research quality: claim recall is 0.20. The nDCG evaluator defect
(repeated URLs from one expected domain counted separately) was fixed in v0.3.1 and the
published values recalculated on the stored artifacts (mean nDCG 0.72). Do not claim a
metric improvement unless the stored artifacts are re-scored with the current evaluator.

## Repository map

- `src/dr/cli.py`, `config.py`, `pipeline.py`, `store.py`, `budget.py`: CLI, strict config,
  pipeline orchestration, SQLite state, and budget gate.
- `src/dr/phases/`: P0-P6 phase implementations; inspect this before changing phase order
  or resume behavior.
- `src/dr/providers/`, `llm.py`: model-provider adapters and the shared LLM facade.
- `src/dr/tools/`, `src/dr/clean/`: search/fetch tools and URL, extraction, chunking, and
  source-cleaning logic.
- `src/dr/claims.py`, `verify.py`, `src/dr/report/`: claim extraction/verification and
  report synthesis.
- `src/dr/prompts/`: packaged role prompts. Prompt changes affect outputs and should be
  reflected in tests and run-manifest expectations.
- `src/dr/web.py`, `src/dr/web/`: FastAPI service and dashboard assets.
- `tests/`: focused unit/integration suites; `tests/fixtures/model_server.py` and
  `tests/fixtures/site/` support offline model and end-to-end tests.
- `evals/`, `scripts/`: reviewed benchmark data and benchmark runners/summarizers.
- `docs/`: user documentation and benchmark report.
- `todo/`: release blockers, architecture, roadmap, module status, and handoff. Read
  `todo/HANDOFF.md` and the relevant plan before roadmap work; do not scan every plan.
- `examples/sample-run/`: archived example output; do not treat it as a golden truth set.
- `run*.yaml`: example configurations. Tests should use temporary directories, not the
  repository's ignored `data/` directory.

## Working rules

1. Check `git status --short` before editing. Preserve all pre-existing work; never reset,
   discard, or overwrite unrelated/uncommitted changes.
2. Read the relevant plan and a small set of directly related source/tests. Use targeted
   search rather than reading the whole repository.
3. Roadmap audit items are hypotheses until confirmed in current code. Verify the exact
   behavior and call sites before implementing; keep fixes surgical.
4. Keep output deterministic, preserve local-first behavior, and use existing helpers and
   patterns. Update directly related docs and add focused regression tests.
5. Route every model call through `LLM.chat()` so budget reservation/release, retries,
   ledgering, and redaction remain centralized. Do not bypass `BudgetGate`.
6. `Store` connections are thread-local. Close stores on every exit path; never share a
   SQLite connection across threads.
7. Keep SSRF checks, size/time bounds, secret redaction, and prompt-injection defenses.
   Never add CAPTCHA/paywall/login bypass behavior or silently accept unsupported claims.
8. Do not commit or push unless explicitly asked. Report what changed, exact validation
   commands/results, and any unverified assumptions.

## Validation

Use the narrowest relevant tests first. Common project checks from the repository root:

```powershell
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe -m pytest -q --cov=dr --cov-report=term --cov-fail-under=80
.\.venv\Scripts\python.exe -m ruff check src tests scripts
.\.venv\Scripts\python.exe -m mypy src/dr
$env:NO_MKDOCS_2_WARNING = '1'
.\.venv\Scripts\python.exe -m mkdocs build --strict
```

The full suite is model-free; do not require live search/model APIs for normal tests. CI
also covers package building and Docker smoke checks.
