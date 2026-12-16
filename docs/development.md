# Development

## Setup

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -e ".[test,dev]"
```

## Tests and checks

```powershell
python -m pytest -q --cov=dr --cov-report=term --cov-fail-under=80
python -m ruff check src tests scripts
python -m mypy src/dr
python -m bandit -r src
python -m pip_audit --progress-spinner off
python scripts/gen_config_docs.py   # regenerate docs/config.md after config changes
mkdocs build --strict               # docs site check (install mkdocs-material)
```

CI installs `".[test,dev,exports]"`, then gates on full ruff, `mypy src/dr`, and
`pytest --cov-fail-under=80` (current coverage is ~83%).

The suite is model-free and network-free. It uses a scripted in-process fake
model server (`tests/fixtures/model_server.py`) with deterministic embeddings and
fault injection, plus a golden end-to-end run over a local fixture site.

Highlights:

- `tests/test_e2e.py` - full pipeline, reports, manifest, ledger, resume no-op,
  prompt injection and secret non-leakage.
- `tests/test_security.py` - SSRF, path traversal, SQL injection, sanitizers,
  config validation, budget reservation release.
- `tests/test_providers.py` - flat/mapping config shapes, per-role routing over
  two fake servers, schema capability, registry, init presets.
- `tests/test_cache.py` - SQLite chat/embedding caches and disabled mode.
- `tests/test_migrations.py` - schema versioning, legacy migration, `dr migrate`.
- `tests/test_prompts.py` - prompt files, overrides, CLI, manifest identity.
- `tests/test_serve.py` - API-only server mode, webhooks, config validation.
- `tests/test_p4_digest.py` - cross-page embedding batches.
- `tests/test_recall.py`, `test_search.py`, `test_fetch_tool.py` - RRF fusion, DDG/SearXNG
  parsing, and content-addressed persistence.
- `tests/test_vstore.py`, `test_rerank.py`, `test_doctor.py` - LanceDB/FTS, cross-encoder
  fallbacks, and every doctor diagnostic.

## Generating the config reference

`docs/config.md` is generated from the pydantic models by
`scripts/gen_config_docs.py`. `tests/test_config_docs.py` fails if the committed
file drifts. Run the script after changing any config field or description.

## Project layout

```
src/dr/
  cli.py         commands and argument parsing
  config.py      strict pydantic config + persisted-config migration
  budget.py      budget gate and atomic reservations
  store.py       SQLite state, ledger, caches, schema migrations
  llm.py         LLM facade: retries, structured output, embeddings
  providers/     ChatBackend protocol, OpenAI-compatible backend, registry
  prompting.py   packaged prompt files + override loader
  prompts/       role/task Markdown prompt defaults
  doctor.py      setup diagnostics
  init_cmd.py    config presets and writer
  exports.py     PDF / DOCX / PPTX export
  clean/         URL canonicalisation, tiers, SimHash dedup, chunking
  phases/        p0..p6 phase functions
  report/        report synthesis, coverage, manifest, graph
  tools/         search, fetch, recall
  web.py, web/   FastAPI app and local dashboard
```
