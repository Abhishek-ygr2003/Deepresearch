# dr — Local Deep-Research Engine

A local-first deep-research pipeline driven by [LM Studio](https://lmstudio.ai) models.
You give it a question; it plans sub-questions, searches the web (SearXNG or DuckDuckGo),
fetches and **cleans/deduplicates** sources, chunks them into a LanceDB vector store,
extracts cited claims with role-specialised local models — all under **hard budget
gates** (wall-clock, pages, tokens) with every call written to a SQLite ledger.

No external LLM APIs. Search runs against a local SearXNG instance by default.

## How it works

```
run.yaml ──▶ P0 intake ──▶ P1 plan ──▶ P2 find ──▶ P3 fetch ──▶ P4 digest ──▶ report
                │            │           │            │             │            │
           question +   sub-questions  SearXNG/DDG  fetch +     chunk →      coverage.md
           budget cfg   + queries      results      clean/dedup  LanceDB     claims graph
                                                              extract     (graph.graphml/svg)
                              └──── BudgetGate checked at every phase boundary ────┘
                                    (caps: minutes · pages · tokens · depth)
                                    every LLM/fetch call → SQLite ledger
```

| Stage | What happens |
|---|---|
| **P0 Intake** | Load + validate `run.yaml` (pydantic), create the run in SQLite |
| **P1 Plan** | Planner model decomposes the question into sub-questions + search queries |
| **P2 Find** | Search backend (`auto` → SearXNG if up, else DuckDuckGo) returns candidates; URL canonicalisation + source-tier filtering |
| **P3 Fetch** | Pages fetched concurrently, trafilatura-extracted, deduplicated (SHA + 64-bit SimHash near-dup), paywall/blocked detection |
| **P4 Digest** | Text chunked (~700 tokens, 80 overlap), embedded into LanceDB, claims extracted with citations |
| **Report** | Coverage report (`coverage.md`), claims/knowledge graph (`graph.graphml`, `graph.svg`), `run_manifest.json` with full budget accounting |

Quality controls worth stealing: source tiers (primary `.edu`/`.gov` → reputable →
general → UGC), canonical-URL + SimHash dedup, near-duplicate ratios, citation-required
claims, and a budget gate that *estimates before dispatch* and refuses over-cap calls
instead of failing mid-run.

## Quick start

Requirements: Python ≥ 3.11, [LM Studio](https://lmstudio.ai) running locally, Docker
(optional, for SearXNG).

```powershell
# 1. Install
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -e .

# 2. (Optional) local search backend
docker compose up -d            # SearXNG on http://127.0.0.1:8080

# 3. Point run.yaml at the models you have installed in LM Studio
#    (roles: planner / extractor / writer / verifier / embedder)

# 4. Smoke-test the model roles (one structured call each, fully ledgered)
python scripts/smoke.py

# 5. Run a research project
dr research -c run.yaml
dr status                       # budget snapshot: ratio, level, pages, tokens
dr inspect <run_id> --claims    # --pages | --chunks | --ledger also available
```

CLI: `dr research · resume · status · inspect · stop · promote · projects`
(overrides follow `dr research -c run.yaml --set budget.max_pages=40`, etc.)

## Configuration (`run.yaml`)

Everything is one YAML file — deliverable shape, **budget caps** (45 min / 80 pages /
1.5M tokens by default; first cap hit stops the run but still emits output), concurrency
(fetches overlap, inference stays serial on a small box), quality thresholds
(minimum source tier, min. extract length, citation requirement), model roles, and
search backend.

## Layout

```
src/dr/
  cli.py        commands: research / resume / status / inspect / stop / promote
  budget.py     BudgetGate — estimates, refuses over-cap calls, levels 0–3
  config.py     run.yaml schemas + typed CLI overrides
  store.py      SQLite state: runs, pages, chunks, ledger, claims, graph
  vstore.py     LanceDB vector store
  llm.py        LM Studio client (structured calls, embeddings, ledgering)
  clean/        URL canonicalisation & source tiers · SimHash dedup · chunking
  phases/       p0 intake · p1 plan · p2 find · p3 fetch · p4 digest
  report/       coverage reporting
  tools/        search / fetch / recall
data/projects/<slug>/   db.sqlite · raw/ · clean/ · lancedb/ · out/   (git-ignored)
```

## Tests

```powershell
pip install -e ".[test]"
python -m pytest -q
```

The starter suite (35 tests) covers the pure, model-free core: URL canonicalisation and
source tiers, SimHash near-duplicate detection, chunking invariants, budget-gate
thresholds/refusals, and config loading/overrides. Run a full pipeline end-to-end with
LM Studio models via `scripts/smoke.py` + `dr research`.

## Notes

- **Local-first by design:** all inference is LM Studio (OpenAI-compatible API at
  `127.0.0.1:1234`); nothing leaves the machine except web fetches/search queries.
- Run artifacts (`data/`) are deliberately git-ignored — publish the code, keep your
  corpus private.
- Model IDs in `run.yaml` are whatever you have installed; edit the role → model mapping
  to match your LM Studio library.
