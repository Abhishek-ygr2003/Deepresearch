# `dr` — Path to a Finished, Polished, Anyone-Can-Use Release

This folder is the working plan for taking `dr` from "impressive portfolio project" to
"a tool a stranger can install, configure, trust, and recommend."

**Current snapshot (2026-12-16)**

| Fact | Value |
|---|---|
| Version | `0.3.0` (`pyproject.toml`) |
| Code | ~7,000 LOC across `src/dr/` (47 Python files) |
| Tests | 253 passed, 2 skipped in ~18s |
| Git | committed and pushed through `63041ed`; fixture-fix + handoff commits on top |
| License | MIT |
| CI | GitHub Actions matrix (Linux 3.11–3.13, Windows 3.12, package build, docs build); green for `6b25f4f`; `63041ed` Windows failure fixed by committing `tests/fixtures/site/` |
| Container | Dockerfile + compose with SearXNG (not yet build-tested — no Docker here) |
| Distribution | not on PyPI; wheel installs cleanly in a fresh venv |
| Docs | MkDocs Material site builds with `--strict` |
| Demo | no GIF, no committed sample report (needs a live model server) |

**Start here:** [`MODULES.md`](MODULES.md) tracks achieved vs remaining per module;
[`HANDOFF.md`](HANDOFF.md) is the exact resume point and next steps.

**Priority legend**

- **P0** — blocks a public release. Do first.
- **P1** — required for "anyone can use it" (install, configure, recover).
- **P2** — polish, reach, and differentiation.
- **P3** — nice to have.

**Definition of done for v1.0**

- [ ] `pip install deepresearch` works on Windows/macOS/Linux, Python 3.11–3.13
- [x] `dr init` produces a working config for Ollama, LM Studio, vLLM, or any OpenAI-compatible endpoint (also OpenRouter)
- [ ] `dr doctor` diagnoses the 10 most common setup failures with fixes
- [ ] A new user gets a cited report in under 10 minutes following the README
- [ ] CI green, coverage ≥ 80% on core modules, no P0 security findings
- [x] Config reference is generated from the pydantic models and cannot drift
- [ ] One committed sample run (report + coverage + graph + manifest) and a 60s demo GIF
- [x] LICENSE, CONTRIBUTING, CODE_OF_CONDUCT, issue templates, changelog
- [ ] Docker image and `docker compose up` bring up `dr` + SearXNG
- [ ] Public benchmark: 10 curated questions, published metrics, reproducible command
- [x] Packaged prompt files with `prompts.dir` overrides, `dr prompts`, and manifest hashes
- [x] SQLite chat/embedding caches and versioned schema migrations (`dr migrate`)
- [x] `dr serve` API-only mode with validated webhooks and a test endpoint

**Files**

| File | Covers |
|---|---|
| `HANDOFF.md` | Exact resume point, verification commands, next steps, session log |
| `MODULES.md` | Module tracker: what is achieved vs what remains, per module |
| `01-release-blockers.md` | P0: commit, license, CI, Docker, packaging, demo |
| `02-architecture.md` | Provider abstraction, SQLite safety, budget reservations, async, caching |
| `03-performance-and-parallelism.md` | Where parallel work pays, with measurement plan |
| `04-ux-and-customization.md` | New settings, presets, commands, UI, prompts |
| `05-feature-backlog.md` | Sources, reports, API, plugins, multi-language, incremental |
| `06-quality-and-testing.md` | Fake model server, golden runs, security, coverage |
| `07-docs-and-distribution.md` | README, docs site, examples, PyPI, launch |
| `08-roadmap.md` | v0.3 → v1.0 milestones and sequencing |
| `09-release-checklist.md` | Copy-paste checklist per release |

**Working rule:** every item must name a file path, an acceptance test, and a rough size
(S ≤ half day, M ≤ 2 days, L ≤ 1 week). If an item can't be verified, it isn't done.
