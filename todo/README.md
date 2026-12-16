# `dr` — Path from v0.3.0 MVP to High-Accuracy Local + Enterprise Deep Research

This folder is the master execution plan for taking `dr` (`dr-research` v0.3.0) from a
well-tested local MVP with 0.20 claim recall to a competitive, high-recall Deep Research
engine that works **both** as a zero-daemon single-user CLI/UI appliance and as a
concurrent, authenticated, multi-user/enterprise service.

**Current snapshot (2026-12-16, commit `2805289`)**

| Fact | Value |
|---|---|
| Version | `0.3.0` (`pyproject.toml`, published on PyPI as `dr-research`) |
| Code | ~7,500+ LOC across `src/dr/` (47 Python files) |
| Tests | **306 passed**, ~84% line+branch coverage |
| Static checks | `ruff check .` clean, `mypy src/dr` clean (47 files), `bandit` & `pip-audit` clean |
| License & Repo | MIT, full community scaffolding, `.github/workflows/{ci,release}.yml` green |
| Container | `Dockerfile` + `docker-compose.yml` (with SearXNG), validated by CI `docker` job |
| Docs | MkDocs Material site (`mkdocs build --strict`), `examples/sample-run/`, `docs/media/demo.gif` |
| Baseline benchmark | 10 cases (`evals/benchmark.jsonl`, Ollama/Qwen3-8B + DDG): **0.80 Source Recall, 0.20 Claim Recall, 0.80 Quote Integrity** |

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

**Strategic Diagnosis (Why v0.3.0 is not yet competitive)**

1. **One-shot linear pipeline (`P1→P6`)** — Two benchmark cases had `0.00` source recall and two had zero verified claims; the pipeline has no recovery pass. The measured mean claim recall is **0.20** on this small diagnostic set. The data motivates bounded follow-up research, but does not prove that every zero-claim run should be forced to produce claims.
2. **Scraping & search fragility** — DuckDuckGo HTML fallback + static `httpx` folds on Cloudflare/JS-rendered pages (`soft-block:http-403`) and lacks commercial search APIs (`tavily`, `brave`, `exa`).
3. **Hardcoded heuristics & rough edges** — `"India"` hardcoded in `p1_plan.py`, constant `0.6` claim confidence in `claims.py`, noisy `mark_contested` on article mismatches (`"a 40Ah"` vs `"40Ah"`), `nDCG > 1.0` math in `evaluate.py`, SEO market-research spam ranking as tier 3, stale `"deepresearch"` pip hints in `doctor.py`/`cli.py`, and unclosed `Store` handles in CLI commands.
4. **Single-user / single-worker ceiling** — `web.py` enforces `max_workers=1` (HTTP 409 on any 2nd run), has no auth/RBAC/tenants, stores state in per-project local SQLite + LanceDB, and lacks SSRF guards on webhooks.

**Definition of done for v1.0 (Dual-Mode: Local Appliance + Enterprise Service)**

- [x] `pip install dr-research` works on Windows/macOS/Linux, Python 3.11–3.13
- [x] `dr init`, `dr doctor`, `dr models`, `dr migrate`, `dr prompts`, `dr export`, `dr serve`
- [x] CI green (6+ jobs), coverage ≥ 80%, `ruff` + `mypy` + `bandit` + `pip-audit` clean
- [x] Public benchmark (`evals/benchmark.jsonl`) + `examples/sample-run/` + `demo.gif`
- [ ] **v0.3.1 Hardening:** Zero hardcoded `"India"`/`"deepresearch"`/`0.6`-confidence/version strings; `Store.close()` on every CLI path; fixed `nDCG` & `mark_contested`; webhook SSRF check
- [ ] **v0.4 Research Quality Leap:** Bounded iterative gap-filling, source-quality improvements, resilient/configurable retrieval, and corrected evaluation. Target a measured improvement over the 0.20 baseline on the same reviewed set without reducing quote integrity; validate on a held-out set before making broad quality claims.
- [ ] **v0.5 Local workflow & measured performance:** `dr ingest`, corpus-grounded `dr ask`, report templates, contradiction-aware synthesis, structured progress, and capability-gated concurrency with measured speedups.
- [ ] **v0.6 Multi-User Queue & Auth:** Multi-run job queue (`N` workers), API key / OIDC JWT auth, per-user/project RBAC, tenant quotas, UI settings editor + live SSE logs
- [ ] **v1.0 Enterprise Storage & Scale:** `StoreProtocol` / `VectorStoreProtocol` / `BlobStoreProtocol` supporting **Local Mode (SQLite + LanceDB + FS)** and **Enterprise Mode (Postgres + pgvector + S3 + Redis queue)** from the same codebase

**Files**

| File | Covers |
|---|---|
| `HANDOFF.md` | Exact resume point, verification commands, next steps, session log |
| `MODULES.md` | Module tracker: what is achieved vs what remains, per module (M1–M15) |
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
