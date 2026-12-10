"""64-bit SimHash over word shingles — stage 4 near-duplicate detection."""

from __future__ import annotations

import hashlib
import re

_WORD = re.compile(r"[0-9a-z]+")
_MASK64 = (1 << 64) - 1


def _hash64(token: str) -> int:
    return int.from_bytes(hashlib.blake2b(token.encode("utf-8"), digest_size=8).digest(), "big")


def _shingles(text: str, k: int = 3) -> list[str]:
    words = _WORD.findall(text.lower())
    if len(words) < k:
        return words
    return [" ".join(words[i:i + k]) for i in range(len(words) - k + 1)]


def simhash64(text: str, k: int = 3) -> int:
    weights = [0] * 64
    shingles = _shingles(text, k)
    if not shingles:
        return 0
    for shingle in shingles:
        h = _hash64(shingle)
        for bit in range(64):
            weights[bit] += 1 if (h >> bit) & 1 else -1
    value = 0
    for bit in range(64):
        if weights[bit] > 0:
            value |= 1 << bit
    return value & _MASK64


def hamming(a: int, b: int) -> int:
    return bin((a ^ b) & _MASK64).count("1")


def near_duplicate(candidate: int, known: list[tuple[int, int]], threshold: int = 3) -> int | None:
    """Return the page_id of a near-duplicate, or None."""
    for page_id, value in known:
        if hamming(candidate, value) <= threshold:
            return page_id
    return None
