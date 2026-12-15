# Changelog

All notable changes to this project are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the project uses
[Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Added

- `dr doctor` — diagnoses Python, config, endpoint, models, search backend, disk, and paths.
- `dr init` — writes a validated `run.yaml` from flags or an interactive prompt.
- `dr models` — lists models exposed by the configured endpoint and maps them to roles.
- `dr export` — exports a completed run to PDF, DOCX, PPTX, or Markdown.
- Parallel search across sub-question queries (`concurrency.searches`).
- Thread-local SQLite connections with `busy_timeout` for safe concurrent writes.
- Generated configuration reference (`docs/config.md`) with a drift test.
- Docker image, compose stack with SearXNG, and `run.docker.yaml`.
- CI matrix (Linux/Windows, Python 3.11–3.13), package build check, release workflow.
- Community files: LICENSE, CONTRIBUTING, SECURITY, CODE_OF_CONDUCT, issue/PR templates.

### Changed

- Version bumped to 0.3.0.
- `pyproject.toml` now declares license, authors, classifiers, project URLs, and dev extras.
- The UI error message no longer points at a non-existent `ui` extra.

### Fixed

- Store connections are no longer shared across threads.

## [0.2.0] - 2026-12-10

### Added

- Phased pipeline (P0–P6), budget gate, SQLite ledger, LanceDB vector store.
- Planner, extractor, writer, verifier roles; quote checks; coverage report.
- Resume, stop, inspect, promote, projects, evaluate, and UI commands.
- Initial test suite.
