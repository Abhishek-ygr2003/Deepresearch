# Benchmarks

`dr` ships a small, human-reviewed benchmark and the exact numbers produced on the machine
described below. Nothing here is estimated or extrapolated: every row comes from a completed
run and the deterministic scorer in `src/dr/evaluate.py`.

## What is measured

`dr evaluate` compares a finished run with a reviewed case:

| Metric | Definition |
|---|---|
| Source recall | share of the case's expected domains that appear in the run's retrieved sources |
| Precision@5 | share of the top five ranked sources that are expected domains |
| MRR | reciprocal rank of the first expected domain |
| nDCG | rank quality of expected domains against the ideal ordering |
| Claim recall | share of the labelled atomic claims that a verified claim matches (token-F1 ≥ 0.6) |
| Citation quote integrity | share of verified claims whose quote is found verbatim in its source chunk |

The evaluator never asks a model to grade itself.

Claim *precision* is computed by `dr evaluate` but is **not** published here: it divides
matches by every verified claim in the run, and the labels cover one or two claims per case,
so the number mostly measures how many unlabelled claims a run extracted. Claim recall and
quote integrity answer the questions the labels can actually answer — did the run find the
reviewed fact, and did it cite something its source really says.

## The dataset

`evals/benchmark.jsonl` holds the original ten cases covering energy, climate, health, AI
investment, and semiconductors, plus ten v0.4 expansion cases (energy demand and renewables,
population, CO2, air pollution, plastic waste, tuberculosis, internet access, OECD tax, and
rabies). The ten expanded labels were maintainer-reviewed against the cited authoritative
publications on 2026-12-18, with corrections where draft wording or figures were imprecise.

A separate five-case reviewed holdout (`evals/holdout.jsonl`) covers sea level, global
warming, measles, hunger, and oil demand. It is reserved for final reporting and must not be
used for tuning. **No v0.4 aggregate metric is published here yet:** the table below remains
the v0.3.0 ten-case diagnostic baseline (nDCG recalculated in v0.3.1). The v0.4 benchmark
and holdout are scored only on one frozen commit/config; their measured numbers will
replace this historical table when the run completes.

The original ten cases: Each case lists the exact question, the authoritative domains that should be
retrieved, and one or two short atomic claims checked by a person against the cited
publication:

| Case | Source | Labelled claim (short form) |
|---|---|---|
| `iea-ev-sales-2024` | iea.org | electric car sales exceeded 17 million in 2024 |
| `iea-data-centres-2024` | iea.org | data centres used ~415 TWh, ~1.5% of global electricity in 2024 |
| `irena-solar-2024` | irena.org | 452 GW of solar PV added in 2024, 585 GW of renewables |
| `bnef-battery-prices-2024` | about.bnef.com | pack prices fell 20% to $115/kWh in 2024 |
| `wmo-warmest-year-2024` | wmo.int | 2024 was the warmest year, about 1.55 °C above 1850–1900 |
| `who-malaria-2023` | who.int | 263 million cases and 597,000 deaths in 2023 |
| `semi-billings-2024` | semi.org | semiconductor equipment billings reached $117.1 billion in 2024 |
| `stanford-us-ai-investment-2024` | hai.stanford.edu | US private AI investment reached $109.1 billion in 2024 |
| `who-obesity-2024` | who.int | 2.6 billion adults overweight, 940 million with obesity in 2024 |
| `iea-ev-sales-2025` | iea.org | 2025 electric car sales expected to exceed 20 million |

`evals/benchmark.template.jsonl` documents the schema; `evals/README.md` explains the review
rules. Labels are reviewed by the maintainer from the linked publication — the dataset is
deliberately small and honest rather than large and unverified.

## How to reproduce

```powershell
# v0.4 frozen config: same model, prompts, search, and budget for every case.
# --isolate gives each case its own project so corpus/cache state cannot leak.
.\.venv\Scripts\python.exe scripts\run_benchmark.py `
    --config run.bench.yaml --benchmark evals/benchmark.jsonl --isolate
# Holdout is scored separately (own holdout_runs.json index), final reporting only.
.\.venv\Scripts\python.exe scripts\run_benchmark.py `
    --config run.bench.yaml --benchmark evals/holdout.jsonl --isolate
```

The script runs `dr research` for each case, then
`dr evaluate <run_id> --benchmark evals/benchmark.jsonl`, writing `evaluation.json` beside each
report and a `benchmark_runs.json` (or `holdout_runs.json`) index. The frozen v0.4
`run.bench.yaml` uses LM Studio/Groot at 125K context with 12-page / 200k-token / 15-minute
caps, 1 sub-question, and one bounded follow-up pass (`gap.max_passes: 2`,
`gap.max_pages_per_pass: 4`). The historical v0.3.0 baseline below used the archived
`run.bench.yaml` at commit `a551970` (Ollama/Qwen3 8B, 4 pages, 10 minutes, 150k tokens,
shared `bench` project). Each project DB is isolated, so no chat or embedding cache entry
was reused across cases.

## Environment

| Item | Value |
|---|---|
| CPU | AMD Ryzen 5 7500F (6 cores / 12 threads) |
| GPU | AMD Radeon RX 9060 XT (16 GB) |
| RAM | 16 GB |
| OS | Windows 11 Pro (10.0.26300) |
| Runtime | Ollama, Qwen3 8B (Q4_K_M) for all four roles, nomic-embed-text for embeddings |
| Search | DuckDuckGo HTML fallback (no SearXNG instance on this machine) |
| dr | 0.3.0 runs at commit `a551970`; nDCG recalculated with the fixed evaluator in 0.3.1 |

## Results

| Case | Source recall | P@5 | MRR | nDCG | Claim recall | Quote integrity | Verified |
|---|---|---|---|---|---|---|---|
| `iea-ev-sales-2024` | 1.00 | 0.20 | 1.00 | 1.00 | 0.50 | 1.00 | 20 |
| `iea-data-centres-2024` | 1.00 | 0.20 | 1.00 | 1.00 | 0.00 | 1.00 | 11 |
| `irena-solar-2024` | 0.00 | 0.00 | 0.00 | 0.00 | 0.00 | 1.00 | 15 |
| `bnef-battery-prices-2024` | 1.00 | 0.00 | 0.17 | 0.22 | 0.00 | 1.00 | 5 |
| `wmo-warmest-year-2024` | 1.00 | 0.20 | 1.00 | 1.00 | 0.00 | 1.00 | 3 |
| `who-malaria-2023` | 1.00 | 0.50 | 1.00 | 1.00 | 0.00 | 0.00 | 0 |
| `semi-billings-2024` | 0.00 | 0.00 | 0.00 | 0.00 | 0.50 | 1.00 | 13 |
| `stanford-us-ai-investment-2024` | 1.00 | 0.25 | 1.00 | 1.00 | 0.50 | 1.00 | 22 |
| `who-obesity-2024` | 1.00 | 0.40 | 1.00 | 1.00 | 0.50 | 1.00 | 15 |
| `iea-ev-sales-2025` | 1.00 | 0.25 | 1.00 | 1.00 | 0.00 | 0.00 | 0 |
| **Mean** | **0.80** | **0.20** | **0.72** | **0.72** | **0.20** | **0.80** | **10.4** |

All ten cases finished at commit `a551970` on 2026-12-16 on the machine above; `evals/benchmark_runs.json` records each run's `run_id`, commit, and per-case metrics. The nDCG column was recalculated on the same stored run artifacts with the fixed evaluator in v0.3.1 (see the correction note below); every other metric is unchanged.

## How to read this

- Retrieval recall is capped by what the search engine returns for one query per sub-question.
  A missed domain is a search miss, not a model failure, and is reported as such.
- Claim recall is token overlap against short labelled claims; a paraphrase that keeps the
  numbers usually matches, while reordered or hedged claims often do not. Treat it as a
  conservative lower bound: a 0 means the labelled fact was not found, not that the run was
  wrong about it.
- Quote integrity is code-checked against stored chunks, so it should stay at 1.0 unless a
  prompt-injection or truncation edge case slipped through.
- A run with zero verified claims scores quote integrity 0.00 by definition (there are no
  quotes to check) — see `who-malaria-2023` and `iea-ev-sales-2025` above. This is a
  verification-coverage failure reported honestly, not a quoting failure.
- **Correction (2026-12-16):** the originally published nDCG values for `who-malaria-2023`
  (1.50) and `who-obesity-2024` (1.43) were impossible — the old evaluator counted multiple
  URLs from one expected domain as separate relevant results while computing ideal DCG from
  the number of expected domains. The evaluator now counts each expected domain once (best
  rank) and caps nDCG at 1.0. Re-scoring the stored run artifacts with the fixed evaluator
  changed *only* those two values (both → 1.00; mean nDCG 0.81 → 0.72); all other metrics
  reproduced byte-identically. This is a correction of a scoring defect, not an improvement
  in retrieval.

## Known limitations

- Ten cases are enough to catch regressions in retrieval and quoting, not to rank models.
- One topic per case means a single bad search result moves the numbers more than it would in
  a 50-question set.
- English-language, 2023–2025 publication dates dominate; older or non-English sources are not
  represented.
- The benchmark is scored on the small laptop configuration above; a larger `run.yaml` will
  retrieve more sources and can change recall.
