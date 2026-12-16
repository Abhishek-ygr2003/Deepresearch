"""The fetch tool's persistence layer (network extraction is covered in test_fetch.py)."""

from __future__ import annotations

from dr.clean.chunk import sha_bytes, sha_of
from dr.clean.extract import Fetched
from dr.projects import project_paths
from dr.tools.fetch import fetch_and_store, read_clean


def _paths(tmp_path):
    return project_paths(tmp_path / "data", "fetch-tool").ensure()


def test_html_is_saved_raw_and_cleaned_by_content_hash(tmp_path, monkeypatch):
    result = Fetched(url="https://example.com/a", html="<html>hello</html>",
                     text="hello world", ok=True)
    monkeypatch.setattr("dr.tools.fetch.fetch", lambda url, timeout=20.0: result)
    paths = _paths(tmp_path)

    returned, sha, wall_ms = fetch_and_store("https://example.com/a", paths)

    assert returned is result
    assert sha == sha_of("<html>hello</html>")
    assert (paths.raw / f"{sha}.html").read_text(encoding="utf-8") == "<html>hello</html>"
    assert (paths.clean / f"{sha}.txt").read_text(encoding="utf-8") == "hello world"
    assert read_clean(sha, paths) == "hello world"
    assert wall_ms >= 0


def test_pdf_bytes_are_saved_as_pdf(tmp_path, monkeypatch):
    data = b"%PDF-1.7 fake"
    result = Fetched(url="https://example.com/a.pdf", data=data, text="pdf text", ok=True)
    monkeypatch.setattr("dr.tools.fetch.fetch", lambda url, timeout=20.0: result)
    paths = _paths(tmp_path)

    _, sha, _ = fetch_and_store("https://example.com/a.pdf", paths)

    assert sha == sha_bytes(data)
    assert (paths.raw / f"{sha}.pdf").read_bytes() == data
    assert (paths.clean / f"{sha}.txt").read_text(encoding="utf-8") == "pdf text"


def test_text_without_markup_is_hashed_but_not_written(tmp_path, monkeypatch):
    result = Fetched(url="https://example.com/a.txt", text="plain text", ok=True)
    monkeypatch.setattr("dr.tools.fetch.fetch", lambda url, timeout=20.0: result)
    paths = _paths(tmp_path)

    _, sha, _ = fetch_and_store("https://example.com/a.txt", paths)

    assert sha == sha_of("plain text")
    assert not list(paths.raw.iterdir())


def test_save_false_skips_disk_writes(tmp_path, monkeypatch):
    result = Fetched(url="https://example.com/a", html="<html>x</html>", text="x", ok=True)
    monkeypatch.setattr("dr.tools.fetch.fetch", lambda url, timeout=20.0: result)
    paths = _paths(tmp_path)

    _, sha, _ = fetch_and_store("https://example.com/a", paths, save=False)

    assert sha == sha_of("x")  # still content-addressed, just not written
    assert not list(paths.raw.iterdir())
    assert read_clean("missing", paths) == ""
