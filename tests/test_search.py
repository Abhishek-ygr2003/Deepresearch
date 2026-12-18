"""Search backends: SearXNG parsing, DuckDuckGo HTML parsing, and fallbacks."""

from __future__ import annotations

from types import SimpleNamespace

import httpx

from dr.config import SearchCfg
from dr.tools.search import Search, _tidy


def _cfg(**overrides):
    values = {"backend": "auto", "results_per_query": 5, "timeout_s": 1}
    values.update(overrides)
    return SearchCfg(**values)


def test_tidy_collapses_whitespace_and_unescapes_entities():
    assert _tidy("  Grid\n\tstorage &amp;  batteries  ") == "Grid storage & batteries"
    assert _tidy(None) == ""


def test_ddg_parser_reads_html_and_lite_markup():
    page = """
    <div class="result">
      <a class="result__a" href="https://example.com/a">Example &amp; Co</a>
      <a class="result__snippet">A <b>snippet</b> about storage</a>
    </div>
    <table>
      <a class="result-link" href="https://example.com/b">Lite result</a>
      <td class="result-snippet">Lite snippet</td>
    </table>
    """
    parsed = Search._parse_ddg(page)

    assert [item["url"] for item in parsed] == [
        "https://example.com/a", "https://example.com/b"
    ]
    assert parsed[0]["title"] == "Example & Co"
    assert parsed[0]["snippet"] == "A snippet about storage"
    assert parsed[1]["title"] == "Lite result"
    assert parsed[1]["snippet"] == "Lite snippet"


def test_ddg_parser_handles_empty_and_broken_pages(monkeypatch):
    assert Search._parse_ddg("") == []

    def broken(self, page):
        raise RuntimeError("boom")

    monkeypatch.setattr("dr.tools.search._DDGParser.feed", broken)
    assert Search._parse_ddg("<html></html>") == []


def test_ddg_cleans_redirects_duplicates_and_internal_links(monkeypatch):
    page = """
    <a class="result__a" href="https://example.com/a">A</a>
    <a class="result__a" href="https://duckduckgo.com/l/?uddg=https%3A%2F%2Fexample.com%2Fwrapped">B</a>
    <a class="result__a" href="https://duckduckgo.com/y.js?ad=1">Ad</a>
    <a class="result__a" href="https://example.com/a">Duplicate</a>
    <a class="result__a" href="javascript:alert(1)">Bad</a>
    """
    monkeypatch.setattr(
        "dr.tools.search.httpx.get",
        lambda *args, **kwargs: httpx.Response(
            200, text=page, request=httpx.Request("GET", "https://html.duckduckgo.com/html/")
        ),
    )
    results = Search(_cfg(backend="ddg")).search("q", n=10)

    assert [item.url for item in results] == [
        "https://example.com/a", "https://example.com/wrapped"
    ]
    assert all(item.engine == "ddg" for item in results)


def test_ddg_falls_back_to_lite_when_html_has_no_results(monkeypatch):
    calls = []
    lite_page = (
        '<a class="result-link" href="https://example.com/lite">Lite</a>'
        '<td class="result-snippet">From lite</td>'
    )

    def fake_get(url, **kwargs):
        calls.append(url)
        if "lite" in url:
            return httpx.Response(200, text=lite_page, request=httpx.Request("GET", url))
        return httpx.Response(200, text="<html>no results</html>",
                              request=httpx.Request("GET", url))

    monkeypatch.setattr("dr.tools.search.httpx.get", fake_get)
    results = Search(_cfg(backend="ddg")).search("q")

    assert len(calls) == 2
    assert [item.url for item in results] == ["https://example.com/lite"]


def test_ddg_survives_http_errors(monkeypatch):
    def fail(*args, **kwargs):
        raise httpx.ConnectError("offline")

    monkeypatch.setattr("dr.tools.search.httpx.get", fail)
    assert Search(_cfg(backend="ddg")).search("q") == []


def test_searxng_parses_results_and_skips_missing_urls(monkeypatch):
    payload = {"results": [
        {"title": " One ", "url": "https://example.com/1", "content": "a &amp; b"},
        {"title": "No URL", "content": "ignored"},
        {"title": "Two", "url": "https://example.com/2"},
    ]}
    monkeypatch.setattr(
        "dr.tools.search.httpx.get",
        lambda *args, **kwargs: httpx.Response(
            200, json=payload, request=httpx.Request("GET", "http://searx/search")
        ),
    )
    results = Search(_cfg(backend="searxng")).search("q", n=2)

    assert [item.url for item in results] == [
        "https://example.com/1", "https://example.com/2"
    ]
    assert results[0].title == "One"
    assert results[0].snippet == "a & b"
    assert results[0].engine == "searxng"


def test_search_falls_back_to_ddg_when_searxng_is_empty(monkeypatch):
    search = Search(_cfg(backend="searxng"))
    monkeypatch.setattr(Search, "_searxng", lambda self, query, n: [])
    monkeypatch.setattr(
        Search, "_ddg", lambda self, query, n: [SimpleNamespace(url="https://example.com/x")]
    )

    assert [item.url for item in search.search("q")] == ["https://example.com/x"]


def test_search_falls_back_to_ddg_when_searxng_transport_fails(monkeypatch):
    search = Search(_cfg(backend="searxng"))

    def fail(self, query, n):
        raise httpx.ReadTimeout("slow")

    monkeypatch.setattr(Search, "_searxng", fail)
    monkeypatch.setattr(
        Search, "_ddg", lambda self, query, n: [SimpleNamespace(url="https://example.com/y")]
    )

    assert [item.url for item in search.search("q")] == ["https://example.com/y"]


def test_backend_selection_and_searxng_probe(monkeypatch):
    assert Search(_cfg(backend="ddg")).backend() == "ddg"
    assert Search(_cfg(backend="searxng")).backend() == "searxng"

    up = Search(_cfg())
    monkeypatch.setattr(
        "dr.tools.search.httpx.get",
        lambda *args, **kwargs: httpx.Response(
            200, text='{"results": []}', request=httpx.Request("GET", "http://searx/search")
        ),
    )
    assert up.backend() == "searxng"

    down = Search(_cfg())
    monkeypatch.setattr(
        "dr.tools.search.httpx.get",
        lambda *args, **kwargs: httpx.Response(
            500, text="broken", request=httpx.Request("GET", "http://searx/search")
        ),
    )
    assert down.backend() == "ddg"

    offline = Search(_cfg())

    def fail(*args, **kwargs):
        raise httpx.ConnectError("offline")

    monkeypatch.setattr("dr.tools.search.httpx.get", fail)
    assert offline.backend() == "ddg"


def test_search_returns_empty_on_transport_errors(monkeypatch):
    search = Search(_cfg(backend="ddg"))

    def fail(self, query, n):
        raise httpx.ReadTimeout("slow")

    monkeypatch.setattr(Search, "_ddg", fail)
    assert search.search("q") == []
