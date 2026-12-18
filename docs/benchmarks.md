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
| Claim precision | share of verified claims that match a labelled claim |
| Claim F1 | harmonic mean of claim precision and claim recall |
| Citation quote integrity | share of verified claims whose quote is found verbatim in its source chunk |

The evaluator never asks a model to grade itself.

Claim *precision* and F1 are reported in the aggregate table but are not useful as
per-case quality gates here: labels cover only one or two claims per case, so precision
divides matches against every verified claim a run extracted, including valid claims that
were not labelled. Claim recall and quote integrity answer the questions the labels can
actually answer — did the run find the reviewed fact, and did it cite something its source
really says? A run with zero verified claims scores quote integrity 0.00 by definition.

## The dataset

`evals/benchmark.jsonl` holds the original ten cases covering energy, climate, health, AI
investment, and semiconductors, plus ten v0.4 expansion cases (energy demand and renewables,
population, CO2, air pollution, plastic waste, tuberculosis, internet access, OECD tax, and
rabies). The ten expanded labels were maintainer-reviewed against the cited authoritative
publications on 2026-12-18, with corrections where draft wording or figures were imprecise.

A separate five-case reviewed holdout (`evals/holdout.jsonl`) covers sea level, global
warming, measles, hunger, and oil demand. It is reserved for final reporting and is not
used for tuning. Both sets were scored on one frozen commit and config (`3ed6cee`,
`run.bench.yaml`, config SHA-256 `62abf0be0b89bbabbf8074a63f916c958834bd17a12d12e3c7090680d0055881`).

The original ten cases each list the exact question, the authoritative domains that should be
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
`gap.max_pages_per_pass: 4`). Each project DB is isolated, so no chat or embedding cache
entry was reused across cases. The runs below were produced on 2026-12-18 at commit
`3ed6ceee20e70bf9d9c57114726539889303b841` with `config_sha256` `62abf0be0b89bbabbf8074a63f916c958834bd17a12d12e3c7090680d0055881`.
The fifth holdout case was re-executed fresh on the same commit and config after a power
interruption and merged into `evals/holdout_runs.json`; the other four holdout cases were
not rerun.

The historical v0.3.0 baseline below used the archived `run.bench.yaml` at commit
`a551970` (Ollama/Qwen3 8B, 4 pages, 10 minutes, 150k tokens, shared `bench` project). Its
ten-case index is preserved in git at commit `70120ee` (`evals/benchmark_runs.json`).

## Environment

| Item | Value |
|---|---|
| CPU | AMD Ryzen 5 7500F (6 cores / 12 threads) |
| GPU | AMD Radeon RX 9060 XT (16 GB) |
| RAM | 16 GB |
| OS | Windows 11 Pro (10.0.26300) |
| Runtime | LM Studio, Groot 19B A3B (`groot-19b-a3b-261023`) for all four roles, `text-embedding-nomic-embed-text-v1.5` for embeddings, 125K context |
| Search | DuckDuckGo HTML fallback (no SearXNG instance on this machine) |
| dr | frozen v0.4.0 commit `3ed6cee`, config `run.bench.yaml` (15-min wall clock / 12 pages / 200k tokens, 1 subquestion) |

## Results (20-case benchmark, v0.4.0)

All 20 cases are scored. Nineteen finished `done`; one (`unep-plastic-waste`) reached the
15-minute wall-clock cap during P4 and is recorded as `budget_stopped`.

| Case | Source recall | P@5 | MRR | nDCG | Claim recall | Quote integrity | Verified |
|---|---|---|---|---|---|---|---|
| `iea-ev-sales-2024` | 1.00 | 0.20 | 1.00 | 1.00 | 0.50 | 1.00 | 42 |
| `iea-data-centres-2024` | 1.00 | 0.20 | 1.00 | 1.00 | 0.50 | 1.00 | 47 |
| `irena-solar-2024` | 1.00 | 0.20 | 0.20 | 0.39 | 0.00 | 1.00 | 1 |
| `bnef-battery-prices-2024` | 1.00 | 0.20 | 1.00 | 0.61 | 0.50 | 1.00 | 13 |
| `wmo-warmest-year-2024` | 1.00 | 0.20 | 0.20 | 0.39 | 1.00 | 1.00 | 25 |
| `who-malaria-2023` | 1.00 | 0.50 | 1.00 | 1.00 | 0.00 | 1.00 | 27 |
| `semi-billings-2024` | 0.00 | 0.00 | 0.00 | 0.00 | 0.00 | 1.00 | 5 |
| `stanford-us-ai-investment-2024` | 1.00 | 0.20 | 0.33 | 0.50 | 0.50 | 1.00 | 65 |
| `who-obesity-2024` | 1.00 | 0.25 | 1.00 | 1.00 | 0.50 | 1.00 | 39 |
| `iea-ev-sales-2025` | 1.00 | 0.25 | 1.00 | 1.00 | 0.50 | 1.00 | 64 |
| `iea-electricity-demand-2024` | 1.00 | 0.25 | 1.00 | 1.00 | 1.00 | 1.00 | 78 |
| `iea-renewables-2024` | 1.00 | 0.33 | 1.00 | 1.00 | 0.00 | 1.00 | 34 |
| `un-population-2024` | 1.00 | 0.20 | 0.20 | 0.39 | 0.50 | 1.00 | 34 |
| `nasa-co2-2024` | 0.50 | 0.20 | 0.25 | 0.26 | 0.00 | 1.00 | 8 |
| `who-air-pollution-deaths` | 1.00 | 0.33 | 1.00 | 1.00 | 0.50 | 1.00 | 77 |
| `unep-plastic-waste` | 0.00 | 0.00 | 0.00 | 0.00 | 0.00 | 0.00 | 0 |
| `who-tuberculosis-2023` | 1.00 | 0.25 | 1.00 | 1.00 | 0.00 | 1.00 | 19 |
| `itu-internet-2024` | 1.00 | 0.25 | 0.33 | 0.50 | 0.00 | 1.00 | 38 |
| `oecd-tax-gdp-2023` | 1.00 | 0.25 | 1.00 | 1.00 | 0.00 | 1.00 | 10 |
| `who-rabies-deaths` | 1.00 | 0.25 | 1.00 | 1.00 | 0.00 | 1.00 | 18 |

| Mean | Value |
|---|---|
| Source recall | 0.875 |
| Precision@5 | 0.226 |
| MRR | 0.676 |
| nDCG | 0.702 |
| Claim recall | 0.300 |
| Claim precision | 0.016 |
| Claim F1 | 0.030 |
| Citation quote integrity | 0.950 |
| Verified claims / run | 32.2 |

Notes on these numbers:

- `unep-plastic-waste` hit the 15-minute wall clock during P4 (15.5 minutes elapsed, 6 pages,
  134,937 tokens, 0 verified claims). The report and `coverage.md` explain the unresolved
  subquestion; the evaluator scored retrieval and claims as 0. Its quote integrity is 0.00
  by the zero-verified-claims convention, not because a quote failed a check. Every run
  with at least one verified claim had quote integrity 1.00 (19/19).
- `semi-billings-2024` and `unep-plastic-waste` missed their expected domains entirely;
  `nasa-co2-2024` retrieved one of two expected domains. Retrieval recall is capped by what
  DuckDuckGo returned for one query per subquestion.
- Claim recall is 0.300: lexical token-F1 ≥ 0.6 matched 12 of 40 labelled claims across 10
  of 20 cases. The token matcher misses paraphrases, different number formatting, and
  claims not extracted; it is a conservative diagnostic, not semantic fact-checking.
- All 19 completed runs had one subquestion with at least one verified claim after pass 1
  (`gap_analysis`: "every subquestion has verified claims"), so the bounded gap-filling
  follow-up pass did not execute in these runs. The gap path is covered by unit tests
  (`tests/test_gap_loop.py`) but was not exercised by this benchmark; the timed-out case
  stopped in P4 before P5b. The frozen config keeps `max_pages: 12` so future gap passes
  have budget headroom, while `BudgetGate.level() == 0` requires all three usage ratios to
  be below 0.5 at the point the gap loop is considered.

## Results (5-case holdout, v0.4.0)

All 5 cases finished `done` and are scored on the same frozen commit and config. Four ran
in the first pass; the fifth (`iea-oil-demand-2025`) was re-executed fresh after a power
interruption and merged into the same index.

| Case | Source recall | P@5 | MRR | nDCG | Claim recall | Quote integrity | Verified |
|---|---|---|---|---|---|---|---|
| `nasa-sea-level-rise` | 0.50 | 1.00 | 1.00 | 0.61 | 0.00 | 1.00 | 15 |
| `ipcc-warming-level` | 0.00 | 0.00 | 0.00 | 0.00 | 0.00 | 1.00 | 42 |
| `who-measles-2023` | 1.00 | 0.50 | 1.00 | 1.00 | 0.00 | 1.00 | 20 |
| `fao-hunger-2024` | 0.00 | 0.00 | 0.00 | 0.00 | 0.50 | 1.00 | 31 |
| `iea-oil-demand-2025` | 1.00 | 0.33 | 0.50 | 0.63 | 0.00 | 1.00 | 46 |

| Mean | Value |
|---|---|
| Source recall | 0.500 |
| Precision@5 | 0.367 |
| MRR | 0.500 |
| nDCG | 0.449 |
| Claim recall | 0.100 |
| Claim precision | 0.007 |
| Claim F1 | 0.012 |
| Citation quote integrity | 1.000 |
| Verified claims / run | 30.8 |

Notes on the holdout:

- Retrieval missed `ipcc.ch` and `fao.org`; `nasa-sea-level-rise` covered one of its two
  expected domains, and `who-measles-2023` / `iea-oil-demand-2025` retrieved their expected
  `who.int` / `iea.org` sources.
- Claim recall is 0.100: only 1 of 10 labelled claims matched (in `fao-hunger-2024`). The
  five runs produced 15–46 verified claims each with quote integrity 1.00, so the low
  lexical match rate reflects both extraction misses and the token-F1 wording/format
  threshold, not fabricated quotes.
- Five cases are a smoke test against silent regressions, not a statistically meaningful
  holdout. They were not used to choose prompts, config, or fixes, and should not be tuned
  against.

## Historical: v0.3.0 ten-case diagnostic baseline

The original ten-case benchmark ran at commit `a551970` on 2026-12-16 with Ollama/Qwen3 8B
and the archived `run.bench.yaml`. `evals/benchmark_runs.json` at commit `70120ee` records
each run's `run_id`, commit, and per-case metrics.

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

The nDCG column here was recalculated on the stored run artifacts with the fixed evaluator
in v0.3.1 (see the correction note below); every other metric is unchanged. The v0.4 table
above uses 20 cases, a different model, and a different config, so the two tables are not a
like-for-like improvement comparison.

- **Correction (2026-12-16):** the originally published nDCG values for `who-malaria-2023`
  (1.50) and `who-obesity-2024` (1.43) were impossible — the old evaluator counted multiple
  URLs from one expected domain as separate relevant results while computing ideal DCG from
  the number of expected domains. The evaluator now counts each expected domain once (best
  rank) and caps nDCG at 1.0. Re-scoring the stored run artifacts with the fixed evaluator
  changed *only* those two values (both → 1.00; mean nDCG 0.81 → 0.72); all other metrics
  reproduced byte-identically. This is a correction of a scoring defect, not an improvement
  in retrieval.

## How to read this

- Retrieval recall is capped by what the search engine returns for one query per sub-question.
  A missed domain is a search miss, not a model failure, and is reported as such.
- Precision@5 is bounded by the number of expected domains in a case. Most cases have one
  expected domain (maximum 0.20 at rank 1), so the 0.23 mean is close to what this label
  format can produce rather than a promise of 60% domain purity over the open web.
- Claim recall is token overlap against short labelled claims; a paraphrase that keeps the
  numbers usually matches, while reordered or hedged claims often do not. Treat it as a
  conservative lower bound: a 0 means the labelled fact was not found or was not extracted,
  not that the run was necessarily wrong about it.
- Quote integrity is code-checked against stored chunks, so it should stay at 1.00 unless a
  prompt-injection or truncation edge case slipped through. A zero-verified-claims run
  scores 0.00 by definition — see `unep-plastic-waste` above and the historical v0.3 rows.
- Claim precision and F1 are included for completeness, but with one or two labelled claims
  per case they mostly measure how many extra valid claims the run extracted. Do not use
  them to tune extraction toward producing fewer claims.
- The gap loop only runs when a subquestion still lacks verified evidence **and** the budget
  gate reports all three usage ratios below 0.5; a tight page cap can therefore disable it.
  In this benchmark all completed cases resolved their single subquestion on pass 1.
- The holdout is reported separately and must not be used for prompt or config tuning.

## Known limitations

- Twenty benchmark cases and five holdout cases are enough to catch regressions in
  retrieval, extraction, and quoting, not to rank models or prove research quality.
- One topic per case means a single bad search result moves the numbers more than it would in
  a larger set; English-language, 2023–2025 publication dates dominate.
- The benchmark runs on one laptop configuration and one local model; a larger `run.yaml`
  with more subquestions, pages, and tokens may retrieve more sources and change recall.
- One benchmark run hit the wall-clock cap before verification. Wall-clock limits are checked
  before model calls, so an in-flight call can overshoot the cap slightly.
