"""v0.4 source-quality, search-adapter, fetch-politeness and tunable tests."""

from __future__ import annotations

import json
import socket
import sys
import threading
import time
from types import SimpleNamespace

import httpx

from dr.clean import extract as fetch_module
from dr.clean.canon import is_deprioritized, tier_of
from dr.clean.extract import DomainLimiter, Fetched, fetch
from dr.config import QualityCfg, SearchCfg
from dr.tools.search import Search, _tidy


def _search_cfg(**overrides):
    values = {"backend": "auto", "results_per_query": 5, "timeout_s": 1}
    values.update(overrides)
    return SearchCfg(**values)


# ---------------------------------------------------------------- domain tiers
def test_packaged_domain_tiers_file_is_present_and_loads():
    from dr.clean.canon import TIERS_FILE, default_tiers

    assert TIERS_FILE.is_file()
    default_tiers.cache_clear()
    tiers = default_tiers()
    assert ".gov" in tiers["primary_suffixes"]
    assert "reuters.com" in tiers["reputable"]
    assert "precedenceresearch.com" in tiers["deprioritize_patterns"]


def test_seo_content_farm_is_tier_4_unless_allowed_or_overridden():
    url = "https://www.precedenceresearch.com/battery-market"
    assert tier_of(url) == 4
    assert is_deprioritized(url) is True
    assert tier_of(url, QualityCfg(domain_allow=["precedenceresearch.com"])) == 3
    assert tier_of(url, QualityCfg(domain_tiers={"precedenceresearch.com": 2})) == 2
    assert tier_of("https://reuters.com/x") == 2
    assert tier_of("https://custom.example/x", QualityCfg(
        domain_tiers={"custom.example": 1}
    )) == 1
    custom = QualityCfg(deprioritize_patterns=["customfarm.example"])
    assert tier_of("https://customfarm.example/a", custom) == 4
    assert is_deprioritized("https://good.example/a", custom) is False


# ---------------------------------------------------------------- search adapters
def test_brave_backend_uses_key_language_and_parses_results(monkeypatch):
    calls = []

    def fake_get(url, **kwargs):
        calls.append((url, kwargs))
        return httpx.Response(
            200, json={"web": {"results": [
                {"title": "Brave hit", "url": "https://example.com/a",
                 "description": "A snippet"}
            ]}}, request=httpx.Request("GET", url),
        )

    monkeypatch.setattr("dr.tools.search.httpx.get", fake_get)
    monkeypatch.setenv("DR_BRAVE_KEY", "brave-secret")
    cfg = _search_cfg(backend="brave", brave_api_key_env="DR_BRAVE_KEY", language="de")
    results = Search(cfg).search("grid storage", n=3)
    assert [r.url for r in results] == ["https://example.com/a"]
    assert results[0].engine == "brave"
    assert results[0].title == "Brave hit"
    assert calls[0][1]["params"]["search_lang"] == "de"
    assert calls[0][1]["headers"]["X-Subscription-Token"] == "brave-secret"


def test_tavily_and_exa_backends_parse_results_and_missing_key_skips_http(monkeypatch):
    posted = []

    def fake_post(url, **kwargs):
        posted.append((url, kwargs))
        if "tavily" in url:
            return httpx.Response(
                200, json={"results": [
                    {"title": "Tavily", "url": "https://t.example/a", "content": "clip"}
                ]}, request=httpx.Request("POST", url),
            )
        return httpx.Response(
            200, json={"results": [
                {"title": "Exa", "url": "https://e.example/b",
                 "highlights": ["one", "two"]}
            ]}, request=httpx.Request("POST", url),
        )

    monkeypatch.setattr("dr.tools.search.httpx.post", fake_post)
    monkeypatch.setenv("DR_TAVILY", "tav-secret")
    monkeypatch.setenv("DR_EXA", "exa-secret")
    tavily = Search(_search_cfg(
        backend="tavily", tavily_api_key_env="DR_TAVILY"
    )).search("q", n=2)
    assert [r.url for r in tavily] == ["https://t.example/a"]
    assert posted[0][1]["json"]["api_key"] == "tav-secret"
    assert tavily[0].engine == "tavily"

    exa = Search(_search_cfg(backend="exa", exa_api_key_env="DR_EXA")).search("q", n=2)
    assert [r.url for r in exa] == ["https://e.example/b"]
    assert exa[0].snippet == "one two"
    assert posted[1][1]["headers"]["x-api-key"] == "exa-secret"

    def fail(*args, **kwargs):
        raise AssertionError("missing API key must not send a request")

    monkeypatch.setattr("dr.tools.search.httpx.post", fail)
    monkeypatch.delenv("DR_TAVILY", raising=False)
    assert Search(_search_cfg(
        backend="tavily", tavily_api_key_env="DR_TAVILY"
    )).search("q") == []


def test_composite_search_merges_and_deduplicates_backends(monkeypatch):
    search = Search(_search_cfg(backend="composite", backends=["searxng", "ddg"]))
    monkeypatch.setattr(
        Search, "_searxng",
        lambda self, query, n: [
            type("R", (), {"url": "https://example.com/a?utm_source=x", "engine": "searxng"})(),
        ],
    )
    monkeypatch.setattr(
        Search, "_ddg",
        lambda self, query, n: [
            type("R", (), {"url": "https://example.com/a", "engine": "ddg"})(),
            type("R", (), {"url": "https://other.example/b", "engine": "ddg"})(),
        ],
    )
    results = search.search("q", n=5)
    assert [r.url for r in results] == [
        "https://example.com/a?utm_source=x", "https://other.example/b"
    ]
    assert search.backend() == "composite"


def test_language_and_region_drive_searxng_and_ddg_params(monkeypatch):
    seen = []

    def fake_get(url, **kwargs):
        seen.append((url, kwargs.get("params")))
        if "/search" in url:
            return httpx.Response(
                200, json={"results": [
                    {"title": "T", "url": "https://example.com/x", "content": "c"}
                ]}, request=httpx.Request("GET", url),
            )
        return httpx.Response(
            200, text='<a class="result__a" href="https://example.com/y">Y</a>',
            request=httpx.Request("GET", url),
        )

    monkeypatch.setattr("dr.tools.search.httpx.get", fake_get)
    Search(_search_cfg(backend="searxng", language="fr")).search("q")
    assert seen[0][1]["language"] == "fr"
    seen.clear()
    Search(_search_cfg(backend="ddg", region="de-de")).search("q")
    assert seen[0][1]["kl"] == "de-de"


def test_search_retries_429_honoring_retry_after(monkeypatch):
    responses = iter([
        httpx.Response(
            429, headers={"Retry-After": "0"}, text="slow down",
            request=httpx.Request("GET", "http://searx/search"),
        ),
        httpx.Response(
            200, json={"results": [
                {"title": "T", "url": "https://example.com/a", "content": "c"}
            ]}, request=httpx.Request("GET", "http://searx/search"),
        ),
    ])
    calls = []

    def fake_get(url, **kwargs):
        calls.append(url)
        return next(responses)

    monkeypatch.setattr("dr.tools.search.httpx.get", fake_get)
    sleeps = []
    monkeypatch.setattr("dr.tools.search.time.sleep", sleeps.append)
    results = Search(_search_cfg(backend="searxng", max_retries=1)).search("q")
    assert [r.url for r in results] == ["https://example.com/a"]
    assert len(calls) == 2
    assert sleeps == [0.0]


# ---------------------------------------------------------------- fetch politeness
def _public_dns(monkeypatch, address="93.184.216.34"):
    monkeypatch.setattr(
        fetch_module.socket,
        "getaddrinfo",
        lambda *args, **kwargs: [
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", (address, 80))
        ],
    )


def test_fetch_retries_transient_status_and_honors_retry_after(monkeypatch):
    _public_dns(monkeypatch)
    monkeypatch.setattr(fetch_module, "extract", lambda html, url: ("text " * 20, {}))
    responses = iter([
        httpx.Response(
            503, headers={"Retry-After": "2", "content-type": "text/html"},
            content=b"busy", request=httpx.Request("GET", "https://research.example/p"),
        ),
        httpx.Response(
            200, headers={"content-type": "text/html"}, content=b"<html>ok</html>",
            request=httpx.Request("GET", "https://research.example/p"),
        ),
    ])
    sleeps = []
    monkeypatch.setattr(fetch_module.time, "sleep", sleeps.append)
    calls = []

    def handler(request):
        calls.append(request)
        return next(responses)

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        result = fetch("https://research.example/p", client=client, retries=1,
                       retry_after_cap_s=10)
    assert result.ok
    assert len(calls) == 2
    assert sleeps == [2.0]


def test_fetch_respects_robots_when_enabled(monkeypatch):
    _public_dns(monkeypatch)
    calls = []

    def handler(request):
        calls.append(str(request.url))
        if request.url.path == "/robots.txt":
            return httpx.Response(
                200, text="User-agent: *\nDisallow: /private",
                request=request,
            )
        return httpx.Response(200, text="<html>ok</html>",
                              headers={"content-type": "text/html"}, request=request)

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        result = fetch("https://robots.example/private", client=client,
                       respect_robots=True)
    assert result.reason == "robots-disallowed"
    assert calls == ["https://robots.example/robots.txt"]


def test_fetch_per_domain_limiter_bounds_concurrency():
    limiter = DomainLimiter(max_per_domain=1, min_interval_s=0.0)
    active = 0
    max_active = 0
    lock = threading.Lock()

    def worker():
        nonlocal active, max_active
        with limiter.slot("https://same.example/a"):
            with lock:
                active += 1
                max_active = max(max_active, active)
            time.sleep(0.02)
            with lock:
                active -= 1

    threads = [threading.Thread(target=worker) for _ in range(4)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert max_active == 1


def test_domain_limiter_spaces_same_host_requests(monkeypatch):
    clock = [100.0]
    sleeps = []

    class FakeTime:
        @staticmethod
        def monotonic():
            return clock[0]

        @staticmethod
        def sleep(delay):
            sleeps.append(delay)
            clock[0] += delay

    monkeypatch.setattr(fetch_module, "time", FakeTime)
    limiter = DomainLimiter(max_per_domain=1, min_interval_s=1.5)
    with limiter.slot("https://same.example/a"):
        pass
    with limiter.slot("https://same.example/b"):
        pass
    with limiter.slot("https://other.example/a"):
        pass
    assert sleeps == [1.5]


def test_js_fallback_is_opt_in_and_never_used_for_plain_403_by_default(monkeypatch):
    _public_dns(monkeypatch)
    calls = []

    def handler(request):
        return httpx.Response(403, content=b"denied", request=request)

    rendered = Fetched(url="https://research.example/js", ok=True, text="rendered text",
                       title="Rendered", extra={"js_fallback": "used"})

    def fake_browser(url, timeout):
        calls.append(url)
        return rendered

    monkeypatch.setattr(fetch_module, "_browser_fetch", fake_browser)
    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        blocked = fetch("https://research.example/js", client=client)
        assert blocked.reason == "soft-block:http-403"
        assert calls == []
        js = fetch("https://research.example/js", client=client, js_fallback=True)
    assert js.ok and js.text == "rendered text"
    assert calls == ["https://research.example/js"]


def test_js_required_page_triggers_opt_in_fallback_and_records_unavailable(monkeypatch):
    _public_dns(monkeypatch)
    js_text = "Please enable JavaScript to continue."
    monkeypatch.setattr(fetch_module, "extract", lambda html, url: (js_text, {}))

    def handler(request):
        return httpx.Response(
            200, headers={"content-type": "text/html"},
            content=b"<html>js shell</html>", request=request,
        )

    monkeypatch.setattr(fetch_module, "_browser_fetch", lambda url, timeout: None)
    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        result = fetch("https://research.example/spa", client=client, js_fallback=True)
    assert result.reason == "paywall-or-js"
    assert result.extra["js_required"] is True
    assert result.extra["js_fallback"] == "unavailable"


def test_browser_fallback_routes_block_private_subrequests_and_redirects(monkeypatch):
    _public_dns(monkeypatch)
    state = {}

    class FakeRoute:
        def __init__(self, url):
            self.request = SimpleNamespace(url=url)
            self.aborted = False
            self.continued = False

        def abort(self):
            self.aborted = True

        def continue_(self):
            self.continued = True

    class FakePage:
        def __init__(self, final_url):
            self.url = "https://research.example/app"
            self.final_url = final_url
            self.handler = None

        def route(self, pattern, handler):
            self.handler = handler

        def goto(self, url, **kwargs):
            self.url = self.final_url
            return SimpleNamespace(status=200)

        def content(self):
            return "<html>rendered</html>"

    class FakeBrowser:
        def __init__(self, page):
            self.page = page

        def new_page(self, **kwargs):
            return self.page

        def close(self):
            state["closed"] = True

    class FakeChromium:
        def __init__(self, page):
            self.page = page

        def launch(self, headless=True):
            return FakeBrowser(self.page)

    class FakePlaywright:
        def __init__(self, page):
            self.chromium = FakeChromium(page)

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

    def install(page):
        module = SimpleNamespace(sync_playwright=lambda: FakePlaywright(page))
        monkeypatch.setitem(sys.modules, "playwright", SimpleNamespace(sync_api=module))
        monkeypatch.setitem(sys.modules, "playwright.sync_api", module)

    monkeypatch.setattr(
        fetch_module, "extract",
        lambda html, url: ("rendered source text " * 20, {"title": "Rendered"}),
    )
    page = FakePage("https://research.example/app")
    install(page)
    rendered = fetch_module._browser_fetch("https://research.example/app", 10)
    assert rendered is not None and rendered.ok
    assert state["closed"]

    unsafe = FakeRoute("http://127.0.0.1/admin")
    page.handler(unsafe)
    assert unsafe.aborted and not unsafe.continued
    safe = FakeRoute("https://research.example/app.js")
    page.handler(safe)
    assert safe.continued and not safe.aborted

    redirected = FakePage("http://127.0.0.1/admin")
    install(redirected)
    blocked = fetch_module._browser_fetch("https://research.example/app", 10)
    assert blocked is not None and not blocked.ok
    assert blocked.reason.startswith("js-fallback:")


def test_coverage_explains_source_tier_filtering(tmp_path):
    from datetime import UTC, datetime

    from dr.budget import Gate
    from dr.config import load_config
    from dr.projects import project_paths
    from dr.report.coverage import write_outputs
    from dr.store import Store

    store = Store(tmp_path / "db.sqlite")
    try:
        cfg = load_config(None)
        cfg.run.project = "project"
        cfg.run.question = "Question?"
        cfg.quality.max_source_tier = 2
        cfg.quality.domain_deny = ["blocked.example"]
        paths = project_paths(tmp_path / "data", "project")
        run_id = store.new_run("project", cfg.run.question, cfg.model_dump())
        page_ok, _ = store.upsert_page(
            "project", "https://primary.example/a", "https://primary.example/a",
            "primary.example", 1,
        )
        page_low, _ = store.upsert_page(
            "project", "https://blog.example/b", "https://blog.example/b",
            "blog.example", 3,
        )
        store.link_run_page(run_id, page_ok, "fetched")
        store.link_run_page(run_id, page_low, "candidate")
        store.add_event(
            run_id, "source_selection", "1 filtered above tier cap", phase="p2",
            attributes={"filtered_by_tier": 1, "filtered_by_domain": 2,
                        "cap_reached": False},
        )
        gate = Gate(store, run_id, cfg.budget, started_at=datetime.now(UTC))
        ctx = SimpleNamespace(
            cfg=cfg, store=store, run_id=run_id, run=store.run(run_id), paths=paths,
            gate=gate, llm=SimpleNamespace(),
            search=SimpleNamespace(backend=lambda: "test"),
            vstore=SimpleNamespace(count=lambda: 0),
        )
        summary = write_outputs(ctx, "done")
        coverage = (paths.run_dir(run_id) / "coverage.md").read_text(encoding="utf-8")
        assert "## Source selection" in coverage
        assert "filtered above tier cap: 1" in coverage
        assert "filtered by domain blocklist: 2" in coverage
        assert "blocked.example" in coverage
        assert "| 1 | 1 |" in coverage
        assert "| 3 | 1 |" in coverage
        assert summary["source_selection"]["filtered_by_tier"] == 1
        assert summary["source_selection"]["tier_counts"] == {"1": 1, "3": 1}
    finally:
        store.close()


def test_tidy_helper_is_still_available():
    assert _tidy("  A  &amp; B ") == "A & B"


def test_benchmark_and_holdout_are_disjoint_and_grown():
    from pathlib import Path

    from dr.evaluate import load_benchmark

    root = Path(__file__).resolve().parents[1]
    benchmark = load_benchmark(root / "evals" / "benchmark.jsonl")
    holdout = load_benchmark(root / "evals" / "holdout.jsonl")
    assert len(benchmark) >= 20
    assert len(holdout) >= 5
    assert not ({case["id"] for case in benchmark} & {case["id"] for case in holdout})
    assert not ({case["question"] for case in benchmark}
                & {case["question"] for case in holdout})
    assert json.dumps(benchmark[0])
