# P0 — Release Blockers

Nothing below is optional. A stranger cannot use, trust, or cite the project until these
are done.

---

## 1. Commit and publish the real state

**Problem:** GitHub has one commit (`6fc5e6b`, 2026-12-10). The working tree has 24 modified
and 25 untracked files, including the entire web UI, verifier, synthesis, exports, evals,
telemetry, and 17 test files. Anyone visiting the repo sees a much smaller project.

**Do**

- [ ] Commit in logical groups (S each):
  1. `feat: verifier + synthesis (p5, p6, report/)`
  2. `feat: web UI (web.py, web/)`
  3. `feat: exports + telemetry + reranker`
  4. `feat: evaluation harness + benchmark template`
  5. `test: expand suite to 115 tests`
  6. `docs: README, run.small.yaml, examples`
- [ ] Push to `main`.
- [ ] Verify the GitHub README renders correctly (no broken relative links).

**Acceptance:** `git status --short` is empty; the GitHub tree contains `src/dr/web/`,
`src/dr/report/synth.py`, `evals/`, and `tests/test_web.py`.

---

## 2. License

**Problem:** no `LICENSE` file. Without one, nobody may legally reuse the code.

- [ ] Add `LICENSE` — MIT for maximum adoption, Apache-2.0 if you want a patent grant.
- [ ] Add the license field to `pyproject.toml` (`license = {text = "MIT"}`).
- [ ] Add a short "License" section to the README.
- [ ] Confirm every bundled asset (fonts, JS) is compatible.

**Acceptance:** GitHub shows the license badge; `pip show deepresearch` prints it.

---

## 3. CI

**Problem:** no `.github/`. Regressions are invisible.

- [ ] `.github/workflows/ci.yml`:
  - matrix: Python 3.11, 3.12, 3.13 × ubuntu-latest, windows-latest
  - steps: checkout → setup-python → `pip install -e ".[test]"` → `ruff check .` →
    `pytest -q --cov=dr --cov-report=xml`
  - cache pip
- [ ] `.github/workflows/release.yml` on tag `v*`: build sdist+wheel, publish to PyPI
  (trusted publishing), attach artifacts.
- [ ] Add status badge to README.

**Acceptance:** a deliberately broken test fails CI on all six jobs; a tag publishes.

---

## 4. Packaging correctness

- [ ] `pip install .` in a clean venv, then `dr --help` and `python -c "import dr"`.
- [ ] Verify `package-data` ships `web/*.html|css|js` (already declared — test it from the
  wheel, not the source tree).
- [ ] Add `[project.urls]` (Homepage, Repository, Issues, Changelog).
- [ ] Add `[project.optional-dependencies] all = [...]` and a `ui` extra (the CLI message
  says "install the 'ui' extra" but no such extra exists — see `cli.py:292`).
- [ ] Pin lower bounds, not exact versions; test the oldest supported versions once.
- [ ] Add `py.typed` if you want type-checking consumers.

**Acceptance:** `python -m build && pip install dist/*.whl` in a fresh venv runs
`dr research -c run.small.yaml --help` and serves `dr ui`.

---

## 5. Docker

**Problem:** the only setup path assumes Python + LM Studio + optional Docker for SearXNG.

- [ ] `Dockerfile` (multi-stage, non-root user, `dr` entrypoint).
- [ ] `docker-compose.yml` with `dr` + `searxng` + a named volume for `data/`.
- [ ] Document that the model endpoint must be reachable from the container
  (`host.docker.internal:1234` on Windows/macOS; `--add-host` on Linux).
- [ ] `.dockerignore`.

**Acceptance:** `docker compose up` → open `http://localhost:8765` → run the quick profile.

---

## 6. Demo artifact

**Problem:** no visual proof. Recruiters and buyers won't run a 45-minute pipeline to see it.

- [ ] Commit `examples/sample-run/` with `report.md`, `coverage.md`, `graph.svg`,
  `run_manifest.json` from a real 8-minute `run.small.yaml` run on a public question.
- [ ] Record a 60s GIF: `dr research` → live phase logs → report tab → claim quote popover.
- [ ] Add screenshots to `docs/media/` (run list, budget panel, claim explorer, graph).
- [ ] Add a "What the output looks like" section at the top of the README.

**Acceptance:** a reader understands the product in 20 seconds without installing anything.

---

## 7. Truthful docs

- [ ] Portfolio says "35 unit tests"; actual is 115. Fix the copy.
- [ ] README claims "no external LLM APIs" — true, but add the exact supported backends
  after the provider work (see `02-architecture.md`).
- [ ] Document the real hardware floor: 16 GB RAM, model sizes, expected runtime.
- [ ] Add a "Limitations" section: English-centric, LM Studio serializes inference,
  single-user UI, no auth by default.

**Acceptance:** every number in README/portfolio can be reproduced by a command in the repo.

---

## 8. Security baseline

- [ ] Run `pip-audit` and `bandit -r src/`; fix or document findings.
- [ ] Confirm the SSRF guard covers IPv6, DNS rebinding, and redirect chains
  (`tools/fetch.py` — add tests).
- [ ] Redact API keys and absolute paths from logs and `run_manifest.json`.
- [ ] Add `SECURITY.md` with a disclosure address.
- [ ] Document that the UI is loopback-only and has no auth.

**Acceptance:** `bandit` clean except documented false positives; SSRF test suite passes.
