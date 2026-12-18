"""Search backends and the Search facade.

Built-in backends: SearXNG, DuckDuckGo HTML, Brave Search, Tavily, and Exa. Backends
with API keys read them from environment variables configured in ``search.*_api_key_env``.
``search.backend: composite`` queries several backends and deduplicates by canonical URL.
"""

from __future__ import annotations

import html as html_mod
import os
import re
import threading
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from html.parser import HTMLParser
from typing import Protocol

import httpx

from ..clean.canon import canonical_url, unwrap_redirect
from ..config import SearchCfg

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36")

# DuckDuckGo answers a bare request with HTTP 202 and an empty shell; these headers
# are what get a real result page back.
BROWSER_HEADERS = {
    "User-Agent": UA,
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
    "Sec-Fetch-Mode": "navigate",
    "Sec-Fetch-Site": "none",
    "Sec-Fetch-Dest": "document",
    "Upgrade-Insecure-Requests": "1",
    "Sec-CH-UA": '"Chromium";v="126", "Google Chrome";v="126"',
    "Sec-CH-UA-Platform": '"Windows"',
}
_SPACE = re.compile(r"\s+")
KNOWN_BACKENDS = ("searxng", "ddg", "brave", "tavily", "exa")


@dataclass
class Result:
    title: str
    url: str
    snippet: str = ""
    engine: str = ""
    rerank_score: float | None = None


class SearchBackend(Protocol):
    name: str

    def search(self, query: str, n: int) -> list[Result]:
        ...


class _DDGParser(HTMLParser):
    """Handles both html.duckduckgo.com and lite.duckduckgo.com markup."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.results: list[dict[str, str]] = []
        self._current: dict[str, str] | None = None
        self._field: str | None = None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        values = {k: (v or "") for k, v in attrs}
        classes = values.get("class", "")
        if tag == "a" and ("result__a" in classes or "result-link" in classes):
            self._current = {"url": values.get("href", ""), "title": "", "snippet": ""}
            self.results.append(self._current)
            self._field = "title"
        elif tag in ("a", "div", "td") and (
            "result__snippet" in classes or "result-snippet" in classes
        ):
            if self._current is not None:
                self._field = "snippet"

    def handle_endtag(self, tag: str) -> None:
        if tag in ("a", "div", "td"):
            self._field = None

    def handle_data(self, data: str) -> None:
        if self._current is not None and self._field:
            self._current[self._field] += data


def _tidy(value: str) -> str:
    return _SPACE.sub(" ", html_mod.unescape(value or "")).strip()


def _retry_delay(response: httpx.Response, attempt: int, cap: float) -> float:
    header = response.headers.get("retry-after")
    if header:
        try:
            return max(0.0, min(float(header), cap))
        except ValueError:
            try:
                when = parsedate_to_datetime(header)
                if when.tzinfo is None:
                    when = when.replace(tzinfo=UTC)
                return max(0.0, min((when - datetime.now(UTC)).total_seconds(), cap))
            except (TypeError, ValueError, OverflowError):
                pass
    return min(0.5 * (2 ** attempt), cap)


class Search:
    def __init__(self, cfg: SearchCfg):
        self.cfg = cfg
        self.timeout = httpx.Timeout(cfg.timeout_s, connect=8.0)
        self._backend: str | None = None
        self._rate_lock = threading.Lock()
        self._last_request: dict[str, float] = {}

    # ------------- backend selection ------------
    def backend(self) -> str:
        if self._backend:
            return self._backend
        if self.cfg.backend in KNOWN_BACKENDS or self.cfg.backend == "composite":
            self._backend = self.cfg.backend
            return self._backend
        self._backend = "searxng" if self._searxng_up() else "ddg"
        return self._backend

    def _searxng_up(self) -> bool:
        try:
            r = httpx.get(
                f"{self.cfg.searxng_url.rstrip('/')}/search",
                params={"q": "test", "format": "json"},
                timeout=3.0,
            )
            return r.status_code == 200 and "results" in r.text
        except httpx.HTTPError:
            return False

    def _composite_backends(self) -> list[str]:
        names = list(self.cfg.backends) or ["searxng", "ddg"]
        return [name for name in names if name in KNOWN_BACKENDS]

    # ------------- polite HTTP helpers ------------
    def _wait(self, backend: str) -> None:
        interval = float(getattr(self.cfg, "min_interval_s", 0.0))
        if interval <= 0:
            return
        with self._rate_lock:
            now = time.monotonic()
            last = self._last_request.get(backend, 0.0)
            delay = interval - (now - last)
            if delay > 0:
                time.sleep(delay)
            self._last_request[backend] = time.monotonic()

    def _request(self, method: str, url: str, *, backend: str, **kwargs) -> httpx.Response:
        retries = max(0, int(getattr(self.cfg, "max_retries", 0)))
        cap = float(getattr(self.cfg, "retry_after_cap_s", 30.0))
        last_response: httpx.Response | None = None
        for attempt in range(retries + 1):
            self._wait(backend)
            response = httpx.get(url, **kwargs) if method == "GET" else httpx.post(url, **kwargs)
            last_response = response
            if response.status_code not in (429, 503) or attempt >= retries:
                return response
            time.sleep(_retry_delay(response, attempt, cap))
        assert last_response is not None
        return last_response

    # ------------- public ------------
    def search(self, query: str, n: int | None = None) -> list[Result]:
        n = n or self.cfg.results_per_query
        try:
            kind = self.backend()
            if kind == "composite":
                merged: list[Result] = []
                seen: set[str] = set()
                for name in self._composite_backends():
                    try:
                        results = self._search_backend(name, query, n)
                    except (httpx.HTTPError, ValueError):
                        results = []
                    for result in results:
                        key = canonical_url(result.url)
                        if key in seen:
                            continue
                        seen.add(key)
                        merged.append(result)
                        if len(merged) >= n:
                            return merged
                return merged
            if kind == "searxng":
                try:
                    results = self._searxng(query, n)
                except (httpx.HTTPError, ValueError):
                    results = []
                if results:
                    return results
                return self._ddg(query, n)
            return self._search_backend(kind, query, n)
        except (httpx.HTTPError, ValueError):
            return []

    def _search_backend(self, name: str, query: str, n: int) -> list[Result]:
        if name == "searxng":
            return self._searxng(query, n)
        if name == "ddg":
            return self._ddg(query, n)
        if name == "brave":
            return self._brave(query, n)
        if name == "tavily":
            return self._tavily(query, n)
        if name == "exa":
            return self._exa(query, n)
        return []

    def _env_key(self, field: str) -> str:
        env_name = str(getattr(self.cfg, field, "") or "").strip()
        return os.environ.get(env_name, "").strip() if env_name else ""

    def _searxng(self, query: str, n: int) -> list[Result]:
        r = self._request(
            "GET",
            f"{self.cfg.searxng_url.rstrip('/')}/search",
            backend="searxng",
            params={
                "q": query, "format": "json", "language": self.cfg.language,
            },
            timeout=self.timeout,
        )
        r.raise_for_status()
        out = []
        for item in (r.json().get("results") or [])[: n * 2]:
            url = item.get("url") or ""
            if url:
                out.append(Result(_tidy(item.get("title", "")), url,
                                  _tidy(item.get("content", "")), "searxng"))
        return out[:n]

    def _ddg(self, query: str, n: int) -> list[Result]:
        page = ""
        try:
            r = self._request(
                "GET", "https://html.duckduckgo.com/html/",
                backend="ddg",
                params={"q": query, "kl": self.cfg.region},
                headers=BROWSER_HEADERS, timeout=self.timeout, follow_redirects=True,
            )
            if r.status_code < 400:
                page = r.text
        except httpx.HTTPError:
            page = ""
        results = self._parse_ddg(page) if page else []
        if not results:
            try:
                r = self._request(
                    "GET", "https://lite.duckduckgo.com/lite/",
                    backend="ddg",
                    params={"q": query}, headers=BROWSER_HEADERS,
                    timeout=self.timeout, follow_redirects=True,
                )
                if r.status_code < 400:
                    results = self._parse_ddg(r.text)
            except httpx.HTTPError:
                results = []
        cleaned: list[Result] = []
        seen: set[str] = set()
        for item in results:
            url = unwrap_redirect(html_mod.unescape(item["url"]))
            if not url.startswith(("http://", "https://")):
                continue
            if "duckduckgo.com" in url:
                continue
            if url in seen:
                continue
            seen.add(url)
            cleaned.append(Result(_tidy(item["title"]), url, _tidy(item["snippet"]), "ddg"))
        return cleaned[:n]

    def _brave(self, query: str, n: int) -> list[Result]:
        key = self._env_key("brave_api_key_env")
        if not key:
            return []
        r = self._request(
            "GET", "https://api.search.brave.com/res/v1/web/search",
            backend="brave",
            params={
                "q": query, "count": min(max(n * 2, n), 20),
                "search_lang": self.cfg.language,
            },
            headers={"Accept": "application/json", "X-Subscription-Token": key},
            timeout=self.timeout,
        )
        r.raise_for_status()
        out = []
        for item in ((r.json().get("web") or {}).get("results") or [])[: n * 2]:
            url = item.get("url") or ""
            if url:
                out.append(Result(_tidy(item.get("title", "")), url,
                                  _tidy(item.get("description", "")), "brave"))
        return out[:n]

    def _tavily(self, query: str, n: int) -> list[Result]:
        key = self._env_key("tavily_api_key_env")
        if not key:
            return []
        r = self._request(
            "POST", "https://api.tavily.com/search",
            backend="tavily",
            json={
                "api_key": key, "query": query,
                "max_results": min(max(n * 2, n), 20),
                "search_depth": "basic",
            },
            timeout=self.timeout,
        )
        r.raise_for_status()
        out = []
        for item in (r.json().get("results") or [])[: n * 2]:
            url = item.get("url") or ""
            if url:
                out.append(Result(_tidy(item.get("title", "")), url,
                                  _tidy(item.get("content", "")), "tavily"))
        return out[:n]

    def _exa(self, query: str, n: int) -> list[Result]:
        key = self._env_key("exa_api_key_env")
        if not key:
            return []
        r = self._request(
            "POST", "https://api.exa.ai/search",
            backend="exa",
            headers={"x-api-key": key, "Content-Type": "application/json"},
            json={"query": query, "numResults": min(max(n * 2, n), 20), "type": "auto"},
            timeout=self.timeout,
        )
        r.raise_for_status()
        out = []
        for item in (r.json().get("results") or [])[: n * 2]:
            url = item.get("url") or ""
            if not url:
                continue
            snippet = item.get("text") or ""
            if not snippet and isinstance(item.get("highlights"), list):
                snippet = " ".join(str(part) for part in item["highlights"])
            out.append(Result(_tidy(item.get("title", "")), url, _tidy(snippet), "exa"))
        return out[:n]

    @staticmethod
    def _parse_ddg(page: str) -> list[dict[str, str]]:
        if not page:
            return []
        parser = _DDGParser()
        try:
            parser.feed(page)
        except Exception:
            return []
        return parser.results
