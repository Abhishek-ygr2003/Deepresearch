"""httpx fetch + trafilatura extraction + metadata."""

from __future__ import annotations

import re
from dataclasses import dataclass, field

import httpx
import trafilatura

from .canon import looks_blocked

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/126.0 Safari/537.36")

_HTML_TYPES = ("text/html", "application/xhtml", "text/plain")
_TAG = re.compile(r"<[^>]+>")


@dataclass
class Fetched:
    url: str
    final_url: str = ""
    status: int = 0
    content_type: str = ""
    html: str = ""
    text: str = ""
    title: str = ""
    published_date: str | None = None
    lang: str | None = None
    ok: bool = False
    reason: str = ""
    extra: dict = field(default_factory=dict)

    @property
    def chars(self) -> int:
        return len(self.text)


def _clean_title(title: str | None) -> str:
    if not title:
        return ""
    return re.sub(r"\s+", " ", _TAG.sub("", title)).strip()[:300]


def extract(html: str, url: str) -> tuple[str, dict]:
    text = trafilatura.extract(
        html,
        url=url,
        include_comments=False,
        include_tables=True,
        favor_precision=True,
        deduplicate=True,
    ) or ""
    meta: dict = {}
    try:
        md = trafilatura.extract_metadata(html, default_url=url)
        if md:
            meta = {
                "title": _clean_title(getattr(md, "title", None)),
                "published_date": getattr(md, "date", None),
                "lang": getattr(md, "language", None),
                "author": getattr(md, "author", None),
            }
    except Exception:  # metadata is best-effort, never fatal
        pass
    return text.strip(), meta


def fetch(url: str, *, timeout: float = 20.0, max_bytes: int = 4_000_000,
          client: httpx.Client | None = None) -> Fetched:
    own = client is None
    client = client or httpx.Client(
        timeout=httpx.Timeout(timeout, connect=10.0),
        follow_redirects=True,
        headers={"User-Agent": UA, "Accept-Language": "en;q=0.9,*;q=0.5"},
    )
    try:
        response = client.get(url)
        ctype = response.headers.get("content-type", "").split(";")[0].strip().lower()
        result = Fetched(
            url=url,
            final_url=str(response.url),
            status=response.status_code,
            content_type=ctype,
        )
        if response.status_code >= 400:
            result.reason = f"http-{response.status_code}"
            return result
        if not any(ctype.startswith(t) for t in _HTML_TYPES):
            result.reason = f"unsupported-type:{ctype or 'unknown'}"
            return result
        if len(response.content) > max_bytes:
            result.reason = "too-large"
            return result
        result.html = response.text
        text, meta = extract(result.html, str(response.url))
        result.text = text
        result.title = meta.get("title", "")
        result.published_date = meta.get("published_date")
        result.lang = meta.get("lang")
        if not text:
            result.reason = "no-text"
        elif looks_blocked(text):
            result.reason = "paywall-or-js"
        else:
            result.ok = True
        return result
    except httpx.HTTPError as exc:
        return Fetched(url=url, reason=f"network:{type(exc).__name__}")
    finally:
        if own:
            client.close()
