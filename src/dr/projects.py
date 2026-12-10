"""Per-project paths: one folder owns its DB, vectors, raw files and outputs."""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path


def slugify(name: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", (name or "default").strip().lower()).strip("-")
    return slug or "default"


@dataclass
class ProjectPaths:
    root: Path

    @property
    def db(self) -> Path:
        return self.root / "db.sqlite"

    @property
    def lancedb(self) -> Path:
        return self.root / "lancedb"

    @property
    def raw(self) -> Path:
        return self.root / "raw"

    @property
    def clean(self) -> Path:
        return self.root / "clean"

    @property
    def out(self) -> Path:
        return self.root / "out"

    @property
    def name(self) -> str:
        return self.root.name

    def run_dir(self, run_id: str) -> Path:
        path = self.out / run_id
        path.mkdir(parents=True, exist_ok=True)
        return path

    def ensure(self) -> "ProjectPaths":
        for path in (self.root, self.raw, self.clean, self.out, self.lancedb):
            path.mkdir(parents=True, exist_ok=True)
        return self


def project_paths(data_dir: str | Path, name: str) -> ProjectPaths:
    return ProjectPaths(Path(data_dir) / "projects" / slugify(name)).ensure()


def library_paths(data_dir: str | Path) -> ProjectPaths:
    """data/library — promoted claims only, visible to every project read-only."""
    return ProjectPaths(Path(data_dir) / "library").ensure()


def list_projects(data_dir: str | Path) -> list[ProjectPaths]:
    base = Path(data_dir) / "projects"
    if not base.exists():
        return []
    return [ProjectPaths(p) for p in sorted(base.iterdir()) if p.is_dir()]
