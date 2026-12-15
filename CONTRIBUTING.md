# Contributing

Thanks for taking the time to improve `dr`.

## Development setup

```bash
python -m venv .venv
source .venv/bin/activate        # Windows: .\.venv\Scripts\Activate.ps1
pip install -e ".[test,dev]"
python -m pytest -q
```

You do not need a model or a search backend to run the test suite: every test is
model-free and network-free.

## Before opening a pull request

1. `pytest -q` passes.
2. `ruff check src tests` passes for the rules configured in `pyproject.toml`.
3. New behaviour has a test. Bug fixes include a regression test.
4. User-facing changes update the README or `docs/`.
5. `CHANGELOG.md` has an entry under "Unreleased".

## Design rules

- **Code owns truth.** The model proposes; deterministic code decides statuses, citations,
  budgets, and report structure.
- **Estimate before dispatch.** Any new model or fetch call must go through the budget gate.
- **Degrade, don't crash.** A missing vector store, reranker, or search backend should be
  logged and worked around.
- **No secrets in config.** Read credentials from environment variables.
- **Every claim needs a quote.** Do not add a path that writes a claim without one.

## Commit style

Short imperative subject, optional body explaining the trade-off. Examples:

```
fix: keep the budget gate thread-safe under parallel verification
feat: add dr doctor for setup diagnostics
docs: explain why the verifier batches claims per chunk
```

## Reporting bugs

Open an issue with:

- `dr --version` and Python version
- the command you ran (redact paths and keys)
- the full traceback
- `dr doctor` output if the problem is setup-related

## Security

Do not open a public issue for a vulnerability. See `SECURITY.md`.
