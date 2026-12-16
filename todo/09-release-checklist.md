# Release Checklist

Copy this into the release PR. Every box must be checked or explicitly waived with a reason.

---

## Before tagging

### Code

- [ ] `git status` clean; branch up to date with `main`
- [ ] `python -m pytest -q` — all green
- [ ] `ruff check .` and `ruff format --check .`
- [ ] `mypy src/dr` (no new errors)
- [ ] `bandit -r src/` reviewed
- [ ] `pip-audit` reviewed
- [ ] No `TODO`/`FIXME` added without an issue link
- [ ] No secrets, tokens, or personal paths in the diff

### Behavior

- [ ] `run.small.yaml` completes end-to-end on a clean project
- [ ] `run.yaml` (full) completes or stops cleanly at budget
- [ ] Resume from each phase works (`--from p4`, `--from p5`, `--from p6`)
- [ ] Stop request is honored at a phase boundary
- [ ] Budget cap triggers a report, not a crash
- [ ] A missing model / dead endpoint produces a clear error
- [ ] UI: start, monitor, stop, delete, export
- [ ] Export: md, pdf, docx, pptx (if extra installed)

### Compatibility

- [ ] Python 3.11, 3.12, 3.13 on Linux and Windows
- [ ] Old database from the previous release opens and migrates
- [ ] Old `run.yaml` loads or migrates with a warning
- [ ] LM Studio + Ollama (or vLLM) both work
- [ ] SearXNG up and down (DDG fallback) both work

### Docs

- [ ] README quickstart tested from scratch
- [ ] `docs/config.md` regenerated; drift test passes
- [ ] CHANGELOG entry written (Added / Changed / Fixed / Removed)
- [ ] Version bumped in `pyproject.toml` and `dr/__init__.py`
- [ ] Screenshots/GIF reflect the current UI
- [ ] Sample report regenerated if output changed

### Packaging

- [ ] `python -m build` succeeds
- [ ] Wheel installs in a fresh venv; `dr --help` works
- [ ] Web assets present in the wheel
- [ ] Docker image builds and runs
- [x] `pip install dr-research==0.3.0` from PyPI works (published via trusted publishing; verified on the JSON API)

---

## Tag and publish

- [ ] Tag `v<version>` (signed if possible)
- [ ] Push tag; release workflow publishes to PyPI
- [ ] Create GitHub Release with notes and artifacts
- [ ] Push Docker tag `:<version>` and `:latest`
- [ ] Update docs site
- [ ] Announce: LinkedIn, X, relevant subreddits/Discords
- [ ] Open a "post-release" issue for anything deferred

---

## After release (48h)

- [ ] Watch issues and CI on `main`
- [ ] Reproduce any reported install failure on a clean VM
- [ ] Ship a patch release within a week if needed
- [ ] Update the roadmap with what slipped
