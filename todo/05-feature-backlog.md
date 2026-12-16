# P2 — Product Feature Backlog

This is the feature inventory, not a second release schedule. Work in release order from
`08-roadmap.md`; design details live in `02-architecture.md`, `03-performance-and-parallelism.md`,
`04-ux-and-customization.md`, and `06-quality-and-testing.md`.

## Must have before claiming competitive research quality

- [ ] **Iterative gap filling** — link planned subquestions to evidence/claims, identify
  unresolved parts after verification, and run bounded follow-up searches while budget
  remains. Never loop on a subquestion already adequately covered.
- [ ] **Source quality and diversity** — configurable source tiers and domain policy,
  primary-source preference, content-farm suppression, and visible explanations for
  ranking/exclusion. A domain reputation score is a heuristic, not evidence truth.
- [ ] **Claim normalization and contradiction handling** — normalize superficial article,
  punctuation, number/unit, and entity variants; flag genuine conflicts with source
  attribution and avoid claiming consensus from duplicate pages.
- [ ] **Robust retrieval and extraction** — search adapters, region/language controls,
  bounded retries, polite per-domain fetching, and opt-in JS rendering under SSRF controls.
- [ ] **Evaluation quality gate** — grow beyond the 10-case diagnostic benchmark, protect a
  holdout set, human-review labels, and publish controlled results and failure analysis.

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
