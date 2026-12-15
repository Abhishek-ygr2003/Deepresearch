# Roadmap — v0.3 → v1.0

Sizes: S ≤ 0.5 day, M ≤ 2 days, L ≤ 1 week. Each milestone ends with a tag, a changelog
entry, and a demo artifact.

---

## v0.3 — "Safe to publish" (2 weeks)

**Theme:** stop hiding the work; make the repo match reality.

- [ ] Commit + push the real tree (S)
- [ ] LICENSE, SECURITY, CONTRIBUTING, issue templates (S)
- [ ] CI matrix + coverage + ruff (M)
- [ ] Dockerfile + compose with SearXNG (M)
- [ ] `examples/sample-run/` + 60s GIF (M)
- [ ] Provider abstraction + Ollama preset (L)
- [ ] SQLite thread safety + budget reservations (M)
- [ ] Parallel search (M)
- [ ] Bigger embedding batches + caches (M)
- [ ] README rewrite + truthful numbers (M)

**Exit:** a stranger installs from a clean machine and gets a report; CI is green.

---

## v0.4 — "Anyone can configure it" (2 weeks)

**Theme:** remove the need to read source to run it.

- [ ] `dr init`, `dr doctor`, `dr models` (L)
- [ ] Config v2 with the surface in `04-ux-and-customization.md` (L)
- [ ] Presets: quick, balanced, deep, legal, market (M)
- [ ] Generated config reference + drift test (M)
- [ ] Prompt files + `dr prompts` (M)
- [ ] Error codes + `docs/errors.md` (M)
- [ ] Progress UI (rich) + `--json` events (M)

**Exit:** a non-Python user configures a run without editing code.

---

## v0.5 — "Fast and inspectable" (3 weeks)

**Theme:** throughput and observability.

- [ ] Parallel LLM stages behind a capability flag (L)
- [ ] `dr bench` + published numbers (M)
- [ ] `dr serve` API + webhooks (L)
- [ ] UI: settings editor, run comparison, claim explorer, live log (L)
- [ ] `dr export` for pdf/docx/pptx (M)
- [ ] `dr ask` over an existing corpus (M)

**Exit:** a 45-minute run finishes in ~25 minutes on a concurrent backend; API drives a run.

---

## v0.6 — "Extensible" (3 weeks)

**Theme:** let other people build on it.

- [ ] Plugin system + example plugin (L)
- [ ] Source connectors: local files, RSS, arXiv, YouTube (L)
- [ ] `dr ingest` for PDFs/URLs (M)
- [ ] Cross-project library search + entity resolution (M)
- [ ] Multi-language (M)
- [ ] Docs site with search (M)

**Exit:** a third-party plugin and a local-corpus example both work.

---

## v1.0 — "Stable" (3 weeks)

**Theme:** freeze what matters, prove it.

- [ ] Config schema frozen + `dr migrate` (M)
- [ ] DB migrations + upgrade test from 0.2.0 (M)
- [ ] Security review + SSRF/prompt-injection suite (L)
- [ ] Coverage ≥ 85%, mypy clean on core (M)
- [ ] 10-question public benchmark with published metrics (M)
- [ ] PyPI + Docker image + docs site (M)
- [ ] Launch post + demo video (M)

**Exit:** semver promise, reproducible benchmark, one-command install on three OSes.

---

## Sequencing logic

1. **Correctness before speed** — SQLite and budget reservations precede parallel LLM calls.
2. **Distribution before features** — a polished v0.3 gets users; features without users are
   wasted.
3. **Config before plugins** — plugins need a stable config and service layer.
4. **Benchmarks before optimization claims** — never publish a speedup without a harness.

---

## What to defer

- Multi-user UI, Postgres, Kubernetes — only if a paying customer asks.
- Fine-tuned models — only after the prompt/config surface is stable.
- Mobile app — no.
- Cloud hosting — contradicts the local-first positioning.

---

## Success metrics

| Metric | v0.3 | v1.0 |
|---|---|---|
| Clean-machine setup time | 30 min | 10 min |
| Quick run wall clock | 8 min | 6 min |
| Full run wall clock (concurrent backend) | 45 min | 25 min |
| Tests | 115 | 250+ |
| Coverage | ~60% | 85% |
| Stars | 0 | 250 |
| External contributors | 0 | 3 |
| Reproducible benchmark | no | yes |
