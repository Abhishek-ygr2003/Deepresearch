# DeepResearch (dr)

Local, budgeted deep research that shows its receipts.

Give `dr` a question. It plans sub-questions, searches the web (SearXNG or
DuckDuckGo), fetches and cleans sources, extracts **quote-backed claims**, has a
second model verify each claim against its own source chunk, and writes a cited
report with a coverage report, claim graph, **rejected-claims appendix**, and a full
token/fetch ledger.

It runs against LM Studio, Ollama, vLLM, OpenRouter, or any OpenAI-compatible
endpoint. No cloud LLM API is required.

![The dr ui workspace: recent runs, a completed investigation, its cited report, claim
evidence, the claim graph, and the per-phase telemetry
table.](media/demo.gif)

## Why it is different

- **Budget gate before dispatch** - wall-clock, page, and token caps are checked
  before every model call, and concurrent calls reserve tokens atomically.
- **Quote-backed claims** - every claim carries a verbatim quote from its source
  chunk; a code check rejects quotes that are not in the chunk.
- **Verifier verdicts** - supported, partial, unsupported, or contradicted, written
  to SQLite by code, not by the model.
- **Rejected-claims appendix** - shows what the evidence did *not* support.
- **Full local ledger** - every model and fetch call is auditable in SQLite.
- **Coverage report** - explains why every dropped source was dropped.

## Quick links

- [Getting started](getting-started.md) - install, configure, run, export.
- [Models and backends](backends.md) - LM Studio, Ollama, vLLM, OpenRouter, and
  per-role endpoint overrides.
- [Prompts](prompts.md) - packaged prompt files, overrides, and manifest versions.
- [Configuration reference](config.md) - generated from the pydantic models.
- [HTTP API and webhooks](api.md) - `dr serve --api-only` for automation.
- [Security](security.md) - threat model and hardening.
- [Troubleshooting](troubleshooting.md) - common setup failures and FAQ.

## Current status (0.4.0)

v0.4.0 is a local beta release. Known gaps are documented honestly:

- [Benchmark results](benchmarks.md) come from a small curated set (20 reviewed
  cases plus a separate 5-case holdout) on one laptop configuration — a
  regression signal, not a model ranking. One benchmark case hit the 15-minute
  wall-clock cap and is reported as `budget_stopped`.
- Docker: image build, compose validation, and the `/api/health` probe run in CI;
  a local `docker compose up` against a host model endpoint is still untested on
  the maintainer's machine (no Docker there).
- Inference is serialised across claims/verification/synthesis; parallel search
  and fetch are enabled.
- The web UI is single-user and unauthenticated; keep it on loopback.
