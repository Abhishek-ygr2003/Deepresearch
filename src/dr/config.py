"""run.yaml loading, validation and CLI overrides."""

from __future__ import annotations

import copy
from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, Field


class Deliverable(BaseModel):
    kind: str = "report"          # report | dossier | litreview | brief
    sections: int = 7
    length: str = "medium"
    audience: str = "technical"


class RunCfg(BaseModel):
    question: str = ""
    project: str = "default"
    update: bool = False
    deliverable: Deliverable = Field(default_factory=Deliverable)


class BudgetCfg(BaseModel):
    wall_clock_min: float = 45
    max_pages: int = 80
    max_tokens: int = 1_500_000
    max_depth: int = 2
    max_subquestions: int = 20
    max_new_sources_per_pass: int = 15
    soft_stop_ratio: float = 0.8
    stop_mode: str = "auto"


class ConcurrencyCfg(BaseModel):
    fetches: int = 3
    llm_calls: int = 1


class QualityCfg(BaseModel):
    min_source_tier: int = 2
    prefer_recent_months: int = 18
    min_extract_chars: int = 800
    require_citation: bool = True
    min_new_claims_per_pass: int = 15
    max_duplicate_ratio: float = 0.45


class ModelsCfg(BaseModel):
    planner: str = "groot-19b-a3b-261023"
    extractor: str = "mistralai/ministral-3-14b-reasoning"
    writer: str = "swift-1.5-qwen3.8-27b-gsq-rco"
    verifier: str = "mistralai/ministral-3-14b-reasoning"
    embedder: str = "text-embedding-nomic-embed-text-v1.5"
    base_url: str = "http://127.0.0.1:1234/v1"
    context_window: int = 16384
    temperature: float = 0.2
    request_timeout_s: float = 300


class SearchCfg(BaseModel):
    backend: str = "auto"          # auto | searxng | ddg
    searxng_url: str = "http://127.0.0.1:8080"
    results_per_query: int = 8
    timeout_s: float = 20


class PathsCfg(BaseModel):
    data_dir: str = "data"


class Config(BaseModel):
    run: RunCfg = Field(default_factory=RunCfg)
    budget: BudgetCfg = Field(default_factory=BudgetCfg)
    concurrency: ConcurrencyCfg = Field(default_factory=ConcurrencyCfg)
    quality: QualityCfg = Field(default_factory=QualityCfg)
    models: ModelsCfg = Field(default_factory=ModelsCfg)
    search: SearchCfg = Field(default_factory=SearchCfg)
    paths: PathsCfg = Field(default_factory=PathsCfg)

    def dump(self) -> dict[str, Any]:
        return self.model_dump()


DEFAULT_CONFIG = Path("run.yaml")


def load_config(path: str | Path | None = None, overrides: list[str] | None = None) -> Config:
    if path and Path(path).exists():
        raw = yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}
    else:
        raw = {}
    cfg = Config.model_validate(raw)
    for item in overrides or []:
        apply_override(cfg, item)
    return cfg


def apply_override(cfg: Config, expr: str) -> None:
    """`a.b=value` — type comes from the current value, so 30 stays a number."""
    if "=" not in expr:
        raise ValueError(f"override must look like key=value, got {expr!r}")
    key, value = expr.split("=", 1)
    parts = key.strip().split(".")
    node: Any = cfg
    for part in parts[:-1]:
        if not hasattr(node, part):
            raise ValueError(f"unknown config key: {key}")
        node = getattr(node, part)
    leaf = parts[-1]
    if not hasattr(node, leaf):
        raise ValueError(f"unknown config key: {key}")
    parsed = yaml.safe_load(value)
    current = getattr(node, leaf)
    if isinstance(current, bool) and isinstance(parsed, str):
        parsed = parsed.lower() in ("1", "true", "yes", "on")
    setattr(node, leaf, parsed)


def copy_config(cfg: Config) -> Config:
    return Config.model_validate(copy.deepcopy(cfg.model_dump()))
