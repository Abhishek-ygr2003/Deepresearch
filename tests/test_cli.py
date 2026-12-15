import json
from types import SimpleNamespace

import pytest

from dr.cli import _run_config, cmd_research, main
from dr.config import load_config


def test_research_command_keeps_data_dir_optional(monkeypatch):
    seen = {}

    def fake_research(args):
        seen["data_dir"] = args.data_dir
        return 0

    monkeypatch.setattr("dr.cli.cmd_research", fake_research)

    assert main(["research", "-c", "run.yaml"]) == 0
    assert seen["data_dir"] is None


def test_other_commands_keep_default_data_dir(monkeypatch):
    seen = {}

    def fake_status(args):
        seen["data_dir"] = args.data_dir
        return 0

    monkeypatch.setattr("dr.cli.cmd_status", fake_status)

    assert main(["status"]) == 0
    assert seen["data_dir"] == "data"


@pytest.mark.parametrize("override", [None, "explicit-data"])
def test_research_uses_configured_data_dir_unless_overridden(monkeypatch, tmp_path, override):
    cfg = load_config(None)
    cfg.run.question = "question"
    cfg.paths.data_dir = str(tmp_path / "configured-data")
    seen = {}

    class FakeStore:
        def __init__(self, path):
            pass

        def new_run(self, project, question, config):
            return "run-id"

    def fake_project_paths(data_dir, project):
        seen["data_dir"] = data_dir
        return SimpleNamespace(db=tmp_path / "db.sqlite", out=tmp_path / "out")

    summary = {
        "status": "done",
        "run_id": "run-id",
        "project_dir": "out",
        "counts": {"fetched": 0, "duplicates": 0, "rejected": 0, "chunks": 0, "vectors": 0},
    }
    monkeypatch.setattr("dr.cli.load_config", lambda *args: cfg)
    monkeypatch.setattr("dr.cli.project_paths", fake_project_paths)
    monkeypatch.setattr("dr.cli.Store", FakeStore)
    monkeypatch.setattr("dr.cli.execute", lambda *args: summary)
    args = SimpleNamespace(
        config=None, overrides=[], question=None, project=None, update=False, data_dir=override
    )

    assert cmd_research(args) == 0
    assert seen["data_dir"] == (
        override if override else str(tmp_path / "configured-data")
    )


def test_saved_run_config_migrates_removed_fields():
    legacy = {
        "budget": {"max_depth": 2, "stop_mode": "auto"},
        "concurrency": {"llm_calls": 1},
        "quality": {"min_source_tier": 2, "require_citation": True},
    }

    with pytest.warns(UserWarning, match="Migrated saved run configuration"):
        cfg = _run_config({"config_json": json.dumps(legacy)})

    assert cfg.quality.max_source_tier == 2
    assert cfg.budget.max_subquestions == 20

