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


def normalize_triple(subject: str, predicate: str, obj: str) -> tuple[str, str, str]:
    s = normalize_text(subject)
    words = [w for w in s.split() if w not in _STOP_SUBJECT]
    s = " ".join(words) or s
    return s, normalize_text(predicate), normalize_text(obj)


def key_of(subject: str, predicate: str, obj: str) -> str:
    return "|".join(normalize_triple(subject, predicate, obj))
