"""httpx fetch + trafilatura extraction + metadata."""

from __future__ import annotations

import io
import ipaddress
import re
import socket
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager, nullcontext
from dataclasses import dataclass, field
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from typing import Any
from urllib.parse import urljoin, urlsplit
from urllib.robotparser import RobotFileParser

import httpx
import trafilatura

from .canon import looks_blocked, looks_js_required

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/126.0 Safari/537.36")
UA_ALT = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:128.0) "
          "Gecko/20100101 Firefox/128.0")

# A 403 is often about the request headers, not the page. Try one other browser
# profile once. If that is also refused, the page is a soft block: not a dead
# link, but a bot wall that may let us in later.
PROFILES = (
    {
        "User-Agent": UA,
        "Accept": "text/html,application/xhtml+xml,application/pdf;q=0.9,*/*;q=0.8",
        "Accept-Language": "en;q=0.9,*;q=0.5",
    },
    {
        "User-Agent": UA_ALT,
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "en-US,en;q=0.7",
        "Referer": "https://www.google.com/",
    },
)
SOFT_BLOCK = "soft-block:http-403"

_HTML_TYPES = ("text/html", "application/xhtml", "text/plain")
_PDF_TYPES = ("application/pdf", "application/x-pdf")
_OCTET_TYPES = ("application/octet-stream", "")
_TAG = re.compile(r"<[^>]+>")
_REDIRECT_STATUSES = {301, 302, 303, 307, 308}
_MAX_REDIRECTS = 5

# PDFs are often 10-60 MB reports, so they get a larger download cap than HTML.
# Reading all of a 500-page report would blow the token budget, so the text is
# trimmed instead: one huge page is cut short, later pages are skipped.
MAX_HTML_BYTES = 4_000_000
MAX_PDF_BYTES = 64_000_000
MAX_PDF_TEXT_CHARS = 500_000
MAX_PDF_PAGE_CHARS = 80_000


class DomainLimiter:
    """Per-domain concurrency and minimum-interval limiter shared by fetch workers."""

    def __init__(self, max_per_domain: int = 2, min_interval_s: float = 0.0):
        self.max_per_domain = max(1, int(max_per_domain))
        self.min_interval_s = max(0.0, float(min_interval_s))
        self._lock = threading.Lock()
        self._semaphores: dict[str, threading.Semaphore] = {}
        self._last: dict[str, float] = {}

    @contextmanager
    def slot(self, url: str) -> Iterator[None]:
        host = (urlsplit(url).hostname or "").lower()
        with self._lock:
            semaphore = self._semaphores.setdefault(
                host, threading.Semaphore(self.max_per_domain)
            )
        semaphore.acquire()
        try:
            if self.min_interval_s > 0:
                with self._lock:
                    now = time.monotonic()
                    start = max(now, self._last.get(host, 0.0) + self.min_interval_s)
                    self._last[host] = start
                delay = start - time.monotonic()
                if delay > 0:
                    time.sleep(delay)
            yield
        finally:
            semaphore.release()


_ROBOTS_CACHE: dict[str, RobotFileParser] = {}
_ROBOTS_LOCK = threading.Lock()
_TRANSIENT_STATUSES = {429, 500, 502, 503, 504}


@dataclass
class Fetched:
    url: str
    final_url: str = ""
    status: int = 0
    content_type: str = ""
    html: str = ""
    data: bytes = b""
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
    except Exception:  # nosec B110
        # metadata is best-effort, never fatal
        pass
    return text.strip(), meta


def _pdf_date(value: object) -> str | None:
    """PDF info dates look like D:20240102103000+05'30'; keep the day."""
    match = re.match(r"D:(\d{4})(\d{2})?(\d{2})?", str(value or ""))
    if not match:
        return None
    year, month, day = match.groups()
    return "-".join(part for part in (year, month, day) if part)


def extract_pdf(data: bytes) -> tuple[str, dict]:
    """Text and metadata from a PDF byte stream (pypdf)."""
    try:
        from pypdf import PdfReader
    except ImportError as exc:  # pragma: no cover - install guard
        raise RuntimeError("PDF support needs pypdf: pip install pypdf") from exc
    try:
        reader = PdfReader(io.BytesIO(data))
        pages = reader.pages
    except Exception as exc:  # noqa: BLE001 - a broken file is a fetch result, not a crash
        raise ValueError(f"unreadable PDF: {type(exc).__name__}") from exc

    parts: list[str] = []
    used = 0
    pages_read = 0
    pages_skipped = 0
    pages_trimmed = 0
    for index, page in enumerate(pages):
        if used >= MAX_PDF_TEXT_CHARS:
            pages_skipped = len(pages) - index
            break
        try:
            text = page.extract_text() or ""
        except Exception:  # noqa: BLE001 - one bad page must not drop the document
            text = ""
        text = re.sub(r"[ \t]+\n", "\n", text).strip()
        if not text:
            continue
        pages_read += 1
        room = MAX_PDF_TEXT_CHARS - used - (2 if parts else 0)
        if len(text) > min(MAX_PDF_PAGE_CHARS, room):
            text = text[:min(MAX_PDF_PAGE_CHARS, room)].rstrip()
            pages_trimmed += 1
        parts.append(text)
        used += len(text) + (2 if len(parts) > 1 else 0)
    text = "\n\n".join(parts).strip()

    meta: dict = {
        "pages": len(pages),
        "pages_read": pages_read,
        "pages_skipped": pages_skipped,
        "pages_trimmed": pages_trimmed,
    }
    try:
        info: dict[Any, Any] = reader.metadata or {}
        meta.update({
            "title": _clean_title(str(info.get("/Title") or "")),
            "published_date": _pdf_date(info.get("/CreationDate")),
            "lang": None,
            "author": str(info.get("/Author") or "") or None,
        })
    except Exception:  # nosec B110
        # metadata is best-effort, never fatal
        pass
    return text, meta


def validate_public_url(url: str, *, allow_private: bool = False) -> None:
    """Reject non-HTTP(S), credentialed, local, or non-public targets."""
    try:
        parts = urlsplit(url)
        hostname = parts.hostname
        port = parts.port
    except ValueError as exc:
        raise ValueError("malformed URL") from exc

    if parts.scheme.lower() not in ("http", "https") or not hostname:
        raise ValueError("only absolute HTTP(S) URLs are allowed")
    if parts.username is not None or parts.password is not None:
        raise ValueError("URLs containing credentials are not allowed")
    if allow_private:
        return

    host = hostname.rstrip(".").lower()
    if host == "localhost" or host.endswith((".localhost", ".local", ".localdomain")):
        raise ValueError("local hostnames are not allowed")
    try:
        addresses = [ipaddress.ip_address(host)]
    except ValueError:
        try:
            addresses = [
                ipaddress.ip_address(item[4][0])
                for item in socket.getaddrinfo(
                    host, port or (443 if parts.scheme.lower() == "https" else 80),
                    type=socket.SOCK_STREAM,
                )
            ]
        except (OSError, ValueError) as exc:
            raise ValueError(f"could not resolve public hostname: {host}") from exc
    if not addresses or any(not address.is_global for address in addresses):
        raise ValueError("URL must resolve exclusively to public IP addresses")


def _retry_delay(result: Fetched, attempt: int, cap: float) -> float:
    header = result.extra.get("retry_after")
    if header:
        try:
            return max(0.0, min(float(header), cap))
        except (TypeError, ValueError):
            try:
                when = parsedate_to_datetime(str(header))
                if when.tzinfo is None:
                    when = when.replace(tzinfo=UTC)
                return max(0.0, min((when - datetime.now(UTC)).total_seconds(), cap))
            except (TypeError, ValueError, OverflowError):
                pass
    return min(0.5 * (2 ** attempt), cap)


def _robots_allowed(client: httpx.Client, url: str, timeout: float) -> bool:
    parts = urlsplit(url)
    if not parts.scheme or not parts.netloc:
        return True
    robots_url = f"{parts.scheme}://{parts.netloc}/robots.txt"
    with _ROBOTS_LOCK:
        parser = _ROBOTS_CACHE.get(parts.netloc)
    if parser is None:
        parser = RobotFileParser()
        try:
            validate_public_url(robots_url)
            response = client.get(robots_url, timeout=timeout, follow_redirects=False)
            if response.status_code < 400:
                parser.parse(response.text.splitlines())
            else:
                parser.parse([])
        except (ValueError, httpx.HTTPError):
            parser.parse([])
        with _ROBOTS_LOCK:
            _ROBOTS_CACHE[parts.netloc] = parser
    return parser.can_fetch(UA, url)


def _browser_fetch(url: str, timeout: float) -> Fetched | None:
    """Opt-in Playwright render; all navigations still pass the public-URL SSRF check."""
    try:
        from playwright.sync_api import sync_playwright  # type: ignore[import-not-found]
    except ImportError:
        return None
    try:
        validate_public_url(url)
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(headless=True)
            try:
                page = browser.new_page(user_agent=UA)

                def _route(route_obj: Any) -> None:
                    try:
                        validate_public_url(route_obj.request.url)
                    except ValueError:
                        route_obj.abort()
                        return
                    route_obj.continue_()

                page.route("**/*", _route)
                response = page.goto(
                    url, timeout=timeout * 1000, wait_until="domcontentloaded"
                )
                final_url = page.url
                validate_public_url(final_url)
                html = page.content()
            finally:
                browser.close()
    except Exception as exc:  # noqa: BLE001 - browser fallback is best effort
        return Fetched(
            url=url, reason=f"js-fallback:{type(exc).__name__}",
            extra={"js_fallback": "failed"},
        )
    text, meta = extract(html, final_url)
    result = Fetched(
        url=url, final_url=final_url,
        status=response.status if response is not None else 0,
        content_type="text/html", html=html, text=text,
        title=meta.get("title", ""), published_date=meta.get("published_date"),
        lang=meta.get("lang"), extra={"js_fallback": "used"},
    )
    if not text:
        result.reason = "no-text:js"
    elif looks_blocked(text):
        result.reason = "paywall-or-js"
    else:
        result.ok = True
    return result


def fetch(url: str, *, timeout: float = 20.0, max_bytes: int = MAX_HTML_BYTES,
          max_pdf_bytes: int = MAX_PDF_BYTES,
          client: httpx.Client | None = None,
          retries: int = 2, retry_after_cap_s: float = 30.0,
          limiter: DomainLimiter | None = None,
          respect_robots: bool = False, js_fallback: bool = False) -> Fetched:
    """Fetch a page with polite retries, optional robots.txt and JS fallback."""
    if max_bytes <= 0 or max_pdf_bytes <= 0:
        raise ValueError("max_bytes and max_pdf_bytes must be positive")
    own = client is None
    client = client or httpx.Client(
        timeout=httpx.Timeout(timeout, connect=10.0),
        follow_redirects=False,
        trust_env=False,
    )
    try:
        if respect_robots and not _robots_allowed(client, url, timeout):
            return Fetched(url=url, reason="robots-disallowed")
        result = Fetched(url=url, reason="network:no-profile")
        for headers in PROFILES:
            for attempt in range(max(0, retries) + 1):
                with limiter.slot(url) if limiter is not None else nullcontext():
                    result = _fetch_once(client, url, headers, max_bytes, max_pdf_bytes)
                if result.status in _TRANSIENT_STATUSES and attempt < retries:
                    time.sleep(_retry_delay(result, attempt, retry_after_cap_s))
                    continue
                break
            if result.reason != "http-403":
                break
        else:
            result.reason = SOFT_BLOCK
            result.extra["soft_block"] = True
        if result.reason == "http-403":
            result.reason = SOFT_BLOCK
            result.extra["soft_block"] = True
        needs_js = result.reason == SOFT_BLOCK or bool(result.extra.get("js_required"))
        if js_fallback and needs_js:
            rendered = _browser_fetch(url, timeout)
            if rendered is not None:
                if rendered.ok:
                    return rendered
                if rendered.reason.startswith("js-fallback:"):
                    result.extra["js_fallback"] = rendered.extra.get("js_fallback", "failed")
            else:
                result.extra["js_fallback"] = "unavailable"
        return result
    finally:
        if own:
            client.close()


def _fetch_once(client: httpx.Client, url: str, headers: dict[str, str],
                max_bytes: int, max_pdf_bytes: int) -> Fetched:
    try:
        current_url = url
        for redirect_count in range(_MAX_REDIRECTS + 1):
            try:
                validate_public_url(current_url)
            except ValueError as exc:
                return Fetched(url=url, final_url=current_url, reason=f"unsafe-url:{exc}")

            with client.stream("GET", current_url, follow_redirects=False,
                               headers=headers) as response:
                if response.status_code in _REDIRECT_STATUSES:
                    location = response.headers.get("location")
                    if not location:
                        return Fetched(
                            url=url, final_url=str(response.url), status=response.status_code,
                            reason="redirect-without-location",
                        )
                    if redirect_count == _MAX_REDIRECTS:
                        return Fetched(
                            url=url, final_url=str(response.url), status=response.status_code,
                            reason="too-many-redirects",
                        )
                    current_url = urljoin(str(response.url), location)
                    continue

                ctype = response.headers.get("content-type", "").split(";")[0].strip().lower()
                result = Fetched(
                    url=url,
                    final_url=str(response.url),
                    status=response.status_code,
                    content_type=ctype,
                )
                if response.status_code >= 400:
                    result.reason = f"http-{response.status_code}"
                    retry_after = response.headers.get("retry-after")
                    if retry_after:
                        result.extra["retry_after"] = retry_after
                    return result
                is_pdf = any(ctype.startswith(t) for t in _PDF_TYPES) or (
                    ctype in _OCTET_TYPES
                    and urlsplit(current_url).path.lower().endswith(".pdf")
                )
                if not is_pdf and not any(ctype.startswith(t) for t in _HTML_TYPES):
                    result.reason = f"unsupported-type:{ctype or 'unknown'}"
                    return result

                limit = max_pdf_bytes if is_pdf else max_bytes
                content_length = response.headers.get("content-length")
                if content_length:
                    try:
                        if int(content_length) > limit:
                            result.reason = "too-large:pdf" if is_pdf else "too-large"
                            return result
                    except ValueError:
                        pass

                body = bytearray()
                for chunk in response.iter_bytes():
                    if len(body) + len(chunk) > limit:
                        result.reason = "too-large:pdf" if is_pdf else "too-large"
                        return result
                    body.extend(chunk)
                if is_pdf:
                    result.data = bytes(body)
                    try:
                        text, meta = extract_pdf(result.data)
                    except (ValueError, RuntimeError) as exc:
                        result.reason = f"pdf-error:{exc}"
                        return result
                    result.extra["pdf"] = meta
                else:
                    try:
                        result.html = bytes(body).decode(response.encoding or "utf-8", errors="replace")
                    except LookupError:
                        result.html = bytes(body).decode("utf-8", errors="replace")
                    text, meta = extract(result.html, str(response.url))
                result.text = text
                result.title = meta.get("title", "")
                result.published_date = meta.get("published_date")
                result.lang = meta.get("lang")
                if not text:
                    result.reason = "no-text:pdf" if is_pdf else "no-text"
                elif looks_blocked(text):
                    result.reason = "paywall-or-js"
                    if looks_js_required(text):
                        result.extra["js_required"] = True
                else:
                    result.ok = True
                return result
        return Fetched(url=url, final_url=current_url, reason="too-many-redirects")
    except httpx.HTTPError as exc:
        return Fetched(url=url, reason=f"network:{type(exc).__name__}")
