# `dr` — Path from v0.3.x MVP to High-Accuracy Local + Enterprise Deep Research

This folder is the master execution plan for taking `dr` (`dr-research`, `0.3.1` on PyPI,
`0.4.0` tagged locally on 2026-12-18) from a well-tested local MVP with 0.20 claim recall to a
competitive, high-recall Deep Research engine that works **both** as a zero-daemon
single-user CLI/UI appliance and as a concurrent, authenticated, multi-user/enterprise service.

**Current snapshot (2026-12-18, v0.4.0 release + measured 20-case benchmark/5-case holdout)**

| Fact | Value |
|---|---|
| Version | `0.3.1` published on PyPI (`dr-research`); `0.4.0` committed and tagged locally |
| Code | ~8,500+ LOC across `src/dr/` (48 Python files) |
| Tests | **343 passed**, >80% line+branch coverage |
| Static checks | `ruff check src tests scripts` clean, `mypy src/dr` clean (48 files), `bandit` & `pip-audit` clean |
| License & Repo | MIT, full community scaffolding, `.github/workflows/{ci,release}.yml` green through `70120ee` |
| Container | `Dockerfile` + `docker-compose.yml` (with SearXNG), validated by CI `docker` job |
| Docs | MkDocs Material site (`mkdocs build --strict`), `examples/sample-run/`, `docs/media/demo.gif` |
| Baseline benchmark (v0.3.0) | 10 cases (`evals/benchmark.jsonl`, Ollama/Qwen3-8B + DDG at v0.3.0/v0.3.1): **0.80 Source Recall, 0.20 Claim Recall, 0.72 nDCG (recalculated), 0.80 Quote Integrity** |
| v0.4.0 measured eval | Frozen `3ed6cee` / `run.bench.yaml` (LM Studio/Groot 125K, DDG, isolated): 20-case benchmark **0.875 source recall, 0.226 P@5, 0.676 MRR, 0.702 nDCG, 0.300 claim recall, 0.950 quote integrity, 32.2 verified/run** (19/20 done, 1 wall-clock stop); 5-case holdout **0.500 source recall, 0.449 nDCG, 0.100 claim recall, 1.000 quote integrity, 30.8 verified/run** |

**Start here:** [`08-roadmap.md`](08-roadmap.md) defines the execution sequence from
`v0.3.1` → `v1.0`; [`02-architecture.md`](02-architecture.md) defines the technical
architecture (research loop + dual-mode Single-User & Enterprise backends);
[`MODULES.md`](MODULES.md) tracks per-module status; [`HANDOFF.md`](HANDOFF.md) is the
session resume point.

**Priority legend**

- **P0** — correctness bugs, hardcoded footguns, or critical quality/security gaps. Do first.
- **P1** — research-quality leap (iterative loop, scraping, search backends, verification).
- **P2** — multi-user & enterprise foundation (queue, auth/RBAC, Postgres/pgvector/S3).
- **P3** — ecosystem polish, plugins, and distribution.

**Strategic Diagnosis (What v0.3.1 + v0.4.0 solved vs. what still blocks competitiveness)**

1. **One-shot linear pipeline (`P1→P6`) — ADDRESSED IN v0.4.0:** v0.3.x had `0.00` source recall on 2/10 cases and zero verified claims on 2/10 cases (0.20 mean claim recall). `v0.4.0` adds `p5b_gaps.py` bounded iterative gap-filling (`schema v3`, `pass_no`/subquestion provenance). Frozen-commit scoring on 2026-12-18 measured 20-case claim recall 0.300, source recall 0.875, quote integrity 0.950 (19/20 with verified claims); the gap follow-up pass did not run because every completed case met coverage on pass 1, and `unep-plastic-waste` hit the 15-minute cap. Next: normalized claim matching, ranking improvements, and larger multi-claim/multi-hop labels.
2. **Scraping & search fragility — ADDRESSED IN v0.4.0 CODE:** `v0.4.0` adds Brave/Tavily/Exa/`composite` search adapters, configurable language/region, `Retry-After` backoff, `domain_tiers.yaml` with anti-SEO penalty, and opt-in Playwright JS fallback (`dr-research[browser]`). Remaining: link-following depth=1 (`P3b` primary-source PDF chase) and live scraping validation.
3. **Hardcoded heuristics & rough edges — RESOLVED IN v0.3.1 + v0.4.0:** Fixed `"India"` bias, `"deepresearch"` hints, `Store.close()` leaks, `nDCG > 1.0`, constant `0.6` confidence, noisy `mark_contested`, webhook SSRF, and developer-only model defaults in v0.3.1; moved chunking/extraction/verifier/report limits into `Config` in v0.4.0.
4. **Single-user / single-worker ceiling — STILL OPEN (v0.5–v1.0):** `web.py` still enforces `max_workers=1` (HTTP 409 on any 2nd run), has no auth/RBAC/tenants, scans project directories linearly in `_find_run()`, and relies on local SQLite + LanceDB without repository abstractions.

**Definition of done for v1.0 (Dual-Mode: Local Appliance + Enterprise Service)**

- [x] `pip install dr-research` works on Windows/macOS/Linux, Python 3.11–3.13
- [x] `dr init`, `dr doctor`, `dr models`, `dr migrate`, `dr prompts`, `dr export`, `dr serve`
- [x] CI green (7 jobs), coverage ≥ 80%, `ruff` + `mypy` + `bandit` + `pip-audit` clean
- [x] Public benchmark (`evals/benchmark.jsonl`) + `examples/sample-run/` + `demo.gif`
- [x] **v0.3.1 Hardening (Shipped):** Zero hardcoded `"India"`/`"deepresearch"`/`0.6`-confidence/version strings; `Store.close()` on every CLI path; fixed `nDCG` & `mark_contested`; webhook SSRF check
- [x] **v0.4.0 Research Quality & Release (2026-12-18):** Bounded iterative gap-filling (`p5b_gaps.py`), Brave/Tavily/Exa/composite search, `domain_tiers.yaml` + anti-SEO scoring, opt-in Playwright JS fallback under SSRF checks, contradiction-aware synthesis, reviewed 20-case benchmark + 5-case holdout scored on frozen commit `3ed6cee`; results in `docs/benchmarks.md` (1 wall-clock stop, gap pass not triggered because pass-1 coverage met the threshold).
- [ ] **v0.5 Local workflow & measured performance:** `dr ingest`, corpus-grounded `dr ask`, report templates/citation styles, structured progress (`--json` NDJSON), `dr bench`, and capability-gated LLM/embedding concurrency with measured speedups.
- [ ] **v0.6 Multi-User Queue & Auth:** Multi-run job queue (`N` workers) replacing `max_workers=1`, API key / OIDC JWT auth, per-user/project RBAC, tenant quotas, indexed `/api/runs`, UI settings editor + live SSE logs.
- [ ] **v1.0 Enterprise Storage & Scale:** `StoreProtocol` / `VectorStoreProtocol` / `BlobStoreProtocol` / `QueueProtocol` supporting **Local Mode (SQLite + LanceDB + FS)** and **Enterprise Mode (Postgres + pgvector + S3 + Redis/`SKIP LOCKED`)** from the same codebase.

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
