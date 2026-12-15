"""CLI tests for init, doctor, models, and export."""

import json

import yaml

from dr import cli
from dr.config import load_config
from dr.init_cmd import build_config, write_config
from dr.projects import project_paths
from dr.store import Store


def test_build_config_applies_backend_and_preset():
    cfg = build_config(backend="ollama", preset="quick", model="qwen3:14b",
                       embedder="nomic-embed-text", question="Why?")
    assert cfg.models.base_url == "http://127.0.0.1:11434/v1"
    assert cfg.models.planner == cfg.models.writer == "qwen3:14b"
    assert cfg.models.embedder == "nomic-embed-text"
    assert cfg.budget.max_pages == 12
    assert cfg.run.question == "Why?"


def test_write_config_refuses_overwrite_without_force(tmp_path):
    target = tmp_path / "run.yaml"
    cfg = build_config()
    write_config(target, cfg)
    try:
        write_config(target, cfg)
    except FileExistsError:
        pass
    else:
        raise AssertionError("expected FileExistsError")
    write_config(target, build_config(preset="deep"), force=True)
    loaded = load_config(target)
    assert loaded.budget.wall_clock_min == 120


def test_cli_init_writes_loadable_yaml(tmp_path, capsys):
    target = tmp_path / "custom.yaml"
    code = cli.main(["init", "-o", str(target), "--backend", "vllm",
                     "--model", "local-model", "--preset", "quick"])
    assert code == 0
    raw = yaml.safe_load(target.read_text(encoding="utf-8"))
    assert raw["models"]["base_url"] == "http://127.0.0.1:8000/v1"
    assert raw["models"]["backend"] == "vllm"
    assert load_config(target).budget.max_pages == 12
    assert "dr doctor" in capsys.readouterr().out


def test_cli_doctor_offline_passes_on_clean_machine(tmp_path, capsys):
    cfg_path = tmp_path / "run.yaml"
    write_config(cfg_path, build_config())
    code = cli.main(["--data-dir", str(tmp_path / "data"), "doctor", "-c", str(cfg_path),
                     "--offline"])
    output = capsys.readouterr().out
    assert code == 0
    assert "[ok  ] python" in output
    assert "failure(s)" in output


def test_cli_models_lists_roles_and_missing(tmp_path, capsys, monkeypatch):
    cfg_path = tmp_path / "run.yaml"
    write_config(cfg_path, build_config(model="model-a", embedder="embed-a"))
    monkeypatch.setattr("dr.llm.LLM.models", lambda self: ["model-a"])
    monkeypatch.setattr("dr.llm.LLM.close", lambda self: None)
    code = cli.main(["models", "-c", str(cfg_path), "--json"])
    assert code == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["roles"]["planner"]["present"] is True
    assert payload["roles"]["embedder"]["present"] is False


def test_cli_models_reports_unreachable_without_traceback(tmp_path, capsys, monkeypatch):
    from dr.llm import LLMError

    cfg_path = tmp_path / "run.yaml"
    write_config(cfg_path, build_config())

    def fail(self):
        raise LLMError("model endpoint not reachable at http://127.0.0.1:1234/v1")

    monkeypatch.setattr("dr.llm.LLM.models", fail)
    monkeypatch.setattr("dr.llm.LLM.close", lambda self: None)
    code = cli.main(["models", "-c", str(cfg_path)])
    captured = capsys.readouterr()
    assert code == 1
    assert "not reachable" in captured.err
    assert "fix:" in captured.err


def test_cli_export_markdown(tmp_path, capsys):
    data_dir = tmp_path / "data"
    paths = project_paths(str(data_dir), "default")
    store = Store(paths.db)
    run_id = store.new_run("default", "question", {})
    store.close()
    run_dir = paths.run_dir(run_id)
    run_dir.mkdir(parents=True, exist_ok=True)
    (run_dir / "report.md").write_text("# Report\n\nBody.\n", encoding="utf-8")

    code = cli.main(["--data-dir", str(data_dir), "export", run_id, "--format", "md"])
    assert code == 0
    target = run_dir / "report.md"
    assert target.exists()
    assert "wrote" in capsys.readouterr().out


def test_cli_export_missing_run_is_clean_error(tmp_path, capsys):
    code = cli.main(["--data-dir", str(tmp_path / "data"), "export", "r-missing", "--format", "md"])
    assert code == 2
    assert "not found" in capsys.readouterr().err


def test_api_key_env_header_is_applied(monkeypatch):
    from dr.config import ModelsCfg
    from dr.llm import LLM

    monkeypatch.setenv("DR_TEST_KEY", "secret-value")
    llm = LLM(ModelsCfg(api_key_env="DR_TEST_KEY"))
    try:
        assert llm._client.headers["authorization"] == "Bearer secret-value"
    finally:
        llm.close()

    monkeypatch.delenv("DR_TEST_KEY", raising=False)
    llm = LLM(ModelsCfg(api_key_env="DR_TEST_KEY"))
    try:
        assert "authorization" not in {k.lower() for k in llm._client.headers}
    finally:
        llm.close()
