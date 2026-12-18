"""URL canonicalization for stage-1 dedup and configurable source tiers."""

from __future__ import annotations

import re
from functools import lru_cache
from pathlib import Path
from typing import Any
from urllib.parse import parse_qsl, unquote, urlencode, urlsplit, urlunsplit

import yaml

TRACKING = {
    "utm_source", "utm_medium", "utm_campaign", "utm_term", "utm_content", "utm_id",
    "fbclid", "gclid", "dclid", "msclkid", "mc_cid", "mc_eid", "igshid", "ref", "ref_src",
    "referrer", "source", "spm", "mkt_tok", "_hsenc", "_hsmi", "yclid", "s_kwcid",
}

AMP_SUFFIXES = ("/amp", "/amp/", ".amp", ".amp.html")
DEFAULT_PORTS = {"http": "80", "https": "443"}

TIERS_FILE = Path(__file__).resolve().parent.parent / "data" / "domain_tiers.yaml"


@lru_cache(maxsize=1)
def default_tiers() -> dict[str, list[str]]:
    data = yaml.safe_load(TIERS_FILE.read_text(encoding="utf-8")) or {}
    keys = ("primary_suffixes", "reputable", "general", "ugc", "deprioritize_patterns")
    return {key: [str(item).lower() for item in (data.get(key) or [])] for key in keys}


def unwrap_redirect(url: str) -> str:
    """DuckDuckGo/Bing wrap outbound links; pull the real target out."""
    parts = urlsplit(url)
    if parts.netloc.endswith("duckduckgo.com") and parts.path.startswith("/l/"):
        qs = dict(parse_qsl(parts.query))
        if "uddg" in qs:
            return unquote(qs["uddg"])
    if parts.netloc.endswith("bing.com") and parts.path.startswith("/ck/a"):
        qs = dict(parse_qsl(parts.query))
        if "u" in qs:
            raw = qs["u"]
            if raw.startswith("a1"):
                raw = raw[2:]
            return unquote(raw)
    return url


def canonical_url(url: str) -> str:
    url = unwrap_redirect(url.strip())
    if not url:
        return ""
    if url.startswith("//"):
        url = "https:" + url
    parts = urlsplit(url)
    scheme = (parts.scheme or "https").lower()
    host = (parts.hostname or "").lower().rstrip(".")
    if host.startswith("www."):
        host = host[4:]
    netloc = host
    if parts.port and str(parts.port) != DEFAULT_PORTS.get(scheme):
        netloc = f"{host}:{parts.port}"
    path = parts.path or "/"
    for suffix in AMP_SUFFIXES:
        if path.lower().endswith(suffix):
            path = path[: -len(suffix)] or "/"
            break
    if path != "/" and path.endswith("/"):
        path = path.rstrip("/")
    query = [(k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True)
             if k.lower() not in TRACKING and not k.lower().startswith("utm_")]
    query.sort()
    return urlunsplit((scheme, netloc, path, urlencode(query), ""))


def domain_of(url: str) -> str:
    try:
        host = (urlsplit(url).hostname or "").lower()
    except ValueError:
        return ""
    return host[4:] if host.startswith("www.") else host


def _matches(host: str, entries: list[str]) -> bool:
    for entry in entries:
        name = (entry or "").strip().lower().lstrip(".")
        if not name:
            continue
        if entry.startswith("."):
            if host.endswith(entry.lower()):
                return True
        elif host == name or host.endswith("." + name):
            return True
    return False


def _quality_lists(quality: Any) -> tuple[list[str], list[str], list[str], dict[str, int]]:
    defaults = default_tiers()
    allow = list(getattr(quality, "domain_allow", None) or [])
    patterns = list(getattr(quality, "deprioritize_patterns", None) or [])
    if not patterns:
        patterns = defaults["deprioritize_patterns"]
    overrides = dict(getattr(quality, "domain_tiers", None) or {})
    return allow, patterns, defaults["reputable"], overrides



def is_deprioritized(url: str, quality: Any = None) -> bool:
    """True when the host looks like an SEO/content farm and is not explicitly allowed."""
    host = domain_of(url)
    if not host:
        return False
    allow, patterns, _reputable, _overrides = _quality_lists(quality)
    if _matches(host, allow):
        return False
    return any(pattern in host for pattern in patterns if pattern)


def tier_of(url: str, quality: Any = None) -> int:
    """1 primary · 2 reputable · 3 general · 4 UGC (see quality.max_source_tier)."""
    host = domain_of(url)
    if not host:
        return 3
    defaults = default_tiers()
    allow, patterns, _reputable, overrides = _quality_lists(quality)
    for domain, tier in overrides.items():
        if _matches(host, [str(domain)]):
            try:
                return int(tier)
            except (TypeError, ValueError):
                continue
    if _matches(host, defaults["primary_suffixes"]):
        return 1
    if _matches(host, defaults["reputable"]):
        return 1 if host.endswith((".gov", ".edu")) else 2
    if _matches(host, defaults["ugc"]):
        return 4
    if _matches(host, defaults["general"]):
        return 3
    if not _matches(host, allow) and any(pattern in host for pattern in patterns if pattern):
        return 4
    return 3


_PAYWALL = re.compile(
    r"(subscribe to (continue|read)|sign in to (continue|read)|access denied|"
    r"this content is for subscribers|enable javascript to continue)", re.I)
_JS_REQUIRED = re.compile(r"(enable javascript|javascript is (disabled|required)|"
                          r"turn on javascript)", re.I)


def looks_blocked(text: str) -> bool:
    return bool(text) and len(text) < 600 and bool(_PAYWALL.search(text))


def looks_js_required(text: str) -> bool:
    return bool(text) and len(text) < 600 and bool(_JS_REQUIRED.search(text))
