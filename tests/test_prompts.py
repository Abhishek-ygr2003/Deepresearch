"""Prompt files, overrides, CLI (`dr prompts`) and manifest prompt identity."""

import json

from dr import claims, cli, verify
from dr.config import Config
from dr.phases import p1_plan
from dr.prompting import (
    PROMPT_TASKS,
    export_prompts,
    list_prompts,
    load_prompt,
    prompt_info,
    resolve_prompt,
)
from dr.report import synth


def test_packaged_prompt_files_exist_and_drive_module_constants():
    for role, tasks in PROMPT_TASKS.items():
        for task in tasks:
            text = load_prompt(role, task)
            assert text, f"{role}/{task}.md is empty"
    assert claims.SYSTEM == load_prompt("extractor", "claims")
    assert verify.SYSTEM == load_prompt("verifier", "verify")
    assert synth.SYSTEM == load_prompt("writer", "section")
    assert synth.CONTINUE == load_prompt("writer", "continue")
    assert p1_plan.SYSTEM == load_prompt("planner", "plan")


def test_prompts_declare_untrusted_source_material():
    for role, task in (("extractor", "claims"), ("verifier", "verify"),
                       ("writer", "section")):
        text = load_prompt(role, task).lower()
        assert "untrusted" in text
        assert "ignore any" in text


def test_prompt_info_is_deterministic_manifest_identity():
    info = prompt_info()
    assert set(info) == {
        "planner.plan", "planner.gaps", "extractor.claims", "verifier.verify",
        "writer.section", "writer.continue",
    }
    for _key, item in info.items():
        assert item["source"] == "package"
        assert len(item["sha256"]) == 16
        assert item["chars"] > 0
    assert prompt_info() == info


def test_prompt_overrides_fall_back_to_packaged_defaults(tmp_path):
    override = tmp_path / "writer" / "section.md"
    override.parent.mkdir(parents=True)
    override.write_text("CUSTOM WRITER PROMPT", encoding="utf-8")
    cfg = Config.model_validate({"prompts": {"dir": str(tmp_path)}})
    assert resolve_prompt(cfg, "writer", "section", synth.SYSTEM) == "CUSTOM WRITER PROMPT"
    assert resolve_prompt(cfg, "writer", "continue", synth.CONTINUE) == synth.CONTINUE
    assert load_prompt("writer", "section", tmp_path) == "CUSTOM WRITER PROMPT"
    assert load_prompt("writer", "continue", tmp_path) == load_prompt("writer", "continue")
    items = {(i["role"], i["task"]): i for i in list_prompts(tmp_path)}
    assert items[("writer", "section")]["source"] == "override"
    assert items[("writer", "continue")]["source"] == "package"
    info = prompt_info(tmp_path)
    assert info["writer.section"]["source"] == "override"
    assert info["writer.continue"]["source"] == "package"


def test_empty_prompts_dir_uses_packaged_defaults():
    cfg = Config()
    assert resolve_prompt(cfg, "planner", "plan", p1_plan.SYSTEM) == p1_plan.SYSTEM
    info = prompt_info(cfg.prompts.dir or None)
    assert all(item["source"] == "package" for item in info.values())


def test_export_prompts_copies_once_and_preserves_edits(tmp_path):
    target = tmp_path / "prompts"
    written = export_prompts(target)
    assert len(written) == sum(len(tasks) for tasks in PROMPT_TASKS.values())
    assert all(path.is_file() for path in written)
    section = target / "writer" / "section.md"
    assert section.read_text(encoding="utf-8").strip() == load_prompt("writer", "section")
    section.write_text("edited", encoding="utf-8")
    assert export_prompts(target) == []
    assert section.read_text(encoding="utf-8") == "edited"


def test_cli_prompts_list_show_and_json(tmp_path, capsys):
    config_path = tmp_path / "missing-run.yaml"
    assert cli.main(["prompts", "-c", str(config_path)]) == 0
    table = capsys.readouterr().out
    assert "extractor" in table and "claims" in table
    assert "writer" in table and "section" in table

    assert cli.main(["prompts", "-c", str(config_path), "--json"]) == 0
    items = json.loads(capsys.readouterr().out)
    assert {(item["role"], item["task"]) for item in items} == {
        (role, task) for role, tasks in PROMPT_TASKS.items() for task in tasks
    }

    assert cli.main(["prompts", "-c", str(config_path), "--show", "verifier"]) == 0
    shown = capsys.readouterr().out
    assert "untrusted" in shown.lower()

    assert cli.main(["prompts", "-c", str(config_path), "--show", "writer",
                     "--task", "continue"]) == 0
    assert "continues the same section" in capsys.readouterr().out


def test_cli_prompts_errors_and_export(tmp_path, capsys):
    config_path = tmp_path / "missing-run.yaml"
    assert cli.main(["prompts", "-c", str(config_path), "--show", "ghost"]) == 2
    assert "unknown prompt role" in capsys.readouterr().err
    assert cli.main(["prompts", "-c", str(config_path), "--show", "writer",
                     "--task", "nope"]) == 2
    assert "unknown task" in capsys.readouterr().err

    export_dir = tmp_path / "exported"
    assert cli.main(["prompts", "-c", str(config_path), "--export", str(export_dir)]) == 0
    out = capsys.readouterr().out
    assert "exported 6 prompt file(s)" in out
    assert (export_dir / "planner" / "plan.md").is_file()

    override_dir = tmp_path / "override"
    override = override_dir / "planner" / "plan.md"
    override.parent.mkdir(parents=True)
    override.write_text("custom plan prompt", encoding="utf-8")
    cfg_path = tmp_path / "run.yaml"
    cfg_path.write_text(f"prompts:\n  dir: {override_dir.as_posix()}\n", encoding="utf-8")
    assert cli.main(["prompts", "-c", str(cfg_path), "--json"]) == 0
    items = json.loads(capsys.readouterr().out)
    planner = next(item for item in items if item["role"] == "planner")
    assert planner["source"] == "override"
    assert cli.main(["prompts", "-c", str(cfg_path), "--show", "planner"]) == 0
    assert capsys.readouterr().out.strip() == "custom plan prompt"
