# Architecture

## Pipeline

```
P0 intake -> P1 plan -> [P2 find -> P3 fetch -> P4 digest -> P5 verify -> P5b gap analysis]
           (bounded pass loop, gap.max_passes) -> P6 synthesize -> report
```

| Phase | What happens |
|---|---|
| P0 Intake | Load and validate `run.yaml` (pydantic, strict), create the run in SQLite. |
| P1 Plan | Planner model decomposes the question into sub-questions and search queries. |
| P2 Find | Queries run concurrently (`concurrency.searches`) with deterministic result assembly; canonicalisation, tier filtering, `quality.domain_deny`. |
| P3 Fetch | Concurrent fetches (`concurrency.fetches`), trafilatura HTML or pypdf PDF extraction, SHA + SimHash dedup, paywall/block detection, SSRF checks. |
| P4 Digest | Chunk (~700 tokens, 80 overlap), embed in cross-page batches (6,000-token request budget) into LanceDB, chunk-level semantic dedup, claim extraction from relevance-ranked chunks. |
| P5 Verify | Verifier judges each claim against its own chunk; code writes the verdict. |
| P5b Gaps | Deterministic per-subquestion verified-claim coverage; unresolved gaps trigger targeted planner follow-up queries and one bounded incremental pass while budget/pass/page/duplicate limits permit. Follow-up queries and claims carry pass/subquestion provenance. |
| P6 Synthesize | Supported claims assigned to sections by embedding similarity; writer cites only given claim IDs; code builds outline, conflicting-value prose, contested table, subquestion coverage gaps, rejected appendix, and sources. |
| Report | `report.md`, `coverage.md`, `graph.graphml`, `graph.svg`, `run_manifest.json`. |

The model proposes; code owns truth. Every quote is checked against its stored
chunk, every citation ID is validated, and every model/fetch call is written to
the SQLite ledger.

## Budget gate

`Gate` checks wall-clock, page, and token caps before dispatch. Token checks
insert an atomic reservation (`BEGIN IMMEDIATE`) so concurrent calls cannot
overspend, and reservations are released in `finally` on success or failure.
Hard caps stop model work but still emit a deterministic report from the
evidence collected so far.

## Storage and migrations

Each project owns one SQLite database under `data/projects/<slug>/db.sqlite`
with thread-local connections, WAL, `busy_timeout=5000`, and foreign keys.

Schema changes are versioned with `PRAGMA user_version` (`SCHEMA_VERSION = 3`).
Opening a database runs idempotent migrations for legacy columns/indexes and
creates the cache tables. `dr migrate` validates the config, opens every project
database, reports `from -> to` versions and steps, and is safe to re-run.

```powershell
dr migrate -c run.yaml --json
```

Saved run configs are migrated on resume by `migrate_persisted_config` (removed
legacy keys are dropped with a warning; flat and mapping-shaped model roles both
validate).

## Caching

`Store` keeps two SQLite caches:

- `llm_cache` - chat responses keyed by a SHA-256 over backend base URL, backend
  name, and the full request payload (model, messages, schema, sampling settings).
  Truncated (`finish_reason=length`) and failed responses are not cached.
- `embedding_cache` - vectors keyed by `(model, sha256(text))`. Identical texts
  are reused and only missing texts are sent to the server.

`cache.enabled` defaults to `true`; `dr research --no-cache` disables it for one
run. `run_manifest.json` records cache hit/miss counters, `dr status` prints
cache entry counts, and `dr doctor`/fresh stores report zero. Caching is
best-effort: write failures never fail a run.

## Provider layer

`LLM` in `src/dr/llm.py` is a facade over one or more resolved backends. It keeps
the stable API used by phases: retry policy (`TRANSIENT_DELAYS_S`, 5xx/429
backoff), `retry_on_length`, strict structured output parsing, truncated-array
salvage, telemetry spans, budget reservations, and error scrubbing. Transport,
schema fallback, embeddings, discovery, and capabilities live in
`src/dr/providers/`.

Per-role resolution maps a role or model ID to a backend spec
(`backend`, `base_url`, `api_key_env`, `json_schema`). The same model ID used by
two roles shares one endpoint; use distinct model IDs for per-role endpoints.

## Concurrency

- Parallel search and fetch are enabled and preserve deterministic ordering.
- LLM stages (claims, verification, synthesis) are serialised today; atomic
  reservation support is already in place for future concurrent backends.

## Reports

`report.md` contains only claims that passed code quote checks and verifier
support, with citation IDs resolved to stored sources. Conflicting verified
values from distinct domains are attributed in prose; unresolved subquestions
are reported as coverage gaps rather than filled with unsupported claims.
`coverage.md` explains dropped sources, phase outcomes, passes, and per-subquestion
coverage. `run_manifest.json` includes model config (no secrets), prompt hashes,
cache counters, budget totals, counts, passes, gap coverage, and sub-questions.
