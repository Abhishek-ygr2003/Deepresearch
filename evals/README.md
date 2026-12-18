# Research quality benchmark and holdout

The evaluator is deterministic and does not ask an LLM to grade its own output. Add one
reviewed JSON object per line to `benchmark.jsonl`:

```json
{"id":"battery-policy-001","question":"Exact question used for the run","expected_sources":["energy.gov"],"expected_claims":["A concise, human-verified atomic claim from the reference sources."]}
```

`expected_sources` accepts domains or URLs. `expected_claims` should be short, atomic
statements verified by a person against authoritative sources. Keep questions aligned with
actual stored run questions (or include an exact `run_id`). Give every case a stable,
unique `id`. Do not treat generated report text or unreviewed model output as ground truth.

Run `dr evaluate <run-id> --benchmark evals/benchmark.jsonl`. The evaluator reports source
recall, precision@k, MRR and nDCG using persisted search ranks; lexical claim precision,
recall and F1 against the labelled claims; and quote-to-chunk integrity. Exact ground-truth
quality depends on the review quality and topic coverage of the dataset.

## What ships here

- `benchmark.jsonl` — twenty maintainer-reviewed cases: the original ten (energy, climate,
  health, AI investment, semiconductors) plus ten v0.4 cases across energy, population,
  climate, health, environment, and international statistics. The ten expanded labels were
  reviewed against the cited authoritative publications on 2026-12-18; several claims were
  corrected or sharpened (electricity demand growth/consumption, renewables capacity and
  generation share, population peak, air-pollution year, plastic waste and aquatic leakage,
  OECD tax-to-GDP figures, and rabies transmission wording).
- `holdout.jsonl` — five separately held-out, reviewed cases (sea level, global warming,
  measles, hunger, oil demand) that are not used for tuning or prompt iteration and must be
  scored only when reporting final results. Two labels were clarified during the
  2026-12-18 review (measles case estimate wording and the 2030 oil-demand plateau).
- `benchmark.template.jsonl` — the schema, for adding your own cases.
- `scripts/run_benchmark.py` — runs every case with one config, then scores each run and
  writes `benchmark_runs.json`.
- `../docs/benchmarks.md` — the published numbers, hardware, exact command, and limitations.

**Release rule:** do not use new aggregate v0.4 metrics as a release claim until the
expanded benchmark and the holdout are both scored on the same frozen commit/config.
Both label sets are reviewed; live scoring is pending, so the only measured numbers
currently published remain the v0.3.0 ten-case baseline (re-scored in v0.3.1 with the
fixed nDCG evaluator). The v0.3 baseline used the archived `run.bench.yaml` at commit
`a551970` (Ollama/Qwen3 8B); the current `run.bench.yaml` is the frozen v0.4 config
(LM Studio/Groot 125K context, 12-page budget, one bounded follow-up pass).

Run the v0.4 benchmark and holdout with corpus isolation:

```powershell
.\.venv\Scripts\python.exe scripts\run_benchmark.py `
    --config run.bench.yaml --benchmark evals/benchmark.jsonl --isolate
.\.venv\Scripts\python.exe scripts\run_benchmark.py `
    --config run.bench.yaml --benchmark evals/holdout.jsonl --isolate
```

`--isolate` gives each case its own project (`<project>-<case-id>`) so pages, chunks, and
caches from another case cannot leak into its corpus. The holdout writes its own
`holdout_runs.json` index next to the file; keep it out of tuning decisions. The evaluator
intentionally has no built-in pseudo-ground-truth dataset. Curate and review the benchmark
for the domains the project is expected to research.
