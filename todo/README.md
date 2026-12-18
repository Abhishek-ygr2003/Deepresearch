# `dr` — Path from v0.3.x MVP to High-Accuracy Local + Enterprise Deep Research

This folder holds the execution plan for `dr` (`dr-research`, `0.4.0` released on
2026-12-18). **Active direction after the v0.4.0 release (2026-12-18):** validate and
distribute the local single-user product before building more surface area. Next work is
real user feedback, a harder multi-hop evaluation that actually exercises the gap loop,
and fixes for the measured retrieval and claim-extraction failures. The broader enterprise
plan (`v0.6` queue/auth/RBAC and `v1.0` Postgres/pgvector/S3) is parked until there is
demonstrated user pull. Keep this folder short: one active backlog and one handoff note,
with older plans treated as reference.

**Current snapshot (2026-12-18, v0.4.0 released + measured 20-case benchmark/5-case holdout)**

| Fact | Value |
|---|---|
| Version | `0.4.0` published to PyPI and GitHub release on 2026-12-18 (Release workflow success); `0.3.1` was the previous PyPI release |
| Code | ~8,500+ LOC across `src/dr/` (48 Python files) |
| Tests | **343 passed**, >80% line+branch coverage |
| Static checks | `ruff check src tests scripts` clean, `mypy src/dr` clean (48 files), `bandit` & `pip-audit` clean |
| License & Repo | MIT, full community scaffolding, `.github/workflows/{ci,release}.yml` green through `70120ee` |
| Container | `Dockerfile` + `docker-compose.yml` (with SearXNG), validated by CI `docker` job |
| Docs | MkDocs Material site (`mkdocs build --strict`), `examples/sample-run/`, `docs/media/demo.gif` |
| Baseline benchmark (v0.3.0) | 10 cases (`evals/benchmark.jsonl`, Ollama/Qwen3-8B + DDG at v0.3.0/v0.3.1): **0.80 Source Recall, 0.20 Claim Recall, 0.72 nDCG (recalculated), 0.80 Quote Integrity** |
| v0.4.0 measured eval | Frozen `3ed6cee` / `run.bench.yaml` (LM Studio/Groot 125K, DDG, isolated): 20-case benchmark **0.875 source recall, 0.226 P@5, 0.676 MRR, 0.702 nDCG, 0.300 claim recall, 0.950 quote integrity, 32.2 verified/run** (19/20 done, 1 wall-clock stop); 5-case holdout **0.500 source recall, 0.449 nDCG, 0.100 claim recall, 1.000 quote integrity, 30.8 verified/run** |

**Start here:** this file for the active focus, [`HANDOFF.md`](HANDOFF.md) for the resume
point and session log, and [`08-roadmap.md`](08-roadmap.md) for phased reference. The older
detailed plans (`02-architecture.md`, `03`–`07`) and `MODULES.md` remain as reference but
are not the active priority.

**Active next steps (revised 2026-12-18)**

1. **Distribute and listen.** Use the published `0.4.0` release (`pip install dr-research`) and get it into 5–10 real users' hands (Show HN / r/LocalLLaMA /
   personal network) and collect failing questions and reports before adding features.
2. **Make the next eval realistic.** Add harder multi-hop cases where pass 1 clearly misses
   evidence so the bounded gap pass actually runs live, and check final report quality with
   a small manual review. Try more than one model/backend and do not tune on the holdout.
3. **Fix measured failures first.** Prioritize expected-domain retrieval misses
   (`semi-billings-2024`, `unep-plastic-waste`, `ipcc.ch`, `fao.org`) and claim
   extraction/matching quality. If claim matching changes, version it and use realistic
   labels rather than the current one/two-claim lexical labels.
4. **Keep v0.5 small.** Do local corpus/`dr ask`, report templates, or concurrency only
   after validation or measured user demand; require a measured speedup before adding
   concurrent LLM/embedding paths.
5. **Park enterprise scope.** `v0.6` multi-user queue/auth/RBAC and `v1.0` Postgres/S3
   rewrites wait until local users demonstrate pull; do not maintain them as active work.

**Strategic Diagnosis (what still blocks competitiveness now)**

1. **Validation gap — ACTIVE FOCUS:** v0.4.0 shipped many capabilities, but the flagship
   gap loop was not triggered in any of the 20 benchmark runs because every completed case
   covered its single subquestion on pass 1. The next evidence must show whether harder
   questions improve with follow-up passes.
2. **Retrieval misses — ACTIVE FOCUS:** benchmark source recall is 0.875, but misses are
   concentrated in specific expected domains and the holdout retrieved only 0.500 of
   expected domains. Query planning, search result ranking, and primary-source chasing are
   higher value than new adapters.
3. **Claim extraction/matching — ACTIVE FOCUS:** claim recall is 0.300 on the benchmark
   and 0.100 on the holdout; lexical token-F1 matching misses paraphrases and formatting
   changes, and 1–2 claims per case cannot measure precision. Use realistic multi-claim
   labels when changing matching.
4. **Distribution/adoption — ACTIVE FOCUS:** release the measured v0.4.0 and get real
   users before building the enterprise roadmap; the local single-user appliance is the
   wedge.
5. **Single-user / single-worker ceiling — PARKED:** `web.py` still enforces
   `max_workers=1`, has no auth/RBAC/tenants, and uses local SQLite/LanceDB. Keep local
   mode zero-daemon; revisit multi-user/enterprise storage only after user demand.

**Definition of done for v1.0 (Dual-Mode: Local Appliance + Enterprise Service)**

- [x] `pip install dr-research` works on Windows/macOS/Linux, Python 3.11–3.13
- [x] `dr init`, `dr doctor`, `dr models`, `dr migrate`, `dr prompts`, `dr export`, `dr serve`
- [x] CI green (7 jobs), coverage ≥ 80%, `ruff` + `mypy` + `bandit` + `pip-audit` clean
- [x] Public benchmark (`evals/benchmark.jsonl`) + `examples/sample-run/` + `demo.gif`
- [x] **v0.3.1 Hardening (Shipped):** Zero hardcoded `"India"`/`"deepresearch"`/`0.6`-confidence/version strings; `Store.close()` on every CLI path; fixed `nDCG` & `mark_contested`; webhook SSRF check
- [x] **v0.4.0 Research Quality & Release (2026-12-18):** Bounded iterative gap-filling (`p5b_gaps.py`), Brave/Tavily/Exa/composite search, `domain_tiers.yaml` + anti-SEO scoring, opt-in Playwright JS fallback under SSRF checks, contradiction-aware synthesis, reviewed 20-case benchmark + 5-case holdout scored on frozen commit `3ed6cee`; results in `docs/benchmarks.md` (1 wall-clock stop, gap pass not triggered because pass-1 coverage met the threshold).
- [ ] **v0.5 Validated research quality (NEXT, reduced scope):** hard multi-hop eval that exercises the gap pass; fix retrieval misses and claim extraction/matching; local corpus/`dr ask`; report templates and progress/bench only after validation; concurrency only with a measured speedup.
- [ ] **v0.6 Multi-User Queue & Auth (PARKED until user demand):** Multi-run job queue (`N` workers) replacing `max_workers=1`, API key / OIDC JWT auth, per-user/project RBAC, tenant quotas, indexed `/api/runs`, UI settings editor + live SSE logs.
- [ ] **v1.0 Enterprise Storage & Scale (PARKED until user demand):** `StoreProtocol` / `VectorStoreProtocol` / `BlobStoreProtocol` / `QueueProtocol` supporting **Local Mode (SQLite + LanceDB + FS)** and **Enterprise Mode (Postgres + pgvector + S3 + Redis/`SKIP LOCKED`)** from the same codebase.

**Files**

| File | Covers |
|---|---|
| `HANDOFF.md` | Exact resume point, verification commands, next steps, session log |
| `MODULES.md` | Module tracker: what is achieved vs what remains, per module (M1–M17) |
| `01-release-blockers.md` | v0.3.0 shipped status + **new v0.3.1 P0 rough-edge & bug sweep** |
| `02-architecture.md` | Iterative research loop, storage/queue protocols, Dual-Mode Single-User + Enterprise architecture |
| `03-performance-and-parallelism.md` | Measured phase performance, safe concurrency, fetch limits, and worker throughput |
| `04-ux-and-customization.md` | First-run, research controls, CLI/UI usability, configuration, and shared-service safety |
| `05-feature-backlog.md` | Product backlog for research quality, local corpus, and enterprise readiness |
| `06-quality-and-testing.md` | Gap-loop tests, benchmark validity/holdout, source quality, and tenant/security checks |
| `07-docs-and-distribution.md` | Docs site, examples, PyPI/GHCR, launch checklist |
| `08-roadmap.md` | Phased execution plan (`v0.3.1` → `v1.0`) with measurable exit gates |
| `09-release-checklist.md` | Copy-paste release checklist per tag |

**Working rule:** every item must name a file path, an acceptance test, and a rough size
(S ≤ half day, M ≤ 2 days, L ≤ 1 week). If an item can't be verified, it isn't done.
