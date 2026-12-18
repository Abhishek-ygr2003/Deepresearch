# P2 — Product Feature Backlog

This is the feature inventory, not a second release schedule. Work in release order from
`08-roadmap.md`; design details live in `02-architecture.md`, `03-performance-and-parallelism.md`,
`04-ux-and-customization.md`, and `06-quality-and-testing.md`.

## Must have before claiming competitive research quality

- [x] **Iterative gap filling (`v0.4.0`)** — `p5b_gaps.py` links planned subquestions to
  verified claims (`subquestion_id`, `run_page_subquestions`), identifies unresolved parts,
  and runs bounded follow-up searches while `BudgetGate` permits. Never loops on covered
  subquestions. *(Measured on frozen `3ed6cee`: every completed case covered its single subquestion on pass 1, so no follow-up pass executed; see `docs/benchmarks.md`.)*
- [x] **Source quality and diversity (`v0.4.0`)** — configurable source tiers
  (`src/dr/data/domain_tiers.yaml`), `quality.domain_allow/deny/tiers`, content-farm
  suppression (`deprioritize_patterns`), and coverage explanations.
- [x] **Claim normalization and contradiction handling (`v0.3.1` + `v0.4.0`)** — article/same-page
  variant normalization in `mark_contested`, tier-weighted confidence, and attributed
  contradiction-aware synthesis across distinct source domains.
- [x] **Robust retrieval and extraction (`v0.4.0`)** — Brave/Tavily/Exa/`composite`
  search adapters, region/language controls, `Retry-After` retries, per-domain fetching,
  and opt-in Playwright JS rendering (`dr-research[browser]`) under SSRF controls.
- [x] **Evaluation quality gate** — nDCG `<= 1.0` fixed in `v0.3.1`; `benchmark.jsonl`
  expanded to 20 reviewed cases + 5-case reviewed `holdout.jsonl` and both scored on frozen
  `3ed6cee` / `run.bench.yaml` in `v0.4.0` (published in `docs/benchmarks.md`). Still a
  small diagnostic set, not a like-for-like improvement claim over v0.3.0.
- [ ] **1-hop primary-source link following (`v0.5`)** — follow explicit authoritative
  PDF/primary-source citations inside high-value fetched articles within page budgets.

## Must have for a useful local research appliance

- [ ] **Local corpus ingestion** — ingest PDF, Markdown, text, and HTML files plus explicit
  URL lists through the same evidence/quote-verification pipeline.
- [ ] **Corpus-grounded `dr ask`** — answer from an existing run/library only, cite stored
  claim/source IDs, and clearly state when evidence is insufficient; no implicit web fetch.
- [ ] **Source connectors** — RSS/Atom, arXiv, PubMed, and selected public APIs behind a
  common connector contract; report provenance and update timestamps.
- [ ] **Useful report forms** — executive summary, technical report, literature review,
  and due-diligence layouts; numeric/author-year/footnote styles must preserve citation
  integrity.
- [ ] **Run operations** — resume at a safe checkpoint, cancel in-flight calls, compare
  runs, and back up/restore projects with integrity checks.

## Must have for shared and enterprise use

- [ ] **Durable queue and workers** — bounded concurrent jobs, heartbeat/recovery,
  idempotent submission, cancellation, and observability.
- [ ] **Authentication and authorization** — API keys or OIDC, roles, project ACLs, tenant
  scoping, revocation, per-tenant limits, and fail-closed remote binding.
- [ ] **Storage protocols** — preserve SQLite/LanceDB/filesystem as the zero-setup local
  profile; add enterprise database/vector/blob implementations only behind tested
  interfaces and explicit migration/backup plans.
- [ ] **Operations** — append-only audit events, metrics/traces without sensitive labels,
  health/readiness probes, retention policy, and deployment/upgrade guidance.
- [ ] **Security boundary** — shared SSRF/egress policy for fetch, browser fallback, and
  webhooks; tenant isolation; secret redaction; documented data-at-rest and network
  assumptions.

## Should have after core reliability

- [ ] Cross-project entity resolution and claim dedup with reviewable provenance.
- [ ] Bounded same-domain sitemap crawl and incremental source refresh.
- [ ] Batch research from CSV with per-question budgets and isolated outputs.
- [ ] A narrow connector/plugin API with versioning and permission boundaries.
- [ ] Optional graph exploration, collaboration, and integrations (for example Slack or
  note-taking exports) after API stability.

## Explicit non-goals

- Hosted SaaS that receives user research data or model credentials by default.
- Automated login, form submission, CAPTCHA solving, paywall bypass, or other access-control
  circumvention.
- Presenting `dr` as a replacement for expert review in legal, medical, or other high-stakes
  decisions.
- Adding Postgres, Redis, Kubernetes, or a browser runtime as requirements for local mode.

## Product invariants to protect

1. Budget reservations are checked before model dispatch.
2. Citations resolve to stored source material; quotes are verified against stored chunks.
3. Unsupported/rejected claims remain visible as rejected, not silently rewritten as facts.
4. Coverage explains why relevant pages/claims were missed or dropped.
5. Local mode remains usable without a server-side dependency stack.
