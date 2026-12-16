# Changelog

All notable changes to this project are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the project uses
[Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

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
