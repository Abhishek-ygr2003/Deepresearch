"""Chunking with the batch math from §6.2 (700 tokens, 80 overlap)."""

from __future__ import annotations

import hashlib
import math
import re

CHARS_PER_TOKEN = 4.0

_SENTENCE = re.compile(r"(?<=[.!?])\s+")


def est_tokens(text: str) -> int:
    return max(1, int(math.ceil(len(text) / CHARS_PER_TOKEN)))


def split_sentences(text: str) -> list[str]:
    return [s.strip() for s in _SENTENCE.split(text) if s.strip()]


def chunk_text(text: str, tokens: int = 700, overlap: int = 80, min_chars: int = 200) -> list[str]:
    budget = int(tokens * CHARS_PER_TOKEN)
    overlap_chars = int(overlap * CHARS_PER_TOKEN)
    paragraphs = [p.strip() for p in re.split(r"\n{2,}", text) if p.strip()]

    raw: list[str] = []
    current = ""
    for para in paragraphs:
        if len(para) > budget:
            if current:
                raw.append(current)
                current = ""
            for sentence in split_sentences(para):
                if len(current) + len(sentence) + 1 <= budget:
                    current = f"{current} {sentence}".strip()
                else:
                    if current:
                        raw.append(current)
                    current = sentence if len(sentence) <= budget else sentence[:budget]
        elif len(current) + len(para) + 2 <= budget:
            current = f"{current}\n\n{para}" if current else para
        else:
            if current:
                raw.append(current)
            current = para
    if current:
        raw.append(current)

    chunks: list[str] = []
    previous = ""
    for piece in raw:
        piece = piece.strip()
        if not piece:
            continue
        if previous and overlap_chars > 0:
            tail = previous[-overlap_chars:]
            cut = tail.find(" ")
            tail = tail[cut + 1:] if cut > 0 else tail
            piece = f"{tail}\n\n{piece}"
        chunks.append(piece)
        previous = piece

    chunks = [c for c in chunks if len(c) >= min_chars] or chunks[:1]
    return chunks


def sha_of(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8", errors="replace")).hexdigest()


def sha_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()
