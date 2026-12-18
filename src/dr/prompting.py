"""Packaged prompt files with optional per-project directory overrides.

Layout: ``<prompts>/<role>/<task>.md``. The package ships defaults; set
``prompts.dir`` in run.yaml (or pass ``--prompts-dir`` where supported) to use
custom files from a directory with the same layout. Missing override files fall
back to the packaged default.
"""

from __future__ import annotations

import hashlib
import shutil
from pathlib import Path
from typing import Any

PROMPT_DIR = Path(__file__).with_name("prompts")

# role -> task names shipped with the package
PROMPT_TASKS: dict[str, tuple[str, ...]] = {
    "planner": ("plan", "gaps"),
    "extractor": ("claims",),
    "verifier": ("verify",),
    "writer": ("section", "continue"),
}


def prompt_path(role: str, task: str, directory: str | Path | None = None) -> Path:
    if directory:
        candidate = Path(directory) / role / f"{task}.md"
        if candidate.is_file():
            return candidate
    return PROMPT_DIR / role / f"{task}.md"


def load_prompt(role: str, task: str, directory: str | Path | None = None) -> str:
    path = prompt_path(role, task, directory)
    if not path.is_file():
        raise FileNotFoundError(
            f"prompt file missing: {path} (expected {role}/{task}.md)"
        )
    return path.read_text(encoding="utf-8").strip()


def resolve_prompt(cfg: object, role: str, task: str, default: str) -> str:
    """Use ``cfg.prompts.dir`` override when configured and present, else the default."""
    prompts_cfg = getattr(cfg, "prompts", None)
    directory = getattr(prompts_cfg, "dir", "") if prompts_cfg is not None else ""
    if not directory:
        return default
    candidate = Path(str(directory)) / role / f"{task}.md"
    if candidate.is_file():
        return candidate.read_text(encoding="utf-8").strip()
    return default


def list_prompts(directory: str | Path | None = None) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    for role, tasks in PROMPT_TASKS.items():
        for task in tasks:
            path = prompt_path(role, task, directory)
            items.append({
                "role": role,
                "task": task,
                "path": str(path),
                "source": "override" if directory and path.is_relative_to(Path(directory)) else "package",
                "chars": len(path.read_text(encoding="utf-8")) if path.is_file() else 0,
            })
    return items


def prompt_info(directory: str | Path | None = None) -> dict[str, dict[str, Any]]:
    """Deterministic prompt identity for run manifests: source + sha256 prefix per task."""
    info: dict[str, dict[str, Any]] = {}
    for role, tasks in PROMPT_TASKS.items():
        for task in tasks:
            path = prompt_path(role, task, directory)
            content = path.read_text(encoding="utf-8").strip() if path.is_file() else ""
            source = (
                "override"
                if directory and path.is_relative_to(Path(directory))
                else "package"
            )
            info[f"{role}.{task}"] = {
                "source": source,
                "sha256": hashlib.sha256(content.encode("utf-8")).hexdigest()[:16],
                "chars": len(content),
            }
    return info


def export_prompts(target: str | Path) -> list[Path]:
    """Copy packaged prompts into ``target`` (existing files are left untouched)."""
    root = Path(target)
    written: list[Path] = []
    for role, tasks in PROMPT_TASKS.items():
        for task in tasks:
            source = PROMPT_DIR / role / f"{task}.md"
            destination = root / role / f"{task}.md"
            destination.parent.mkdir(parents=True, exist_ok=True)
            if not destination.exists():
                shutil.copyfile(source, destination)
                written.append(destination)
    return written
