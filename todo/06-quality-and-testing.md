# P1/P2 — Quality, Evaluation, and Testing

The goal is not a high test count: it is repeatable evidence that each report is grounded,
budget-bounded, safe, and useful. Keep unit/integration tests deterministic and model-free;
use separately controlled model-backed runs for research-quality measurements.

## Current baseline

- [x] 294 tests and approximately 82.7% coverage were recorded for the v0.3.0 release;
  CI gates at least 80% coverage, Ruff, mypy, packaging, docs, and Docker smoke checks.
- [x] A fake OpenAI-compatible model server and a local-site golden pipeline test exist.
- [x] A human-reviewed 10-case benchmark is published in `docs/benchmarks.md`.
- [ ] The benchmark currently reports mean claim recall 0.20; two cases have zero verified
  claims. Its small size is diagnostic, not sufficient to claim competitive performance.
- [ ] The published evaluator has an nDCG > 1.0 defect in cases with multiple matching
  pages from one expected domain; correct it before using nDCG as a release gate.

## 1. Iterative research-loop tests (M/L)

- [ ] Extend the scripted fake model/search fixtures to represent: missed first query,
  useful first-pass evidence, no verified claims, duplicate follow-up pages, transient
  search/fetch failure, and exhausted budget.
- [ ] Assert only unresolved subquestions are reformulated, the pass limit is honored, and
  the loop stops before spending beyond the soft/hard budget.
- [ ] Assert query/pass provenance, claim-to-subquestion linkage, and resume behavior are
  deterministic and persisted.
- [ ] Assert the final report remains usable when every follow-up fails or no claim passes
  verification.

**Acceptance:** fixed scripted inputs yield identical evidence order/manifests across
replays; tests prove no extra model/search call after stop conditions.

## 2. Research-quality evaluation (M, continuous)

- [ ] Fix metric definitions and boundary cases first (including nDCG normalization and
  zero-verified-claim handling); add unit/property tests for 0..1 bounds.
- [ ] Expand the reviewed set to at least 30 cases spanning domains, source types, dates,
  and query difficulty; maintain a separate holdout set that is not used to tune prompts.
- [ ] Label multiple atomic claims where possible and record authoritative source URLs,
  publication dates, expected domains, and reviewer notes.
- [ ] Add source diversity/quality, claim precision/recall, verification coverage, quote
  integrity, contradiction handling, and cost/latency reporting. Publish metric definitions.
- [ ] Run comparisons with fixed configs, cache policy, model versions, hardware, and
  search backend; report per-case failures and uncertainty, not only the mean.
- [ ] Treat the 0.50 claim-recall roadmap target as a threshold on the current diagnostic
  set, not proof of broad superiority. Require holdout performance and no material
  regression in quote integrity before describing the product as competitive.

**Acceptance:** checked-in benchmark results are reproducible and human-reviewed; no
quality claim relies on an unlabelled or model-self-graded score.

## 3. Source and claim-quality regression cases (M)

- [ ] Add fixtures for SEO/template content, primary-source reports, duplicated syndication,
  low-quality search snippets, and conflicting numeric estimates.
- [ ] Test that source ranking explains its decision and does not let a curated blocklist
  silently hide otherwise relevant evidence.
- [ ] Test normalization of articles, punctuation, units, dates, aliases, and near-duplicate
  claims; do not mark trivial wording differences as contested.
- [ ] Require distinct evidence provenance before declaring independent corroboration.
- [ ] Test report synthesis keeps genuine disagreements attributed to sources and never
  upgrades a disputed/rejected claim to supported.

**Acceptance:** fixtures cover false-positive and false-negative contradiction cases, and
the report's claims/citations remain traceable to stored evidence.

## 4. Security and tenant-isolation tests (M/L)

- [ ] SSRF: loopback, private/metadata IPv4 and IPv6, alternate IP encodings, DNS rebinding,
  redirects, and browser-navigation/subresource requests.
- [ ] Webhooks use the same egress policy; prove blocked destinations are rejected before
  connection attempts.
- [ ] Test size/time limits, archive/PDF decompression bounds, prompt-injection content,
  secret redaction, path traversal, and malformed config.
- [ ] For multi-user mode, test every API operation for unauthenticated access, role
  enforcement, tenant isolation, quota enforcement, key revocation, and worker recovery.
- [ ] Include a test that insecure remote binding fails closed by default.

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
