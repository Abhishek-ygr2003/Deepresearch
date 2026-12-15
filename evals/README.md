# Research quality benchmark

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
quality depends on the review quality and topic coverage of the dataset. Grow the set toward
30–50 questions across different topics before making broad quality claims.

The evaluator intentionally has no built-in pseudo-ground-truth dataset. Curate and review
the benchmark for the domains the project is expected to research.
