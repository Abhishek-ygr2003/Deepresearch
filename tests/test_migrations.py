"""SQLite schema versioning, migrations, and `dr migrate`."""

import json
import sqlite3

from dr import cli
from dr.init_cmd import build_config, write_config
from dr.projects import project_paths
from dr.store import Store, database_schema_version, migrate_database

VERSION = 3


def _user_version(path, version):
    conn = sqlite3.connect(path)
    try:
        conn.execute(f"PRAGMA user_version = {int(version)}")
        conn.commit()
    finally:
        conn.close()


def test_new_store_sets_schema_version_and_tables(tmp_path):
    db = tmp_path / "new.sqlite"
    assert database_schema_version(db) == 0
    store = Store(db)
    try:
        assert store.schema_version == VERSION
        assert database_schema_version(db) == VERSION
        assert store.conn.execute("PRAGMA user_version").fetchone()[0] == VERSION
        assert store.cache_stats() == {
            "llm_entries": 0, "llm_hits": 0, "embedding_entries": 0,
        }
        tables = {
            row["name"]
            for row in store.conn.execute("SELECT name FROM sqlite_master WHERE type='table'")
        }
        assert "run_page_subquestions" in tables
    finally:
        store.close()


def test_reopening_current_store_applies_no_migrations(tmp_path):
    db = tmp_path / "current.sqlite"
    store = Store(db)
    store.close()
    again = Store(db)
    try:
        assert again.migrations_applied == []
        assert again.schema_version == VERSION
    finally:
        again.close()
    result = migrate_database(db)
    assert result["from"] == VERSION
    assert result["to"] == VERSION
    assert result["changed"] is False
    assert result["migrations"] == []


def test_migrate_database_upgrades_legacy_database_idempotently(tmp_path):
    db = tmp_path / "legacy.sqlite"
    store = Store(db)
    store.close()
    conn = sqlite3.connect(db)
    try:
        conn.executescript("DROP TABLE llm_cache; DROP TABLE embedding_cache;")
        conn.execute("PRAGMA user_version = 0")
        conn.commit()
    finally:
        conn.close()
    assert database_schema_version(db) == 0

    first = migrate_database(db)
    assert first["from"] == 0
    assert first["to"] == VERSION
    assert first["changed"] is True
    assert first["migrations"]
    assert database_schema_version(db) == VERSION

    second = migrate_database(db)
    assert second["changed"] is False
    assert second["from"] == second["to"] == VERSION
    assert second["migrations"] == []

    store = Store(db)
    try:
        tables = {
            row["name"]
            for row in store.conn.execute("SELECT name FROM sqlite_master WHERE type='table'")
        }
        assert {"llm_cache", "embedding_cache", "run_page_subquestions"} <= tables
    finally:
        store.close()


def test_migrate_database_creates_missing_database(tmp_path):
    db = tmp_path / "fresh.sqlite"
    result = migrate_database(db)
    assert result["created"] is True
    assert result["from"] == 0
    assert result["to"] == VERSION
    assert result["changed"] is True
    assert db.exists()


def test_legacy_schema_version_1_upgrades_to_current(tmp_path):
    db = tmp_path / "v1.sqlite"
    store = Store(db)
    store.close()
    _user_version(db, 1)
    result = migrate_database(db)
    assert result["from"] == 1
    assert result["to"] == VERSION
    assert result["changed"] is True
    assert any(f"v1 -> v{VERSION}" in step for step in result["migrations"])


def test_legacy_v2_columns_are_added(tmp_path):
    db = tmp_path / "v2.sqlite"
    store = Store(db)
    store.close()
    conn = sqlite3.connect(db)
    try:
        conn.executescript(
            "DROP TABLE run_page_subquestions;"
            "ALTER TABLE queries DROP COLUMN pass_no;"
            "ALTER TABLE queries DROP COLUMN status;"
            "ALTER TABLE run_pages DROP COLUMN pass_no;"
            "ALTER TABLE claims DROP COLUMN subquestion_id;"
            "ALTER TABLE claims DROP COLUMN pass_no;"
        )
        conn.execute("PRAGMA user_version = 2")
        conn.commit()
    finally:
        conn.close()
    result = migrate_database(db)
    assert result["from"] == 2
    assert result["to"] == VERSION
    assert result["changed"] is True
    store = Store(db)
    try:
        query_cols = {
            row["name"] for row in store.conn.execute("PRAGMA table_info(queries)")
        }
        claim_cols = {
            row["name"] for row in store.conn.execute("PRAGMA table_info(claims)")
        }
        page_cols = {
            row["name"] for row in store.conn.execute("PRAGMA table_info(run_pages)")
        }
        assert {"pass_no", "status"} <= query_cols
        assert "pass_no" in page_cols
        assert {"subquestion_id", "pass_no"} <= claim_cols
    finally:
        store.close()


def test_cli_migrate_reports_project_databases(tmp_path, capsys):
    data_dir = tmp_path / "data"
    paths = project_paths(str(data_dir), "demo")
    store = Store(paths.db)
    store.close()
    _user_version(paths.db, 1)
    cfg_path = tmp_path / "run.yaml"
    write_config(cfg_path, build_config())

    code = cli.main(["--data-dir", str(data_dir), "migrate", "-c", str(cfg_path), "--json"])
    assert code == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["config_ok"] is True
    assert payload["checked"] == 1
    assert payload["updated"] == 1
    assert payload["databases"][0]["from"] == 1
    assert payload["databases"][0]["to"] == VERSION

    code = cli.main(["--data-dir", str(data_dir), "migrate"])
    assert code == 0
    out = capsys.readouterr().out
    assert f"demo: schema v{VERSION} -> v{VERSION} (already current)" in out
    assert "1 database(s) checked, 0 updated" in out


def test_cli_migrate_with_no_projects_and_invalid_config(tmp_path, capsys):
    code = cli.main(["--data-dir", str(tmp_path / "data"), "migrate"])
    assert code == 0
    assert "no project databases to migrate" in capsys.readouterr().out

    bad = tmp_path / "bad.yaml"
    bad.write_text("models:\n  base_url: not-a-url\n", encoding="utf-8")
    code = cli.main(["--data-dir", str(tmp_path / "data"), "migrate", "-c", str(bad)])
    assert code == 2
    assert "config invalid" in capsys.readouterr().err
