"""Claim triple normalization (used by M2's claim-level dedup)."""

from __future__ import annotations

import re
import unicodedata

_SPACE = re.compile(r"\s+")
_PUNCT = re.compile(r"[^\w\s\-']")
_STOP_SUBJECT = {"the", "a", "an"}


def normalize_text(value: str) -> str:
    value = unicodedata.normalize("NFKC", value or "")
    value = value.replace("\u2019", "'").replace("\u2018", "'")
    value = value.replace("\u201c", '"').replace("\u201d", '"')
    value = value.replace("\u2013", "-").replace("\u2014", "-")
    value = _PUNCT.sub(" ", value)
    return _SPACE.sub(" ", value).strip().lower()


def strip_articles(value: str) -> str:
    """Normalize text and drop leading articles (`a`, `an`, `the`)."""
    normalized = normalize_text(value)
    words = normalized.split()
    while words and words[0] in _STOP_SUBJECT:
        words.pop(0)
    return " ".join(words) or normalized


def normalize_triple(subject: str, predicate: str, obj: str) -> tuple[str, str, str]:
    return strip_articles(subject), normalize_text(predicate), strip_articles(obj)


def key_of(subject: str, predicate: str, obj: str) -> str:
    return "|".join(normalize_triple(subject, predicate, obj))
