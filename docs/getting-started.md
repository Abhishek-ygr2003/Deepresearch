# Getting started

## Requirements

- Python 3.11 or newer.
- One OpenAI-compatible model endpoint: LM Studio, Ollama, vLLM, OpenRouter, or
  your own server.
- Optional: SearXNG for local search. Without it, `dr` falls back to DuckDuckGo
  HTML when `search.backend: auto`.

## Install

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -e ".[test,dev]"
```

For PDF/DOCX/PPTX export, add the `[exports]` extra. For the web UI and API,
`fastapi` and `uvicorn` are core dependencies.

## Configure

`dr init` writes a validated `run.yaml` with a flat, readable role mapping:

```powershell
dr init --backend lmstudio --preset quick      # lmstudio | ollama | vllm | openai | openrouter
# edit run.yaml if your model IDs differ from the defaults
```

Ollama has conventional defaults (`qwen3:14b` and `nomic-embed-text`):

```powershell
dr init --backend ollama --preset quick
```

OpenRouter and other hosted endpoints need an environment variable name, not an
inline key:

```powershell
$env:OPENROUTER_API_KEY = "sk-or-..."
dr init --backend openrouter --api-key-env OPENROUTER_API_KEY --model "openai/gpt-4o-mini"
```

## Verify before spending tokens

```powershell
dr doctor                 # Python, data dir, endpoint, roles, search, optional deps, DBs
dr doctor --offline       # skip network probes
dr models -c run.yaml     # list endpoint model IDs and check every role
```

## Run

```powershell
dr research -c run.yaml --question "How are solid-state batteries scaling in 2026?"
dr status
dr inspect <run_id> --claims     # --pages | --chunks | --ledger
```

A run always emits `report.md`, `coverage.md`, `graph.graphml`, `graph.svg`, and
`run_manifest.json` under `data/projects/<slug>/out/<run_id>/`, even when it stops
early on a budget cap.

## Export or inspect in the UI

```powershell
dr export <run_id> --format pdf        # pdf | docx | pptx | md
dr ui -c run.yaml                      # http://127.0.0.1:8765
dr serve -c run.yaml --api-only        # JSON API without mounting the dashboard
```

The dashboard shows the pipeline phases, budget use, the cited report, per-claim evidence
with the verifier's reason, the claim graph, the event timeline, and the evaluation tab.
The header chip names the backend that `run.yaml` points at, and the whole UI is served
from localhost only.

![Workspace, report, evidence, timeline, and graph views in dr ui](media/demo.gif)

The screenshots come from the run archived in
[`examples/sample-run/`](https://github.com/Abhishek-ygr2003/Deepresearch/tree/main/examples/sample-run):
Qwen3 8B on Ollama, DuckDuckGo search, 10 minutes, 5 sources.

## Commands

| Command | Purpose |
|---|---|
| `dr init` | Write a validated `run.yaml` (backend, preset, model IDs). |
| `dr doctor` | Check Python, data dir, endpoint, role models, search, optional deps, DBs. |
| `dr models` | List endpoint model IDs and check each configured role. |
| `dr research` | Start a run (`-c`, `--question`, `--project`, `--update`, `--no-cache`, `--set key=value`). |
| `dr resume` | Continue a run from its last checkpoint; `--set` overrides config for the resume. |
| `dr status` | Run progress, budget snapshot, token ledger, and cache stats. |
| `dr inspect` | Dump pages, chunks, claims, or ledger rows. |
| `dr export` | Export `report.md` as PDF, DOCX, PPTX, or Markdown. |
| `dr evaluate` | Score a run against a reviewed JSONL benchmark. |
| `dr migrate` | Validate the config and migrate every project DB to the current schema. |
| `dr prompts` | List, show, or export prompt files. |
| `dr ui` | Loopback web dashboard (API + UI). |
| `dr serve` | HTTP API for automation; `--api-only` skips the UI; supports webhooks. |

## Next steps

- [Models and backends](backends.md)
- [Configuration reference](config.md)
- [HTTP API and webhooks](api.md)
