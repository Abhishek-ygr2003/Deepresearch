# P2 — Docs and Distribution

The code is stronger than its presentation. Fix the presentation and the same code gets
10× the attention.

---

## 1. README rewrite (first screen wins)

Order:

1. **One-liner** — "Local, budgeted deep research that shows its receipts."
2. **Demo GIF** (60s) + one screenshot of the report.
3. **Why it's different** — 5 bullets: budget gate, quote-backed claims, verifier verdicts,
   rejected-claims appendix, full local ledger.
4. **Quickstart** — three paths:
   - Ollama (no LM Studio): `ollama pull qwen3:14b` → `dr init` → `dr research`
   - LM Studio
   - Docker compose
5. **What the output looks like** — link to `examples/sample-run/`.
6. **Configuration** — link to the generated reference; show one annotated `run.yaml`.
7. **Benchmarks** — table with hardware and command.
8. **Limitations** — honest list.
9. **Contributing / License.**

- [ ] Keep it under ~250 lines; move detail to `docs/`.
- [ ] Every command is copy-pasteable and tested in CI (`scripts/readme_check.py`).

---

## 2. Docs site

- [ ] `mkdocs-material` with GitHub Pages.
- [ ] Pages:
  - Getting started (install, models, first run)
  - Configuration reference (generated from `Config.model_json_schema()`)
  - Models and backends (LM Studio, Ollama, vLLM, OpenRouter)
  - Prompt customization
  - Architecture (the phase diagram + invariants)
  - Evaluation and benchmarks
  - API (`/docs` from FastAPI is a start; add examples)
  - Plugins (after the plugin system lands)
  - Deployment (Docker, systemd, Windows service)
  - Security and threat model
  - Troubleshooting / error codes
  - FAQ
- [ ] `docs/config.md` is generated; a CI check fails if it drifts.

**Acceptance:** `mkdocs build --strict` passes; search works; mobile layout is readable.

---

## 3. Examples

- [ ] `examples/quick/` — 8-minute profile with expected output.
- [ ] `examples/legal/` — primary-source-only config.
- [ ] `examples/market/` — recency + news.
- [ ] `examples/local-corpus/` — ingest 3 PDFs, no search.
- [ ] `examples/api/` — start a run via HTTP and poll it.
- [ ] Each has a `README.md` with the exact command and a screenshot.

---

## 4. Video and visuals

- [ ] 3-minute walkthrough: install → init → run → inspect claims → export.
- [ ] 30-second vertical clip for LinkedIn/X.
- [ ] Architecture diagram (Mermaid in README, SVG in docs).
- [ ] Before/after: "45 minutes of tabs" vs "one command".

---

## 5. Distribution

- [x] PyPI: `pip install dr-research` (`deepresearch` was taken by another author; shipped as `dr-research` 0.3.0).
- [ ] Docker Hub / GHCR image: `ghcr.io/<you>/dr:latest`.
- [ ] `winget` and `brew` are optional; skip until v1.0.
- [ ] GitHub Releases with changelog and artifacts.
- [ ] Add to relevant lists: `awesome-local-llm`, `awesome-rag`, `awesome-deep-research`.
- [ ] `CITATION.cff` so academics can cite it.

---

## 6. Community scaffolding

- [ ] `CONTRIBUTING.md` — dev setup, test command, PR expectations, commit style.
- [ ] `CODE_OF_CONDUCT.md` (Contributor Covenant).
- [ ] Issue templates: bug (with `dr doctor` output), feature, config help.
- [ ] PR template with a checklist (tests, docs, changelog).
- [ ] `CHANGELOG.md` (Keep a Changelog).
- [ ] `ROADMAP.md` mirroring `todo/08-roadmap.md`.
- [ ] 5–10 `good first issue` labels on real, small tasks.
- [ ] GitHub Discussions for config help.
- [ ] `SECURITY.md`.

---

## 7. Launch sequence

1. **Week -1:** polish README, record GIF, publish v0.3.0, write a blog post.
2. **Day 0:** Show HN ("Show HN: Local deep research that verifies its own citations").
3. **Day 0:** r/LocalLLaMA, r/selfhosted, r/opensource (follow each sub's rules).
4. **Day 1:** LinkedIn post + X thread with the GIF.
5. **Day 2:** submit to awesome lists and a newsletter or two.
6. **Week 1:** respond to every issue within 24h; ship a patch release.
7. **Week 2:** publish the benchmark post ("I measured 10 questions; here's where it fails").

**Acceptance:** 100+ stars in the first month is a reasonable target if the demo is good;
track installs (`pip` stats) and issues, not just stars.
