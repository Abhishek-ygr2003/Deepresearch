# Evaluation

`dr evaluate` scores a completed run against a human-reviewed JSONL benchmark:

```powershell
Copy-Item evals\benchmark.template.jsonl evals\benchmark.jsonl
# Replace the template with reviewed questions, expected source domains, and claims.
dr evaluate <run_id> --benchmark evals/benchmark.jsonl
```

The deterministic evaluator reports:

- source recall,
- precision@k, MRR, and nDCG,
- claim precision, recall, and F1,
- quote-to-chunk integrity.

Results are saved beside the run's report as `evaluation.json`.

## Honest status

The repository ships a schema template and the evaluator, not fabricated labels
or results. A small curated benchmark (`evals/benchmark.jsonl`, reviewed against
authoritative publications) ships with the repo, and [Benchmarks](benchmarks.md)
publishes the metrics from real runs with the exact command, hardware, config,
and known failure modes. Only runs that were actually executed are reported.

v0.4 expands `evals/benchmark.jsonl` to 20 cases and adds a separate five-case
`evals/holdout.jsonl`. All labels were maintainer-reviewed against the cited
authoritative publications on 2026-12-18 (with label corrections where the
original draft claim was imprecise). Both sets were scored on one frozen commit
and config (`3ed6cee`, `run.bench.yaml`), and the measured results are published
in [Benchmarks](benchmarks.md). Keep treating the sets as small diagnostics: do
not tune on the holdout, and do not present these numbers as a general quality
guarantee.

## Running on your own questions

1. Write cases in the template's JSONL schema, one per research question.
2. Run `dr research` for each question, recording the `run_id`.
3. Run `dr evaluate` against your reviewed cases.
4. Compare results only with the same hardware, model IDs, and config; score the
   holdout separately and do not tune against it.

Caching (`cache.enabled: true`) stores identical chat/embedding results per
project database. Use `dr research --no-cache` or `cache.enabled: false` for a
clean benchmark run. `run_manifest.json` records prompt hashes, model config,
cache counters, and budget totals so runs can be compared reproducibly.
