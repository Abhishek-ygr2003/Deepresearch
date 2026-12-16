"""Deterministic evaluation metrics for a human-labelled research benchmark."""

from __future__ import annotations

import json
import math
import re
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from .claims import quote_in_chunk

_TOKEN = re.compile(r"[a-z0-9]+")


def _tokens(text: str) -> set[str]:
    return set(_TOKEN.findall((text or "").lower()))


def _f1(left: str, right: str) -> float:
    a, b = _tokens(left), _tokens(right)
    if not a or not b:
        return 0.0
    overlap = len(a & b)
    precision, recall = overlap / len(a), overlap / len(b)
    return 2 * precision * recall / (precision + recall) if overlap else 0.0


def _source_key(value: str) -> str:
    parsed = urlparse(value if "://" in value else f"https://{value}")
    return (parsed.hostname or value).lower().removeprefix("www.")


def load_benchmark(path: str | Path) -> list[dict[str, Any]]:
    cases = []
    seen: set[str] = set()
    for line_no, line in enumerate(Path(path).read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        try:
            case = json.loads(line)
        except json.JSONDecodeError as exc:
            raise ValueError(f"{path}:{line_no}: invalid JSON: {exc.msg}") from exc
        if not isinstance(case, dict):
            raise ValueError(f"{path}:{line_no}: each benchmark line must be a JSON object")
        if not isinstance(case.get("id"), str) or not case["id"].strip():
            raise ValueError(f"{path}:{line_no}: id must be a non-empty string")
        if case["id"] in seen:
            raise ValueError(f"{path}:{line_no}: duplicate benchmark id {case['id']!r}")
        question = case.get("question")
        run_id = case.get("run_id")
        if not isinstance(question, str) or not question.strip():
            if not isinstance(run_id, str) or not run_id.strip():
                raise ValueError(f"{path}:{line_no}: provide a question or run_id")
        for field in ("expected_sources", "expected_claims"):
            values = case.get(field, [])
            if not isinstance(values, list) or not all(isinstance(v, str) and v.strip() for v in values):
                raise ValueError(f"{path}:{line_no}: {field} must be a list of non-empty strings")
            case[field] = values
        if not case["expected_sources"] and not case["expected_claims"]:
            raise ValueError(f"{path}:{line_no}: add at least one expected source or claim")
        seen.add(case["id"])
        cases.append(case)
    if not cases:
        raise ValueError(f"{path}: benchmark contains no cases")
    return cases


def _claim_text(claim: dict[str, Any]) -> str:
    return " ".join(str(claim.get(key) or "") for key in ("subject", "predicate", "object"))


def _match_claims(gold: list[str], predicted: list[dict[str, Any]], threshold: float = 0.6) -> int:
    remaining = set(range(len(predicted)))
    matched = 0
    for expected in gold:
        candidates = [(_f1(expected, _claim_text(predicted[i])), i) for i in remaining]
        if not candidates:
            continue
        score, index = max(candidates)
        if score >= threshold:
            matched += 1
            remaining.remove(index)
    return matched


def evaluate_run(store: Any, run: dict[str, Any], case: dict[str, Any], *, k: int = 5) -> dict[str, Any]:
    """Score one run against a reviewed JSONL case without calling another LLM."""
    if k < 1:
        raise ValueError("evaluation k must be at least 1")
    run_id = run["run_id"]
    expected_sources = {_source_key(s) for s in case.get("expected_sources", [])}
    rows = store.conn.execute(
        "SELECT p.url, p.domain, MIN(rp.rank) AS rank FROM run_pages rp"
        " JOIN pages p ON p.id = rp.page_id WHERE rp.run_id = ?"
        " GROUP BY p.id ORDER BY CASE WHEN MIN(rp.rank) IS NULL THEN 2147483647"
        " ELSE MIN(rp.rank) END, p.tier, p.id",
        (run_id,),
    ).fetchall()
    ranked_sources = []
    seen_sources: set[str] = set()
    for row in rows:
        source = _source_key(row["url"] or row["domain"] or "")
        if source and source not in seen_sources:
            ranked_sources.append(source)
            seen_sources.add(source)
    relevant_ranks: list[int] = []
    matched_expected: set[str] = set()
    for index, source in enumerate(ranked_sources, 1):
        for gold in sorted(expected_sources):
            if gold in matched_expected:
                continue
            if source == gold or source.endswith("." + gold):
                relevant_ranks.append(index)
                matched_expected.add(gold)
                break
    retrieved = set(ranked_sources)
    source_hits = sum(
        any(source == gold or source.endswith("." + gold) for source in retrieved)
        for gold in expected_sources
    )
    top = ranked_sources[:k]
    top_hits = sum(
        any(source == gold or source.endswith("." + gold) for gold in expected_sources)
        for source in top
    )
    dcg = sum(1 / math.log2(rank + 1) for rank in relevant_ranks)
    ideal = sum(
        1 / math.log2(rank + 1)
        for rank in range(1, min(len(expected_sources), len(ranked_sources)) + 1)
    )

    predicted = [
        dict(row) for row in store.conn.execute(
            "SELECT id, subject, predicate, object, quote, status, source_chunk"
            " FROM claims WHERE run_id = ? AND status = 'verified' ORDER BY id",
            (run_id,),
        ).fetchall()
    ]
    expected_claims = case.get("expected_claims", [])
    matched_claims = _match_claims(expected_claims, predicted)
    claim_precision = matched_claims / len(predicted) if predicted else 0.0
    claim_recall = matched_claims / len(expected_claims) if expected_claims else 0.0
    claim_f1 = (
        2 * claim_precision * claim_recall / (claim_precision + claim_recall)
        if claim_precision + claim_recall else 0.0
    )
    supported_citations = 0
    for claim in predicted:
        chunk = store.chunk(int(claim["source_chunk"])) if claim.get("source_chunk") else None
        if chunk and quote_in_chunk(claim.get("quote") or "", chunk.get("text") or ""):
            supported_citations += 1

    return {
        "benchmark_id": case["id"],
        "run_id": run_id,
        "question": run["question"],
        "retrieval": {
            "expected_sources": len(expected_sources),
            "retrieved_sources": len(ranked_sources),
            "source_recall": source_hits / len(expected_sources) if expected_sources else None,
            f"precision_at_{k}": top_hits / min(k, len(ranked_sources)) if ranked_sources else 0.0,
            "mrr": 1 / relevant_ranks[0] if relevant_ranks else 0.0,
            "ndcg": min(1.0, dcg / ideal) if ideal else 0.0,
        },
        "claims": {
            "expected_claims": len(expected_claims),
            "verified_claims": len(predicted),
            "matched_claims": matched_claims,
            "precision": claim_precision if expected_claims else None,
            "recall": claim_recall if expected_claims else None,
            "f1": claim_f1 if expected_claims else None,
            "citation_quote_integrity": (
                supported_citations / len(predicted) if predicted else 0.0
            ),
        },
    }
