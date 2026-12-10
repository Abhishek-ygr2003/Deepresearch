"""URL canonicalization for stage-1 dedup."""

from __future__ import annotations

import re
from urllib.parse import parse_qsl, unquote, urlencode, urlsplit, urlunsplit

TRACKING = {
    "utm_source", "utm_medium", "utm_campaign", "utm_term", "utm_content", "utm_id",
    "fbclid", "gclid", "dclid", "msclkid", "mc_cid", "mc_eid", "igshid", "ref", "ref_src",
    "referrer", "source", "spm", "mkt_tok", "_hsenc", "_hsmi", "yclid", "s_kwcid",
}

AMP_SUFFIXES = ("/amp", "/amp/", ".amp", ".amp.html")
DEFAULT_PORTS = {"http": "80", "https": "443"}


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


_PRIMARY = (".gov", ".mil", ".int", ".edu", ".ac.uk")
_REPUTABLE = (
    "reuters.com", "apnews.com", "bbc.co.uk", "bbc.com", "ft.com", "wsj.com",
    "bloomberg.com", "nature.com", "science.org", "ieee.org", "acm.org",
    "sciencedirect.com", "springer.com", "arxiv.org", "nih.gov", "who.int",
    "economist.com", "nytimes.com", "washingtonpost.com", "theguardian.com",
    "technologyreview.com", "arstechnica.com", "statista.com", "oecd.org", "iea.org",
)
_GENERAL = ("wikipedia.org", "medium.com", "substack.com", "forbes.com", "cnbc.com",
            "techcrunch.com", "wired.com", "theverge.com")
_UGC = ("reddit.com", "quora.com", "stackexchange.com", "stackoverflow.com", "x.com",
        "twitter.com", "facebook.com", "youtube.com", "tiktok.com", "medium.com/@",
        "linkedin.com", "pinterest.com", "blogspot.com", "wordpress.com")


def tier_of(url: str) -> int:
    """1 primary · 2 reputable · 3 general · 4 UGC (see run.yaml quality.min_source_tier)."""
    host = domain_of(url)
    if not host:
        return 3
    if host.endswith(_PRIMARY):
        return 1
    if any(host == d or host.endswith("." + d) for d in _REPUTABLE):
        return 1 if host.endswith((".gov", ".edu")) else 2
    if any(host == d or host.endswith("." + d) for d in _UGC):
        return 4
    if any(host == d or host.endswith("." + d) for d in _GENERAL):
        return 3
    return 3


_PAYWALL = re.compile(
    r"(subscribe to (continue|read)|sign in to (continue|read)|access denied|"
    r"this content is for subscribers|enable javascript to continue)", re.I)


def looks_blocked(text: str) -> bool:
    return bool(text) and len(text) < 600 and bool(_PAYWALL.search(text))
