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

        def close(self):
            pass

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


def test_status_reads_data_dir_from_run_yaml(tmp_path, monkeypatch):
    configured = tmp_path / "configured-data"
    (tmp_path / "run.yaml").write_text(
        f"paths:\n  data_dir: {configured.as_posix()}\n", encoding="utf-8"
    )
    monkeypatch.chdir(tmp_path)
    seen = {}

    def fake_status(args):
        seen["data_dir"] = args.data_dir
        return 0

    monkeypatch.setattr("dr.cli.cmd_status", fake_status)
    assert main(["status"]) == 0
    assert seen["data_dir"] is not None
    from pathlib import Path
    assert Path(seen["data_dir"]) == configured


def test_promote_to_custom_target_creates_that_project_db(tmp_path, capsys):
    from dr.projects import project_paths
    from dr.store import Store

    data_dir = tmp_path / "data"
    source = project_paths(str(data_dir), "source")
    store = Store(source.db)
    run_id = store.new_run("source", "question", {})
    store.conn.execute(
        "INSERT INTO claims (project, run_id, subject, predicate, object, quote,"
        " evidence_id, status, contested, created_at) VALUES"
        " ('source', ?, 'Factorial', 'launched', '40Ah battery', 'quote',"
        "  'EV-00001', 'verified', 0, ?)",
        (run_id, store.now()),
    )
    claim_id = store.conn.execute("SELECT last_insert_rowid()").fetchone()[0]
    store.conn.commit()
    store.close()

    code = main([
        "--data-dir", str(data_dir), "promote", str(claim_id),
        "--from", "source", "--to", "custom_lib",
    ])
    assert code == 0
    target = project_paths(str(data_dir), "custom_lib")
    store = Store(target.db)
    try:
        count = store.conn.execute("SELECT COUNT(*) FROM claims").fetchone()[0]
    finally:
        store.close()
    assert count == 1
    assert not (data_dir / "library" / "db.sqlite").exists()
    assert "promoted 1 claim(s)" in capsys.readouterr().out


def test_cli_commands_close_store_connections(tmp_path, monkeypatch, capsys):
    import dr.cli as cli_module
    from dr.projects import project_paths
    from dr.store import Store as RealStore

    data_dir = tmp_path / "data"
    paths = project_paths(str(data_dir), "demo")
    real = RealStore(paths.db)
    run_id = real.new_run("demo", "A test question?", {})
    real.close()
    opened = []
    closed = []

    class TrackingStore(RealStore):
        def __init__(self, path):
            super().__init__(path)
            opened.append(path)

        def close(self):
            closed.append(self)
            super().close()

    summary = {
        "status": "done",
        "run_id": run_id,
        "project_dir": "out",
        "counts": {"fetched": 0, "duplicates": 0, "rejected": 0, "chunks": 0, "vectors": 0},
    }
    monkeypatch.setattr(cli_module, "Store", TrackingStore)
    monkeypatch.setattr(cli_module, "execute", lambda *args, **kwargs: summary)
    for argv in (
        ["--data-dir", str(data_dir), "status", run_id],
        ["--data-dir", str(data_dir), "inspect", run_id],
        ["--data-dir", str(data_dir), "stop", run_id],
        ["--data-dir", str(data_dir), "projects"],
        ["--data-dir", str(data_dir), "resume", run_id],
    ):
        assert cli_module.main(argv) == 0
    capsys.readouterr()
    assert opened
    assert len(opened) == len(closed)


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

