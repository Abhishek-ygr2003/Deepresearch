# Agent Guide

## Project

`dr` (`dr-research` on PyPI) is a Python 3.11+ local-first research CLI and web UI. Its
P0-P6 pipeline searches and fetches sources, extracts and verifies quote-backed claims,
then assembles cited reports. SQLite stores project/run state and the audit ledger; LanceDB
stores vectors. Local mode must stay usable without Postgres, Redis, or Kubernetes.

The current release is v0.4.0. The published 20-case benchmark and separate 5-case holdout
were scored on frozen commit `3ed6cee` with `run.bench.yaml` on 2026-12-18 (LM Studio/Groot,
125K context, DuckDuckGo, isolated projects). Benchmark means: source recall 0.875, P@5
0.226, MRR 0.676, nDCG 0.702, claim recall 0.300, claim precision 0.016, claim F1 0.030,
quote integrity 0.950, 32.2 verified claims/run. Nineteen cases finished `done`;
`unep-plastic-waste` hit the 15-minute wall-clock cap during P4 with 0 verified claims,
which accounts for the 0.950 mean quote integrity (all 19 runs with verified claims scored
1.00). The gap follow-up pass did not execute in these runs because every completed case
met its single-subquestion coverage threshold on pass 1. Holdout means: source recall 0.500,
nDCG 0.449, claim recall 0.100, quote integrity 1.000, 30.8 verified claims/run. The
historical 10-case v0.3.0 diagnostic baseline (re-scored in v0.3.1 for nDCG) was 0.80
source recall, 0.72 nDCG, and 0.20 claim recall with a different model/config; do not treat
the two as a like-for-like improvement or claim a metric improvement unless stored artifacts
are re-scored with the current evaluator. These are small diagnostic sets, not broad proof
of research quality; never tune against the holdout.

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
