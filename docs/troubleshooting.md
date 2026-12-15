# Troubleshooting and FAQ

## `dr doctor` / `dr models` says the model endpoint is not reachable

- Start LM Studio, Ollama, vLLM, or your server and confirm its port.
- Check `models.base_url` in `run.yaml`:
  - LM Studio: `http://127.0.0.1:1234/v1`
  - Ollama: `http://127.0.0.1:11434/v1`
  - vLLM: `http://127.0.0.1:8000/v1`
  - OpenRouter: `https://openrouter.ai/api/v1`
- `dr doctor --offline` skips network probes when you only want local checks.
- Inside Docker the host is `http://host.docker.internal:1234/v1` (see
  `run.docker.yaml`).

## A role model is reported missing

Load the model in your backend or update the role mapping. `dr models -c
run.yaml` lists the IDs the endpoint advertises. LM Studio can also load models
on demand.

For per-role overrides, note that an override binds to the role's model ID; two
roles sharing one model ID cannot use different endpoints. Give them distinct
IDs.

## The server rejects `response_format` (HTTP 400 with json_schema)

`dr` already retries once without `response_format` and passes the schema as a
system instruction. To skip the rejected attempt entirely, set
`models.json_schema: false` (or per-role `json_schema: false`).

## An API key is not being sent

- Set `api_key_env` to the *name* of an environment variable, not the key.
- Export it in the same shell before starting `dr` or the server.
- The key is sent as `Authorization: Bearer <key>`; keys never belong in YAML.
- If an error response reflects the key, `dr` replaces it with `[redacted]`.

## The run stopped early with `budget_stopped`

Wall-clock, page, or token caps are hard limits. The run still writes
`report.md` and `coverage.md` from the evidence collected. Resume later with
`dr resume <run_id>`; if resuming an unfinished corpus, the clock is reset so the
resume can make progress. Check `dr status` for the budget snapshot.

## Embedding errors in P4

Each embed batch is up to about 6,000 tokens across pages. If the server rejects
batches, reduce chunk count or check the model's per-input limit. Failed batches
are logged and skipped; chunks without vectors are not stored.

## Cache questions

- `cache.enabled` defaults to `true`. Identical chat/embedding requests reuse
  SQLite rows.
- `dr research --no-cache` disables the cache for one run.
- `dr status` prints cache entry counts when present.
- Failed and truncated chat responses are not cached.

## Migration and schema questions

`dr migrate -c run.yaml` validates the config and upgrades every project DB to
schema v2 (`PRAGMA user_version`). It is idempotent and prints `from -> to`
versions and migration steps. It also creates cache tables for older databases.

## PDF/DOCX/PPTX export says the extra is missing

```powershell
pip install -e ".[exports]"
```

Markdown export (`--format md`) works without extras.

## Why is there no `docx`/`reportlab` test coverage in my environment?

Those two tests skip when the optional export packages are not installed; CI
and the test suite otherwise run model-free and network-free.

## Where is my data?

Each project lives under `data/projects/<slug>/`:

- `db.sqlite` - state, ledger, caches
- `raw/`, `clean/` - fetched content and extracted text
- `lancedb/` - vectors
- `out/<run_id>/` - report, coverage, graphs, manifest

Use `dr projects` to list projects with counts.
