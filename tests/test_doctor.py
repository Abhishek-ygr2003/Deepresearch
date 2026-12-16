"""`dr doctor` checks: each diagnostic and its human/JSON rendering."""

from __future__ import annotations

import sqlite3
from types import SimpleNamespace

import httpx

import dr.doctor as doctor
from dr.config import load_config
from dr.doctor import (
    FAIL,
    OK,
    WARN,
    Check,
    check_data_dir,
    check_endpoint,
    check_optional_deps,
    check_projects,
    check_python,
    check_search,
    format_checks,
    run_checks,
    summarize,
)
from dr.llm import LLMError
from dr.projects import project_paths


def _cfg():
    return load_config(None)


def test_python_and_data_dir_checks(tmp_path):
    assert check_python().status == OK

    assert check_data_dir(tmp_path / "data").status == OK

    blocking_file = tmp_path / "not-a-dir"
    blocking_file.write_text("x", encoding="utf-8")
    failed = check_data_dir(blocking_file)
    assert failed.status == FAIL
    assert "Choose a writable" in failed.fix


def test_endpoint_check_reports_available_and_missing_roles(monkeypatch):
    cfg = _cfg()
    models = [cfg.models.planner, cfg.models.extractor, cfg.models.writer,
              cfg.models.verifier, cfg.models.embedder]
    closed = []

    class FakeLLM:
        def __init__(self, models_cfg):
            self.models_cfg = models_cfg

        def models(self):
            return models

        def close(self):
            closed.append(True)

    monkeypatch.setattr("dr.llm.LLM", FakeLLM)
    checks = check_endpoint(cfg)
    assert [check.status for check in checks] == [OK, OK]
    assert closed == [True]

    monkeypatch.setattr("dr.llm.LLM", lambda cfg: SimpleNamespace(
        models=lambda: models[:-1], close=lambda: closed.append(True)))
    checks = check_endpoint(cfg)
    assert checks[0].status == OK
    assert checks[1].status == WARN
    assert "embedder=" in checks[1].detail

    class BrokenLLM:
        def __init__(self, models_cfg):
            pass

        def models(self):
            raise LLMError("connection refused")

        def close(self):
            closed.append(True)

    monkeypatch.setattr("dr.llm.LLM", BrokenLLM)
    checks = check_endpoint(cfg)
    assert checks[0].status == FAIL
    assert "connection refused" in checks[0].detail
    assert cfg.models.base_url in checks[0].fix


def test_search_check_covers_configured_and_auto_backends(monkeypatch):
    cfg = _cfg()
    cfg.search.backend = "ddg"
    assert check_search(cfg).status == OK

    ok = httpx.Response(200, text='{"results": []}',
                        request=httpx.Request("GET", "http://searx/search"))
    monkeypatch.setattr("httpx.get", lambda *args, **kwargs: ok)
    cfg.search.backend = "auto"
    assert check_search(cfg).status == OK

    bad = httpx.Response(500, text="broken", request=httpx.Request("GET", "http://searx/search"))
    monkeypatch.setattr("httpx.get", lambda *args, **kwargs: bad)
    auto = check_search(cfg)
    assert auto.status == WARN
    assert "falling back" in auto.detail

    cfg.search.backend = "searxng"
    assert check_search(cfg).status == FAIL

    def offline(*args, **kwargs):
        raise httpx.ConnectError("offline")

    monkeypatch.setattr("httpx.get", offline)
    assert check_search(cfg).status == FAIL
    cfg.search.backend = "auto"
    assert check_search(cfg).status == WARN


def test_optional_dependency_checks_reflect_imports_and_config(monkeypatch):
    cfg = _cfg()

    monkeypatch.setattr(
        doctor, "importlib", SimpleNamespace(import_module=lambda name: object())
    )
    checks = check_optional_deps(cfg)
    assert [check.status for check in checks] == [OK, OK]

    def missing(name):
        raise ImportError(name)

    monkeypatch.setattr(
        doctor, "importlib", SimpleNamespace(import_module=missing)
    )
    cfg.models.reranker = "local/model"
    cfg.models.api_key_env = "DR_DOCTOR_MISSING_KEY"
    monkeypatch.delenv(cfg.models.api_key_env, raising=False)
    checks = check_optional_deps(cfg)
    statuses = {check.name: check.status for check in checks}
    assert statuses["vector store"] == FAIL
    assert statuses["exports"] == WARN
    assert statuses["reranker"] == WARN
    assert statuses["api key"] == WARN
    fixes = {check.name: check.fix for check in checks}
    assert "dr-research" in fixes["vector store"]
    assert "dr-research[exports]" in fixes["exports"]
    assert "dr-research[rerank]" in fixes["reranker"]
    assert "deepresearch" not in " ".join(fixes.values())


def test_default_model_config_warns_without_dev_specific_ids():
    check = doctor.check_model_config(_cfg())
    assert check.status == WARN
    assert "placeholder" in check.detail
    assert "dr models" in check.fix


def test_project_checks_report_healthy_and_corrupt_databases(tmp_path):
    paths = project_paths(tmp_path / "data", "doctor")
    with sqlite3.connect(paths.db) as conn:
        conn.execute("CREATE TABLE t (id INTEGER)")
    healthy = check_projects(tmp_path / "data")
    assert healthy[0].status == OK
    assert "1 project database" in healthy[0].detail

    paths.db.write_bytes(b"not a sqlite database")
    broken = check_projects(tmp_path / "data")
    assert any(check.status == FAIL for check in broken[1:])


def test_format_and_summary_render_fixes_only_for_problems():
    checks = [
        Check("python", OK, "3.12.4"),
        Check("model endpoint", FAIL, "refused", "start LM Studio"),
        Check("exports", WARN, "missing", "install the extra"),
    ]

    rendered = format_checks(checks)
    assert "[ok  ] python" in rendered
    assert "fix: start LM Studio" in rendered
    assert "fix: install the extra" in rendered
    assert "fix: 3.12.4" not in rendered

    summary = summarize(checks)
    assert summary["ok"] == 1
    assert summary["warn"] == 1
    assert summary["fail"] == 1
    assert summary["checks"][1]["name"] == "model endpoint"


def test_offline_run_skips_network_probes(tmp_path):
    cfg = _cfg()
    checks = run_checks(cfg, tmp_path / "data", probe=False)
    names = [check.name for check in checks]
    assert names[:2] == ["python", "data directory"]
    assert "model endpoint" not in names
    assert "search backend" not in names
    assert summarize(checks)["fail"] in (0, 1)  # exports may be absent in a dev venv
