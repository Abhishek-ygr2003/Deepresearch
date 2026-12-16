"""Unit tests for run.yaml loading and CLI overrides."""

import pytest

from dr.config import apply_override, load_config


def test_defaults_when_no_file():
    cfg = load_config(None)
    assert cfg.budget.max_pages == 80
    assert cfg.budget.max_tokens == 1_500_000
    assert cfg.quality.max_source_tier == 3
    assert cfg.models.planner == "local-model"
    assert cfg.webhooks.allow_private is False


def test_load_yaml_file(tmp_path):
    p = tmp_path / "run.yaml"
    p.write_text("budget:\n  max_pages: 12\nrun:\n  question: 'Why do batteries swell?'\n", encoding="utf-8")
    cfg = load_config(p)
    assert cfg.budget.max_pages == 12
    assert cfg.run.question == "Why do batteries swell?"
    assert cfg.budget.max_tokens == 1_500_000  # untouched defaults survive


def test_apply_override_keeps_types():
    cfg = load_config(None)
    apply_override(cfg, "budget.max_pages=5")
    assert cfg.budget.max_pages == 5 and isinstance(cfg.budget.max_pages, int)
    apply_override(cfg, "run.update=true")
    assert cfg.run.update is True
    apply_override(cfg, "budget.soft_stop_ratio=0.5")
    assert cfg.budget.soft_stop_ratio == 0.5


def test_apply_override_value_may_contain_equals():
    cfg = load_config(None)
    apply_override(cfg, "run.question=what is a=b?")
    assert cfg.run.question == "what is a=b?"


def test_apply_override_rejects_bad_expressions():
    cfg = load_config(None)
    with pytest.raises(ValueError):
        apply_override(cfg, "budget.max_pages")  # no '='
    with pytest.raises(ValueError):
        apply_override(cfg, "nope.max_pages=5")  # unknown key


def test_load_config_with_overrides_argument(tmp_path):
    cfg = load_config(tmp_path / "missing.yaml", overrides=["budget.max_subquestions=3"])
    assert cfg.budget.max_subquestions == 3


def test_unknown_config_options_are_rejected(tmp_path):
    p = tmp_path / "run.yaml"
    p.write_text("quality:\n  require_citation: false\n", encoding="utf-8")
    with pytest.raises(ValueError):
        load_config(p)


def test_source_tier_threshold_must_be_valid():
    with pytest.raises(ValueError):
        load_config(None, overrides=["quality.max_source_tier=5"])
    with pytest.raises(ValueError):
        load_config(None, overrides=["quality.min_claim_relevance=1.1"])
