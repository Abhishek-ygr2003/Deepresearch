# P1 — UX and Customization

Goal: a stranger can go from zero to a cited report without reading source code, and a power
user can tune every meaningful knob without forking.

---

## 1. New commands

| Command | Purpose | Size |
|---|---|---|
| `dr init` | Interactive wizard: backend, model IDs, search, budget, writes `run.yaml` | M |
| `dr doctor` | Check Python, deps, endpoint, model IDs, context, SearXNG, disk, ports | M |
| `dr models` | List models from the endpoint; probe chat/embed/json_schema | S |
| `dr serve` | Run the API without the UI (for automation) | M |
| `dr export <run> --pdf|docx|pptx|md` | One-shot export from CLI | S |
| `dr ask <run> "question"` | Query an existing corpus (RAG only, no new fetch) | M |
| `dr diff <runA> <runB>` | Compare claims, sources, coverage | M |
| `dr clean` | Prune raw/clean files not referenced by any run | S |
| `dr backup` / `dr restore` | Zip a project's DB + artifacts | S |
| `dr bench` | Reproducible performance harness | M |
| `dr migrate` | DB/config schema upgrades with a report | M |

**Acceptance:** `dr init` on a clean machine produces a config that `dr doctor` passes and
`dr research -c run.small.yaml` completes.

---

## 2. Configuration surface (what to add)

Keep strict validation (`extra="forbid"`), but expose the knobs users actually need.

### Providers and models

```yaml
models:
  base_url: http://127.0.0.1:1234/v1
  api_key_env: ""
  backend: openai            # openai | ollama | vllm
  planner:   { model: ..., backend: openai, temperature: 0.2, max_tokens: 900 }
  extractor: { model: ..., backend: openai }
  writer:    { model: ..., backend: openai, reasoning_effort: none }
  verifier:  { model: ..., backend: openai }
  embedder:  { model: ..., backend: openai, dimensions: 768 }
  reranker:  { model: "", device: cpu, batch: 32 }
  context_window: 65536
  request_timeout_s: 300
```

### Budget

```yaml
budget:
  wall_clock_min: 45
  max_pages: 80
  max_tokens: 1_500_000
  max_subquestions: 20
  soft_stop_ratio: 0.8
  max_cost_usd: 0            # 0 = no cap; uses a price table
  phases:                    # optional per-phase caps
    p4: { max_tokens: 600_000 }
    p6: { max_tokens: 300_000 }
  on_exhausted: report       # report | stop
```

### Quality

```yaml
quality:
  max_source_tier: 3
  min_source_tier: 1
  min_extract_chars: 800
  min_claim_relevance: 0.72
  max_claims_per_chunk: 5
  max_quote_words: 20
  require_primary_for: [statistic, date, legal]
  dedup:
    simhash_distance: 3
    semantic_threshold: 0.95
  domains:
    allow: []                # empty = all public
    deny: [pinterest.com, quora.com]
  date_range: { after: "", before: "" }
  language: en
```

### Search

```yaml
search:
  backend: auto              # auto | searxng | ddg | brave | tavily
  searxng_url: http://127.0.0.1:8080
  results_per_query: 8
  timeout_s: 20
  categories: [general, news]
  time_range: ""             # day | week | month | year
  region: ""
  safesearch: 1
  per_domain: 3
```

### Fetch

```yaml
fetch:
  user_agent: "dr/0.3 (+https://github.com/...)"
  max_html_mb: 4
  max_pdf_mb: 64
  pdf_max_pages: 80
  cache_ttl_h: 24
  per_domain: 2
  robots: false
  proxy: ""
```

### Report

```yaml
report:
  template: technical        # technical | executive | due_diligence | lit_review
  tone: neutral
  length_words: 1800
  citation_style: numeric    # numeric | author_year | footnote
  include:
    coverage: true
    contested: true
    rejected: true
    graph: true
    manifest: true
  exports: [md, pdf]
  language: en
```

### Prompts and plugins

```yaml
prompts:
  dir: prompts/              # override any built-in prompt by name
  version: 1
plugins:
  - dr_plugin_example
cache:
  enabled: true
  dir: data/.cache
telemetry:
  otlp_endpoint: ""
  sample_ratio: 1.0
ui:
  host: 127.0.0.1
  port: 8765
  auth_token_env: ""
```

**Acceptance:** every field appears in the generated config reference with type, default, and
effect. A test asserts `Config.model_json_schema()` matches `docs/config.md`.

---

## 3. Presets

- [ ] `presets/quick.yaml` (8 min / 12 pages)
- [ ] `presets/balanced.yaml` (45 min / 80 pages)
- [ ] `presets/deep.yaml` (2 h / 200 pages, verifier + contested emphasis)
- [ ] `presets/legal.yaml` (primary sources only, strict quotes, footnote citations)
- [ ] `presets/market.yaml` (news, recency, tier ≤ 2)
- [ ] `dr research --preset deep --question "..."` merges a preset with the base config.

**Acceptance:** presets validate against the schema and are covered by a smoke test.

---

## 4. Prompt customization

- [ ] Move prompt strings out of `claims.py`, `verify.py`, `report/synth.py`, `phases/p1_plan.py`
  into `prompts/<role>/<task>.md` with `{placeholders}`.
- [ ] Load order: built-in → `prompts.dir` → CLI override.
- [ ] Add `dr prompts list|show|diff` to inspect effective prompts.
- [ ] Version prompts and record the version in `run_manifest.json` (reproducibility).

**Acceptance:** changing `prompts/writer/section.md` changes the output without touching code.

---

## 5. Progress and observability

- [ ] Rich/TUI progress: phase, page count, tokens, ETA, current URL.
- [ ] `--quiet`, `--json` (newline-delimited events), `--log-file`.
- [ ] `dr status --watch` refreshes every 2s.
- [ ] UI: live SSE log stream, per-phase timing, budget burn-down chart.
- [ ] Every event already lands in SQLite (`store.add_event`) — surface it in a timeline view.

**Acceptance:** a run can be monitored from a second terminal without tailing logs.

---

## 6. UI improvements

- [ ] Settings editor that writes a validated `run.yaml` (no hand-editing).
- [ ] Run comparison view (two runs side by side).
- [ ] Claim explorer: filter by status, tier, source, contested; jump to quote.
- [ ] Interactive graph (click node → claims/sources).
- [ ] Benchmark dashboard: metrics per run, trend over time.
- [ ] Optional auth token for non-loopback binding (currently refused by design — keep it).
- [ ] Export buttons already exist behind the `exports` extra; show a clear install hint.

**Acceptance:** a non-technical user can start, monitor, and download a report without a
terminal.

---

## 7. Error messages

- [ ] One-line cause + one-line fix for every common failure:
  - endpoint down → "start LM Studio / set models.base_url"
  - model not found → list available IDs
  - context too small → current vs required, suggest `context_window`
  - SearXNG down → "falling back to DDG" (already happens; say it)
  - schema rejected → "backend lacks json_schema; using prompt fallback"
- [ ] Add an error code (`DR-E012`) to each, documented in `docs/errors.md`.

**Acceptance:** `dr doctor` reproduces and explains the top 10 GitHub issues.
