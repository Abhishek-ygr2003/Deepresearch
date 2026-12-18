# P1/P2 — Quality, Evaluation, and Testing

The goal is not a high test count: it is repeatable evidence that each report is grounded,
budget-bounded, safe, and useful. Keep unit/integration tests deterministic and model-free;
use separately controlled model-backed runs for research-quality measurements.

## Current baseline (v0.4.0)

- [x] **343 passed** (84.98% line+branch coverage; up from 294 / 82.7% at v0.3.0
  and 306 / 84.3% at v0.3.1) at v0.4.0; CI gates ≥ 80% coverage, Ruff, mypy (48 source
  files), packaging, strict docs, and Docker smoke checks.
- [x] A fake OpenAI-compatible model server and a local-site golden pipeline test exist.
- [x] Evaluator nDCG > 1.0 defect was fixed in v0.3.1 (mean nDCG recalculated on stored
  artifacts: 0.81 → 0.72); 10-case reviewed baseline is published in `docs/benchmarks.md`.
- [x] Scripted gap-loop, resume/dedup/budget-stop/zero-evidence, source-quality,
  search-adapter, fetch-politeness, and contradiction tests landed in `test_gap_loop.py`
  and `test_v04_features.py` (v0.4.0).
- [x] `benchmark.jsonl` (20 reviewed cases) and 5-case `holdout.jsonl` were scored on
  frozen commit `3ed6cee` / `run.bench.yaml` with LM Studio/Groot and DuckDuckGo on
  2026-12-18; per-case tables and caveats are in `docs/benchmarks.md`. Benchmark means:
  source recall 0.875, nDCG 0.702, claim recall 0.300, quote integrity 0.950 (19/19 runs
  with verified claims scored 1.00; one wall-clock stop), 32.2 verified claims/run. Holdout
  means: source recall 0.500, nDCG 0.449, claim recall 0.100, quote integrity 1.000, 30.8
  verified claims/run. Every completed case resolved its single subquestion on pass 1, so
  the gap follow-up pass was not triggered; five holdout cases remain a smoke test, not a
  statistical guarantee.

## 1. Iterative research-loop tests (M/L — Scripted Core Done in v0.4.0)

- [x] Extended scripted fake model/search fixtures (`tests/test_gap_loop.py`) for missed first
  query, useful first-pass evidence, zero verified claims, duplicate follow-up queries,
  and exhausted budget/pass caps.
- [x] Asserts only unresolved subquestions are reformulated, pass/query/page limits are
  honored, query/pass/subquestion provenance persists (`schema v3`), resume stays
  deterministic, and zero-evidence runs explain gaps without fabricating claims.
- [x] Add fixture coverage for mixed transient search/fetch failures across pass boundaries
  (`test_gap_loop.py`) and Playwright JS-fallback route/redirect SSRF checks
  (`test_v04_features.py`).

## 2. Research-quality evaluation (M, continuous)

- [x] Fixed nDCG normalization (`v0.3.1`, bounded `[0, 1]`) and expanded dataset to 20 cases
  plus a separate 5-case `evals/holdout.jsonl` (`v0.4.0`).
- [ ] Maintainer-review the 10 candidate cases in `evals/benchmark.jsonl`, then grow the
  reviewed set to 30+ cases spanning domains, source types, dates, and query difficulty.
- [ ] Label multiple atomic claims where possible and record authoritative source URLs,
  publication dates, expected domains, and reviewer notes.
- [ ] Add source diversity/quality, claim precision/recall, verification coverage, quote
  integrity, contradiction handling, and cost/latency reporting. Publish metric definitions.
- [ ] Run comparisons with fixed configs, cache policy, model versions, hardware, and
  search backend; report per-case failures and uncertainty, not only the mean.
- [ ] Treat the 0.50 claim-recall roadmap target as a threshold on the diagnostic set, not
  proof of broad superiority. Require holdout performance and no material regression in
  quote integrity before describing the product as competitive.

**Acceptance:** checked-in benchmark results are reproducible and human-reviewed; no
quality claim relies on an unlabelled or model-self-graded score.

## 3. Source and claim-quality regression cases (M — Core in v0.3.1 / v0.4.0)

- [x] Added fixtures for SEO/template content suppression, primary-source tiers, conflicting
  numeric estimates across distinct domains, and article/same-page contested normalization
  (`test_v04_features.py`, `test_claims.py`).
- [x] Test that source ranking explains its decision in `coverage.md` and does not let a
  curated blocklist silently hide otherwise relevant evidence (`source_selection` event,
  `test_v04_features.py`).
- [ ] Test normalization of units, dates, and entity aliases before graphing (`src/dr/graph.py`).
- [ ] Require distinct evidence provenance before declaring independent corroboration.

## 4. Security and tenant-isolation tests (M/L)

- [x] SSRF: loopback, private/metadata IPv4 and IPv6, alternate IP encodings, DNS rebinding,
  redirects (`tests/test_security.py`), and webhook SSRF (`webhooks.allow_private: false`,
  `tests/test_serve.py`).
- [ ] Cover Playwright JS-fallback navigation/subresource requests under the unified SSRF
  egress policy (`services/ssrf.py`).
- [x] Size/time limits, archive/PDF decompression bounds, prompt-injection content,
  secret redaction, path traversal, and malformed config (`tests/test_security.py`).
- [ ] For multi-user mode (v0.6), test every API operation for unauthenticated access, role
  enforcement, tenant isolation, quota enforcement, key revocation, and worker recovery.
- [ ] Include a test that insecure remote binding (`0.0.0.0` without auth) fails closed by default.

**Acceptance:** security regressions are deterministic in CI with no external network; no
cross-tenant read/write is possible through API, queue, storage, or artifacts.

## 5. Test architecture and CI (M)

- [ ] Keep the existing fake model server and golden E2E offline; add fault injection for
  timeouts, 429/5xx, truncated output, schema rejection, and cancellation where missing.
- [ ] Add focused property tests for URL canonicalization, chunk coverage/overlap, budget
  monotonicity/reservations, config validation, and quote normalization.
- [ ] Keep Windows path/SQLite behavior in CI; tests use temporary directories and never
  modify the repository's real `data/`.
- [ ] Keep CI's 80% coverage floor; raise it only when justified by reliable tests, not as
  a substitute for end-to-end invariants.
- [ ] Add an opt-in/nightly model-backed benchmark lane with explicit credentials and
  recorded model/search versions; never make normal pull-request CI depend on live APIs.

**Acceptance:** `pytest`, Ruff, mypy, package build, strict docs build, and security checks
remain green; model-free CI is deterministic and has no network dependency.
