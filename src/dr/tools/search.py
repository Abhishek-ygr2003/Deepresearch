"""Search backends: SearXNG when it is up, DuckDuckGo HTML as the no-Docker fallback."""

from __future__ import annotations

import html as html_mod
import re
from dataclasses import dataclass
from html.parser import HTMLParser
from typing import Any

import httpx

from ..clean.canon import unwrap_redirect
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


@dataclass
class Result:
    title: str
    url: str
    snippet: str = ""
    engine: str = ""
    rerank_score: float | None = None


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


class Search:
    def __init__(self, cfg: SearchCfg):
        self.cfg = cfg
        self.timeout = httpx.Timeout(cfg.timeout_s, connect=8.0)
        self._backend: str | None = None

    # ------------- backend ------------
    def backend(self) -> str:
        if self._backend:
            return self._backend
        if self.cfg.backend in ("searxng", "ddg"):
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

    # ------------- public ------------
    def search(self, query: str, n: int | None = None) -> list[Result]:
        n = n or self.cfg.results_per_query
        try:
            if self.backend() == "searxng":
                results = self._searxng(query, n)
                if results:
                    return results
            return self._ddg(query, n)
        except httpx.HTTPError:
            return []

    def _searxng(self, query: str, n: int) -> list[Result]:
        r = httpx.get(
            f"{self.cfg.searxng_url.rstrip('/')}/search",
            params={"q": query, "format": "json", "language": "en"},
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
            r = httpx.get("https://html.duckduckgo.com/html/",
                          params={"q": query, "kl": "us-en"},
                          headers=BROWSER_HEADERS, timeout=self.timeout, follow_redirects=True)
            if r.status_code < 400:
                page = r.text
        except httpx.HTTPError:
            page = ""
        results = self._parse_ddg(page) if page else []
        if not results:
            try:
                r = httpx.get("https://lite.duckduckgo.com/lite/",
                              params={"q": query}, headers=BROWSER_HEADERS,
                              timeout=self.timeout, follow_redirects=True)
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
