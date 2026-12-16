"""`dr doctor` — diagnose the ten failures that stop a first run."""

from __future__ import annotations

import importlib
import os
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .config import Config
from .projects import list_projects

OK = "ok"
WARN = "warn"
FAIL = "fail"


@dataclass
class Check:
    name: str
    status: str
    detail: str
    fix: str = ""


def check_python() -> Check:
    version = sys.version_info
    label = f"{version.major}.{version.minor}.{version.micro}"
    if version < (3, 11):
        return Check("python", FAIL, label, "Install Python 3.11 or newer.")
    return Check("python", OK, label)


def check_data_dir(data_dir: str | Path) -> Check:
    path = Path(data_dir)
    try:
        path.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=path, prefix=".dr-write-", delete=True):
            pass
    except OSError as exc:
        return Check("data directory", FAIL, f"{path}: {exc}",
                     "Choose a writable paths.data_dir or pass --data-dir.")
    return Check("data directory", OK, str(path.resolve()))


def check_endpoint(cfg: Config, timeout: float = 5.0) -> list[Check]:
    from .llm import LLM, LLMError

    llm = LLM(cfg.models)
    try:
        models = llm.models()
    except LLMError as exc:
        return [Check(
            "model endpoint", FAIL, str(exc),
            f"Start the backend or set models.base_url (currently {cfg.models.base_url}).",
        )]
    finally:
        llm.close()

    checks = [Check("model endpoint", OK,
                    f"{len(models)} model(s) at {cfg.models.base_url}")]
    roles = {
        "planner": cfg.models.planner,
        "extractor": cfg.models.extractor,
        "writer": cfg.models.writer,
        "verifier": cfg.models.verifier,
        "embedder": cfg.models.embedder,
    }
    available = set(models)
    missing = [f"{role}={model}" for role, model in roles.items() if model not in available]
    if missing:
        checks.append(Check(
            "model roles", WARN, "missing: " + ", ".join(missing),
            "Load these models or update the role mapping in run.yaml. `dr models` lists "
            "endpoint IDs; `dr init` writes a matching config.",
        ))
    else:
        checks.append(Check("model roles", OK, "all five roles are present"))
    return checks


def check_search(cfg: Config, timeout: float = 3.0) -> Check:
    import httpx

    if cfg.search.backend == "ddg":
        return Check("search backend", OK, "DuckDuckGo HTML (no local service)")
    url = f"{cfg.search.searxng_url.rstrip('/')}/search"
    try:
        response = httpx.get(
            url, params={"q": "test", "format": "json"}, timeout=timeout
        )
        if response.status_code == 200 and "results" in response.text:
            return Check("search backend", OK, f"SearXNG at {cfg.search.searxng_url}")
        detail = f"SearXNG answered HTTP {response.status_code}"
    except httpx.HTTPError as exc:
        detail = f"SearXNG unreachable: {exc}"
    if cfg.search.backend == "auto":
        return Check("search backend", WARN, detail + "; falling back to DuckDuckGo",
                     "Start SearXNG (docker compose up -d) or set search.backend: ddg.")
    return Check("search backend", FAIL, detail,
                 "Start SearXNG or set search.backend: ddg.")


def check_model_config(cfg: Config) -> Check:
    roles = {
        "planner": cfg.models.planner,
        "extractor": cfg.models.extractor,
        "writer": cfg.models.writer,
        "verifier": cfg.models.verifier,
        "embedder": cfg.models.embedder,
    }
    unconfigured = [role for role, model in roles.items()
                    if not model or model == "local-model"]
    if unconfigured:
        return Check(
            "model config", WARN,
            "using placeholder model IDs for: " + ", ".join(unconfigured),
            "Run `dr init -c run.yaml` or `dr models` to list endpoint IDs, then set "
            "models.planner/extractor/writer/verifier/embedder in run.yaml.",
        )
    return Check("model config", OK, "all model roles are configured")


def check_optional_deps(cfg: Config) -> list[Check]:
    checks: list[Check] = []

    def can_import(module: str) -> bool:
        try:
            importlib.import_module(module)
            return True
        except ImportError:
            return False

    checks.append(
        Check("vector store", OK, "lancedb available")
        if can_import("lancedb")
        else Check("vector store", FAIL, "lancedb is not installed",
                   'pip install "dr-research" (lancedb is a core dependency).')
    )
    exports_ok = all(can_import(name) for name in ("reportlab", "docx", "pptx"))
    checks.append(
        Check("exports", OK, "PDF, DOCX, and PPTX available")
        if exports_ok
        else Check("exports", WARN, "PDF/DOCX/PPTX export is unavailable",
                   'pip install "dr-research[exports]"')
    )
    if cfg.models.reranker:
        checks.append(
            Check("reranker", OK, f"sentence-transformers available for {cfg.models.reranker}")
            if can_import("sentence_transformers")
            else Check("reranker", WARN, "models.reranker is set but sentence-transformers is missing",
                       'pip install "dr-research[rerank]" or clear models.reranker.')
        )
    if cfg.models.api_key_env and not os.environ.get(cfg.models.api_key_env):
        checks.append(Check(
            "api key", WARN, f"{cfg.models.api_key_env} is not set",
            f"Export {cfg.models.api_key_env} before running, or clear models.api_key_env.",
        ))
    return checks


def check_projects(data_dir: str | Path) -> list[Check]:
    checks: list[Check] = []
    projects = [p for p in list_projects(str(data_dir)) if p.db.exists()]
    checks.append(Check("projects", OK, f"{len(projects)} project database(s)"))
    for paths in projects:
        try:
            import sqlite3
            from contextlib import closing

            with closing(sqlite3.connect(paths.db)) as conn:
                result = conn.execute("PRAGMA integrity_check").fetchone()[0]
            if result != "ok":
                checks.append(Check(f"db:{paths.name}", FAIL, str(result),
                                    "Back up the project and rebuild it from raw/ if needed."))
        except sqlite3.Error as exc:
            checks.append(Check(f"db:{paths.name}", FAIL, str(exc),
                                "The database is unreadable; restore it from a backup."))
    return checks


def run_checks(cfg: Config, data_dir: str | Path, *, probe: bool = True) -> list[Check]:
    checks = [check_python(), check_data_dir(data_dir), check_model_config(cfg)]
    if probe:
        checks.extend(check_endpoint(cfg))
        checks.append(check_search(cfg))
    checks.extend(check_optional_deps(cfg))
    checks.extend(check_projects(data_dir))
    return checks


def format_checks(checks: list[Check]) -> str:
    width = max((len(check.name) for check in checks), default=0)
    lines = []
    for check in checks:
        lines.append(f"[{check.status:4}] {check.name:<{width}}  {check.detail}")
        if check.fix and check.status != OK:
            lines.append(f"         fix: {check.fix}")
    return "\n".join(lines)


def summarize(checks: list[Check]) -> dict[str, Any]:
    counts = {OK: 0, WARN: 0, FAIL: 0}
    for check in checks:
        counts[check.status] = counts.get(check.status, 0) + 1
    return {"ok": counts[OK], "warn": counts[WARN], "fail": counts[FAIL],
            "checks": [check.__dict__ for check in checks]}
