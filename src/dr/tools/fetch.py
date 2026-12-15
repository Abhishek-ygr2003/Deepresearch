"""Fetch tool: retrieve, extract, and persist raw + cleaned text by content hash."""

from __future__ import annotations

import time
from pathlib import Path

from ..clean.chunk import sha_bytes, sha_of
from ..clean.extract import Fetched, fetch
from ..projects import ProjectPaths


def fetch_and_store(url: str, paths: ProjectPaths, *, timeout: float = 20.0,
                    save: bool = True) -> tuple[Fetched, str | None, int]:
    """Returns (result, sha, wall_ms). Raw HTML/PDF and clean text are content-addressed."""
    started = time.perf_counter()
    result = fetch(url, timeout=timeout)
    wall_ms = int((time.perf_counter() - started) * 1000)
    sha = None
    if result.data and save:
        sha = sha_bytes(result.data)
        (paths.raw / f"{sha}.pdf").write_bytes(result.data)
        if result.text:
            (paths.clean / f"{sha}.txt").write_text(result.text, encoding="utf-8", errors="replace")
    elif result.html and save:
        sha = sha_of(result.html)
        (paths.raw / f"{sha}.html").write_text(result.html, encoding="utf-8", errors="replace")
        if result.text:
            (paths.clean / f"{sha}.txt").write_text(result.text, encoding="utf-8", errors="replace")
    elif result.text:
        sha = sha_of(result.text)
    return result, sha, wall_ms


def read_clean(sha: str, paths: ProjectPaths) -> str:
    path: Path = paths.clean / f"{sha}.txt"
    return path.read_text(encoding="utf-8", errors="replace") if path.exists() else ""
