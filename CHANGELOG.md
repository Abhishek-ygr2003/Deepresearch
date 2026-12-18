# Changelog

All notable changes to this project are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the project uses
[Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [0.4.0] - 2026-12-18

### Added

- **Bounded iterative gap-filling loop** (`src/dr/phases/p5b_gaps.py`, pipeline pass
  loop, schema v3): per-subquestion verified-claim coverage is computed deterministically;
  unresolved subquestions trigger targeted follow-up queries through the planner model
  (`planner/gaps.md`) with heuristic fallback; one bounded find/fetch/digest/verify pass
  runs while `gap.max_passes`, `gap.max_queries_per_subquestion`, `gap.max_pages_per_pass`,
  page budget, and `BudgetGate.level() == 0` permit it. Follow-up queries are deduplicated
  against every prior query and persisted with `pass_no`; pages, claims, and queries carry
  pass/subquestion provenance; resume continues from the stored phase and pass without
  repeating completed phases. Reports and coverage explain unresolved subquestion gaps
  and never manufacture claims for zero-evidence runs.
- **Pluggable search backends** (`search.backend`: `auto`, `searxng`, `ddg`, `brave`,
  `tavily`, `exa`, `composite`): Brave/Tavily/Exa adapters read API keys from configurable
  environment variables, `composite` merges and deduplicates by canonical URL, language
  and region are configurable, and HTTP 429/503 responses retry with `Retry-After` and a
  per-backend minimum interval.
- **Configurable source tiers and anti-SEO scoring** (`src/dr/data/domain_tiers.yaml`,
  `quality.domain_tiers`, `quality.domain_allow`, `quality.deprioritize_patterns`): tier
  lists moved out of code; default content-farm patterns are tier 4 unless allowed.
- **Resilient fetching** (`fetch.*`): `Retry-After`/transient retries, per-domain
  concurrency and interval limiter, optional `robots.txt` check, and opt-in Playwright
  JS fallback (`dr-research[browser]`) for soft-blocked or JS-required pages under the
  same SSRF checks; CAPTCHAs and paywalls are never bypassed.
- **Tunable knobs** (`digest.*`, `verify.*`, `report.reasoning_effort`): chunk size and
  overlap, semantic-dedup threshold, embed batch budget, extraction batch/chunk/claim/
  quote limits, verifier batch limits, and writer reasoning effort moved into `Config`.
- **Contradiction-aware synthesis**: conflicting verified values from distinct source
  domains are stated with attribution and citations in the report prose, the writer
  prompt requires explicit comparison, and `coverage.md`/`run_manifest.json` record
  per-pass and per-subquestion coverage.
- **Benchmark and holdout**: `evals/benchmark.jsonl` expanded to 20 cases and
  `evals/holdout.jsonl` established with 5 disjoint cases. All 15 new labels were
  maintainer-reviewed against the cited authoritative publications on 2026-12-18 and
  corrected where wording or figures were imprecise (including electricity demand,
  renewables, population peak, air pollution, plastic waste, OECD tax, rabies, measles,
  and oil demand). Both sets were scored on frozen commit `3ed6cee` with `run.bench.yaml`
  (LM Studio Groot 19B, 125K context, isolated projects). The 20-case benchmark means are
  source recall 0.875, P@5 0.226, MRR 0.676, nDCG 0.702, claim recall 0.300, claim
  precision 0.016, claim F1 0.030, quote integrity 0.950 (19/19 runs with verified claims
  scored 1.00; `unep-plastic-waste` hit the 15-minute cap with 0 verified claims), and 32.2
  verified claims/run. The 5-case holdout means are source recall 0.500, nDCG 0.449, claim
  recall 0.100, quote integrity 1.000, and 30.8 verified claims/run. `docs/benchmarks.md`
  records per-case rows, the wall-clock stop, and the fact that the gap follow-up pass did
  not execute because every completed case met coverage on pass 1. These are small
  diagnostic sets, not a like-for-like improvement over the v0.3.0 baseline.

### Changed

- SQLite schema version 3 adds query `pass_no`/`status`, run-page `pass_no`, claims
  `subquestion_id`/`pass_no`, and the `run_page_subquestions` linkage table; legacy DBs
  migrate idempotently through `Store`/`dr migrate`.
- Version bumped to 0.4.0.
- Example LM Studio configs (`run.yaml`, `run.small.yaml`) target a 125K-context Groot load
  with larger extraction/verification batches (`digest.batch_chunks: 8`,
  `verify.max_claims_per_call: 32`, `verify.max_chunks_per_call: 12`).

### Fixed

- JSON-schema instructions for backends with `json_schema: false` (and the 400 schema
  retry path) are now merged into the leading system message instead of appended after
  the user message. Chat templates that require the system message at the start (for
  example Groot in LM Studio: "System message must be at the beginning") no longer reject
  planning, extraction, and verification requests with HTTP 400.
- `coverage.md` and `run_manifest.json` now record source-tier filtering decisions
  (`source_selection` event: tier counts, candidates filtered above
  `quality.max_source_tier`, domain-blocklist drops, and configured deny/allow lists) so
  ranking does not silently hide evidence.

## [0.3.1] - 2026-12-16

### Fixed

- Evaluator nDCG: each expected domain now counts once (best rank) and nDCG is capped at
  1.0. The published benchmark was recalculated on the stored run artifacts: `who-malaria-2023`
  1.50 → 1.00 and `who-obesity-2024` 1.43 → 1.00 (mean 0.81 → 0.72); every other metric is
  unchanged. This corrects a scoring defect — it is not a retrieval improvement.
- CLI closes every `Store` on all exit paths; `dr promote --to <project>` is honored;
  commands without `--data-dir` now fall back to `paths.data_dir` from `run.yaml`.
- Stale install hints corrected (`deepresearch` → `dr-research`, uvicorn hint) in `dr doctor`
  and CLI error messages.
- Planner fallback queries no longer inject a hardcoded "India" bias.
- Claim confidence is derived from source tier (0.85/0.75/0.60/0.45) and adjusted by the
  verifier verdict instead of a constant 0.6; contested flagging ignores article variants
  and duplicates from a single page.
- Webhook delivery reuses the fetch SSRF validator (`webhooks.allow_private`, default
  `false`); the health response uses an `endpoint` key (`lm_studio` kept as a deprecated
  alias) and the FastAPI app version comes from `__version__`.
- Default model IDs are neutral `local-model` placeholders instead of one developer's LM
  Studio models; `dr doctor` warns on unconfigured roles and `dr research` fails fast,
  listing configured models missing from the endpoint.

## [0.3.0] - 2026-12-16

### Added

- `dr doctor` — diagnoses Python, config, endpoint, models, search backend, disk, and paths.
- `dr init` — writes a validated `run.yaml` from flags or an interactive prompt, with
  presets for LM Studio, Ollama, vLLM, OpenAI, and OpenRouter.
- `dr models` — lists models exposed by the configured endpoint and maps them to roles.
- `dr export` — exports a completed run to PDF, DOCX, PPTX, or Markdown.
- `dr migrate` — validates config and upgrades project databases to the current schema.
- `dr prompts` — lists, shows, and exports packaged prompt files for customization.
- `dr serve --api-only` — serves the JSON API without the dashboard; optional
  `webhooks.urls` receive best-effort `run.finished` events recorded in run events.
- `src/dr/providers/` — `ChatBackend` protocol, capabilities, OpenAI-compatible backend,
  registry, and per-role endpoint/key/schema resolution. `models` accepts flat role
  strings or mapping-shaped roles (`{model, backend, base_url, api_key_env, json_schema}`)
  and a top-level `models.json_schema` toggle.
- Prompts moved to `src/dr/prompts/<role>/<task>.md`, with `prompts.dir` overrides and
  prompt source/hash identity in `run_manifest.json`.
- SQLite caches for chat responses and embeddings (`cache.enabled`, `--no-cache`);
  cache counters in manifests and cache entries in `dr status`.
- Cross-page embedding batches in P4 (6,000-token request budget).
- SQLite schema versioning via `PRAGMA user_version` (schema v2) with idempotent
  legacy-column/cache-table migrations.
- Fake in-process OpenAI-compatible model server with fault injection, golden fixture
  site/end-to-end test, prompt-injection fixture, and SSRF/path/SQL/secret security suite.
- MkDocs Material documentation site (`mkdocs.yml`, `docs/` pages, generated config
  reference) and a docs build job in CI.
- Parallel search across sub-question queries (`concurrency.searches`).
- Thread-local SQLite connections with `busy_timeout` for safe concurrent writes and
  atomic budget reservations with release on success/failure.
- Generated configuration reference (`docs/config.md`) with a drift test.
- Docker image, compose stack with SearXNG, and `run.docker.yaml`.
- Curated ten-case benchmark (`evals/benchmark.jsonl`) with authoritative domains and
  reviewed atomic claims, the `scripts/run_benchmark.py` driver, and
  `docs/benchmarks.md` for published numbers with hardware and exact commands.
- `examples/sample-run/` — unedited Ollama/Qwen3-8B output (report, coverage, graph,
  manifest) with a reproduction README.
- Dashboard media in `docs/media/` (workspace, report, evidence, graph, telemetry) and a
  looping GIF used in the README and docs home page.
- `docker` CI job that validates `docker compose config`, builds the image, runs
  `dr --help`/`dr init` inside it, starts the container, and probes `/api/health`.
- CI matrix (Linux/Windows, Python 3.11–3.13), package build check, release workflow.
- Community files: LICENSE, CONTRIBUTING, SECURITY, CODE_OF_CONDUCT, issue/PR templates.

### Changed

- Version bumped to 0.3.0.
- PyPI distribution renamed to `dr-research` (the `deepresearch` name was already taken);
  the import package and CLI remain `dr`.
- The dashboard reads the configured backend (`lmstudio`, `ollama`, `vllm`, `openai`,
  `openrouter`) instead of hard-coding "LM Studio" in the health chip and inference card.
- Full `ruff check` and `mypy src/dr` now pass and gate CI; pytest enforces 80% coverage
  (current ~83%, including optional export paths).
- `py.typed` ships with the package, and README carries CI/Python/license badges.
- `pyproject.toml` now declares license, authors, classifiers, project URLs, and dev extras.
- The UI error message no longer points at a non-existent `ui` extra.
- Extractor, verifier, and writer prompts explicitly treat source material as untrusted data.
- Config validation rejects embedded credentials in model/search/webhook URLs and
  non-HTTP(S) model endpoints.

### Fixed

- Store connections are no longer shared across threads.
- The dashboard shell and assets now revalidate (`Cache-Control: no-cache`) and asset URLs
  carry the package version, so UI edits no longer hide behind a stale browser cache.
- Embedding budget reservations are released on failure, so failed calls do not leak caps.
- API keys reflected in model error responses are scrubbed before raising or logging.
- `dr promote` rejects non-integer claim IDs cleanly (exit code 2).
- Golden E2E fixture pages/PDF are committed (ignore rules anchored, PDFs marked binary),
  fixing the Windows CI failure where the fixture site was silently absent.
- `dr resume`, `dr status <id>`, and `dr evaluate` exit cleanly when the run is missing.
- The writer's final fallback now returns the full six-value contract instead of five.

## [0.2.0] - 2026-12-10

### Added

- Phased pipeline (P0–P6), budget gate, SQLite ledger, LanceDB vector store.
- Planner, extractor, writer, verifier roles; quote checks; coverage report.
- Resume, stop, inspect, promote, projects, evaluate, and UI commands.
- Initial test suite.
