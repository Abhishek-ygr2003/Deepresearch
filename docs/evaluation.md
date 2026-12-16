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

## Running on your own questions

1. Write cases in the template's JSONL schema, one per research question.
2. Run `dr research` for each question, recording the `run_id`.
3. Run `dr evaluate` against your reviewed cases.
4. Compare results only with the same hardware, model IDs, and config.

Caching (`cache.enabled: true`) stores identical chat/embedding results per
project database. Use `dr research --no-cache` or `cache.enabled: false` for a
clean benchmark run. `run_manifest.json` records prompt hashes, model config,
cache counters, and budget totals so runs can be compared reproducibly.
