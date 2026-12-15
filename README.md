# dr — Local Deep-Research Engine

Local, budgeted deep research that shows its receipts.

Give it a question. It plans sub-questions, searches the web (SearXNG or DuckDuckGo),
fetches and cleans sources, extracts **quote-backed claims**, has a second model verify
each claim against its own source chunk, and writes a cited report with a coverage report,
claim graph, **rejected-claims appendix**, and a full token/fetch ledger.

Runs against LM Studio, Ollama, vLLM, or any OpenAI-compatible endpoint. No cloud LLM API
is required.

## Why it is different

- **Budget gate before dispatch** — wall-clock, page, and token caps are checked before
  every model call, and concurrent calls reserve tokens atomically.
- **Quote-backed claims** — every claim carries a verbatim quote from its source chunk.
- **Verifier verdicts** — supported, partial, unsupported, or contradicted, written to
  SQLite by code, not by the model.
- **Rejected-claims appendix** — shows what the evidence did *not* support.
- **Full local ledger** — every model and fetch call is auditable in SQLite.
- **Coverage report** — explains why every dropped source was dropped.

## Pipeline

```
run.yaml ─▶ P0 intake ─▶ P1 plan ─▶ P2 find ─▶ P3 fetch ─▶ P4 digest ─▶ P5 verify ─▶ P6 synthesize ─▶ report
               │           │          │           │            │             │              │             │
          question +   subquestions  search    clean/dedup   chunks +      claim ↔       cited prose   report.md
          budget cfg   + queries    (parallel) public pages  claim cards   chunk verdicts  + appendices  + coverage
                                                                          └─ graph.graphml / graph.svg
                         └──────── BudgetGate + SQLite ledger cover model calls and fetches ────────┘
```

| Stage | What happens |
|---|---|
| **P0 Intake** | Load + validate `run.yaml` (pydantic), create the run in SQLite |
| **P1 Plan** | Planner model decomposes the question into sub-questions + search queries |
| **P2 Find** | Queries run concurrently (`concurrency.searches`); results are canonicalised, filtered by source tier and `quality.domain_deny`, then stored in deterministic order |
| **P3 Fetch** | Pages fetched concurrently, extracted with trafilatura (HTML) or pypdf (PDF), deduplicated by SHA + SimHash, paywall/blocked detection |
| **P4 Digest** | Text chunked (~700 tokens, 80 overlap), embedded into LanceDB, and claims extracted from relevance-ranked chunks; valid claims are salvaged from truncated replies |
| **P5 Verify** | Verifier judges each claim against its own chunk; code writes the status |
| **P6 Synthesize** | Supported claims are assigned to sections by embedding similarity; the writer may cite only claim IDs it was given; code builds the outline, contested table, rejected appendix, and sources |
| **Report** | `report.md`, `coverage.md`, `graph.graphml`, `graph.svg`, `run_manifest.json` |

Safety controls: source tiers (1 primary → 4 UGC) with a configurable ceiling, canonical
URL + SimHash dedup, verbatim quote checks, citation validation, and fetching that rejects
non-public destinations and rechecks every redirect.

## Quick start

Requirements: Python ≥ 3.11 and one OpenAI-compatible model backend.

```powershell
# 1. Install (editable, with test tools)
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -e ".[test,dev]"

# 2. Write a validated config for your backend
dr init --backend lmstudio --preset quick      # or: ollama, vllm, openai
# edit run.yaml if your model IDs differ

# 3. Check everything before spending tokens
dr doctor
dr models

# 4. (Optional) local search backend; without it dr falls back to DuckDuckGo
docker compose up -d searxng                   # SearXNG on http://127.0.0.1:8080

# 5. Run
dr research -c run.yaml
dr status                                      # budget snapshot: ratio, level, pages, tokens
dr inspect <run_id> --claims                   # --pages | --chunks | --ledger

# 6. Export or open the UI
dr export <run_id> --format pdf                # pdf | docx | pptx | md
dr ui -c run.yaml                              # http://127.0.0.1:8765
```

**Ollama example**

```powershell
dr init --backend ollama --model qwen3:14b --embedder nomic-embed-text --preset quick
dr doctor -c run.yaml
dr research -c run.yaml --question "How are solid-state batteries scaling in 2026?"
```

**Docker**

```powershell
docker compose up --build                      # dr UI + SearXNG; data in the dr-data volume
```

The container reaches a host model server at `http://host.docker.internal:1234/v1`
(see `run.docker.yaml`). On Linux the compose file adds `host-gateway`.

## Commands

```
dr init      write a validated run.yaml (backend, preset, model IDs)
dr doctor    check Python, data dir, endpoint, role models, search, optional deps, DBs
dr models    list endpoint model IDs and check each configured role
dr research  start a run (-c, --question, --project, --update, --set key=value)
dr resume    continue a run from its last checkpoint
dr status    run progress and budget
dr inspect   dump pages, chunks, claims, or ledger rows
dr export    export report.md as pdf, docx, pptx, or md
dr stop      ask a run to stop at the next checkpoint
dr promote   copy verified claims into the shared library
dr projects  list projects
dr evaluate  score a run against a reviewed JSONL benchmark
dr ui        loopback-only web dashboard
```

## Configuration

Everything is one YAML file. The full generated reference is in
[`docs/config.md`](docs/config.md); the test suite fails if it drifts from the models.
Unknown or removed options fail validation rather than being silently ignored.

Highlights:

- `budget` — `wall_clock_min`, `max_pages`, `max_tokens`, `max_subquestions`,
  `soft_stop_ratio`. The first hard cap stops model work but still emits a report.
- `concurrency` — `fetches` (default 3) and `searches` (default 4). Lower `searches` for
  rate-limited search backends.
- `quality` — `max_source_tier`, `min_extract_chars`, `min_claim_relevance`,
  `domain_deny`.
- `models` — per-role model IDs, `base_url`, `backend`, `api_key_env`,
  `context_window`, `temperature`, `request_timeout_s`, optional `reranker`.
- `search` — `backend` (`auto` → SearXNG if up, else DuckDuckGo), `searxng_url`,
  `results_per_query`, `timeout_s`.

API keys are read from the environment variable named by `models.api_key_env`; never put
keys in `run.yaml`.

`run.small.yaml` is the fast profile (8 minutes, 12 pages, 400k tokens, 3 sections).
`presets` via `dr init --preset quick|balanced|deep` adjust these for you.

## Evaluation

The deterministic evaluator scores a run against human-reviewed JSONL cases:

```powershell
Copy-Item evals\benchmark.template.jsonl evals\benchmark.jsonl
# Replace the example with reviewed questions, expected source domains, and atomic claims.
dr evaluate <run_id> --benchmark evals/benchmark.jsonl
```

It reports source recall, precision@k, MRR, nDCG, claim precision/recall/F1, and
quote-to-chunk integrity; results are saved beside the report as `evaluation.json`. The
repository ships a schema template, not fabricated labels.

## Tests

```powershell
pip install -e ".[test]"
python -m pytest -q
```

The suite is model-free and network-free: 134 passed, 2 skipped (optional export extras)
on Python 3.12. Tests cover pipeline behavior, concurrency and budget reservations,
retrieval metrics, safety boundaries, configuration, CLI commands, and the UI/API.

For real-model checks, run `python scripts/smoke.py` and `dr research`.

## Layout

```
src/dr/
  cli.py        commands: init/doctor/models/research/resume/status/inspect/export/...
  config.py     run.yaml schemas + typed CLI overrides
  budget.py     BudgetGate — atomic reservations, levels 0–3
  store.py      SQLite state: one connection per thread, WAL, busy timeout
  llm.py        OpenAI-compatible client (chat, structured JSON, embeddings)
  doctor.py     setup diagnostics
  init_cmd.py   config presets and writer
  exports.py    PDF / DOCX / PPTX export
  clean/        URL canonicalisation & tiers · SimHash dedup · chunking
  phases/       p0 intake · p1 plan · p2 find · p3 fetch · p4 digest · p5 verify · p6 sync
  report/       cited report + coverage reporting
  tools/        search / fetch / recall
  web.py, web/  loopback FastAPI UI
docs/config.md  generated configuration reference
data/projects/<slug>/   db.sqlite · raw/ · clean/ · lancedb/ · out/   (git-ignored)
```

## Web UI and observability

`dr ui -c run.yaml` starts a loopback-only dashboard for starting, stopping, and resuming
runs; viewing phase progress, budget use, sources, quote-backed claims, the cited report,
the knowledge graph, and the event timeline. Static assets are local; no external font or
analytics requests. Keep the host at `127.0.0.1` unless it is behind an authenticated,
trusted boundary.

`pip install -e ".[exports]"` enables PDF, DOCX, and PPTX downloads from the Report tab.
For exported traces, install `.[telemetry]` and set `OTEL_EXPORTER_OTLP_ENDPOINT`; no
telemetry is sent unless an endpoint is explicitly configured.

## Limitations

- **English-centric** — prompts and token estimates are tuned for English.
- **Inference is serialised by LM Studio** — `concurrency.llm` is not enabled in code yet;
  parallel LLM stages need a concurrent backend such as vLLM.
- **Single-user UI** — no auth; loopback by default.
- **Public sources only** — fetches reject private-network destinations; paywalled and
  bot-walled pages are recorded as rejected in coverage.
- **No live benchmark numbers yet** — the evaluator and template exist; a curated
  benchmark with published metrics is still to do.
- **Not professional advice** — verify important claims yourself.

## License

MIT — see [LICENSE](LICENSE). Contributing guide: [CONTRIBUTING.md](CONTRIBUTING.md).
Security policy: [SECURITY.md](SECURITY.md). Changelog: [CHANGELOG.md](CHANGELOG.md).
