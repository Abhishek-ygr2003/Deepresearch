# P2 — Feature Backlog

MoSCoW for the road to v1.0. Each item names the module it touches.

---

## Must have (v1.0)

### Sources and ingestion

- [ ] **Local corpus ingestion** — `dr ingest ./papers/` (PDF, MD, TXT, HTML) into a project;
  same chunk/claim pipeline, `source_tier=1`. (`tools/fetch.py`, `phases/p4_digest.py`)
- [ ] **URL list ingestion** — `dr ingest --urls urls.txt`, skipping search. (`p2_find`)
- [ ] **RSS/Atom** — `search.feeds: []` adds recent items as candidates.
- [ ] **Sitemap/crawl mode** — bounded crawl of one domain, same-domain only.
- [ ] **YouTube transcripts** — fetch captions as a source (tier 4).
- [ ] **arXiv / PubMed / GitHub** connectors behind a `SourceConnector` protocol.

### Reports

- [ ] **Templates** — technical, executive, due-diligence, literature review (already
  `deliverable.kind` but only one writer).
- [ ] **Citation styles** — numeric, author-year, footnotes.
- [ ] **DOCX/PPTX/PDF** from CLI (exports exist; wire them to `dr export`).
- [ ] **Slide deck** — one section per slide, claims as speaker notes.
- [ ] **Executive summary** — 150-word abstract generated from supported claims only.
- [ ] **Contradiction report** — a dedicated table of contested claims with both sides.

### Corpus intelligence

- [ ] **`dr ask <run>`** — answer from the existing corpus, cite claim IDs, no new fetch.
- [ ] **Cross-project library search** — query promoted claims across projects.
- [ ] **Entity resolution** — merge aliases (company names, tickers) before graphing.
- [ ] **Claim dedup across runs** — reuse verified claims instead of re-extracting.
- [ ] **Contradiction detection across projects** — flag when a new claim opposes a library
  claim.

### Operations

- [ ] **API server** — `dr serve`: `POST /runs`, `GET /runs/{id}`, `GET /runs/{id}/report`,
  `GET /claims`, webhooks on completion. Reuse `web.py`'s FastAPI app.
- [ ] **Scheduled runs** — `dr schedule` writes a cron/Task Scheduler entry, or document
  GitHub Actions. (Do not build a daemon.)
- [ ] **Job queue in the UI** — currently one worker (`web.py:63`); support N queued runs.
- [ ] **Resume from phase** — `dr resume <id> --from p4`.
- [ ] **Cancel mid-call** — propagate a stop flag into the HTTP client.

### Quality

- [ ] **Prompt-injection defense** — mark source text as data, strip instruction-like spans,
  and test with a corpus of injected pages.
- [ ] **Quote verification hardening** — normalize Unicode, whitespace, hyphenation before
  the substring check.
- [ ] **Calibration report** — verifier confidence vs human labels (reuse IRM's approach).
- [ ] **Cost estimate** — show projected tokens/cost before a run starts.

---

## Should have (v1.x)

- [ ] **Multi-language** — language detection, translated quotes with original alongside,
  multilingual embeddings (`bge-m3`).
- [ ] **Incremental project updates** — `--update` already backfills; add "only new since
  date" and source-level TTLs.
- [ ] **Watch mode** — re-run when a folder or feed changes.
- [ ] **Plugin system** — entry points for `on_phase_start`, `on_source`, `on_claim`,
  `on_report`; a documented example plugin.
- [ ] **Custom scoring** — pluggable relevance/credibility functions.
- [ ] **Batch mode** — a CSV of questions → a folder of reports.
- [ ] **Audio summary** — TTS of the executive summary (optional extra).
- [ ] **Browser extension** — "send this page to dr" (feeds `dr ingest`).
- [ ] **Obsidian/Notion export** — markdown with backlinks to sources.

---

## Could have

- [ ] **Multi-user UI** with accounts and per-project ACLs.
- [ ] **Postgres backend** for teams.
- [ ] **S3/blob storage** for raw pages.
- [ ] **Kubernetes/Helm chart**.
- [ ] **Fine-tuned extractor/verifier** shipped as an optional adapter.
- [ ] **Decision-model verifier** (Kev-style) as an alternate P5 backend.
- [ ] **Mobile read-only view** of reports.
- [ ] **Slack/Telegram bot** — ask a question, get a report link.

---

## Won't have (explicitly out of scope)

- Cloud-hosted SaaS with your API keys.
- Autonomous web actions (forms, logins) — this is a research tool, not an agent.
- Legal/medical advice disclaimers beyond "not professional advice".
- Scraping behind paywalls or bypassing bot walls.

---

## Differentiators worth protecting

1. **Budget gate before dispatch** — rare and genuinely useful.
2. **Quote-backed claims with verifier verdicts** — most tools cite, few verify.
3. **Rejected-claims appendix** — shows what the evidence did *not* support.
4. **Full local ledger** — every call auditable.
5. **Coverage report** — why sources were dropped.
6. **Deterministic report assembly** — code builds structure, the model only writes prose.

Keep these in the README's first screen; they are the reason to choose `dr` over a wrapper
around a search API.
