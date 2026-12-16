"""Aggregate `dr evaluate` output for the published benchmark table.

Reads the `benchmark_runs.json` index written by `scripts/run_benchmark.py`, finds each
run's `evaluation.json` under `data/projects/*/out/<run_id>/`, and prints a markdown
table plus mean metrics. Nothing is estimated: a case without an evaluation file is
reported as missing rather than scored.

    ./.venv/Scripts/python.exe scripts/summarize_benchmark.py --out docs/_bench_table.md
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from statistics import mean
from typing import Any

SOURCE_KEYS = ("source_recall", "precision_at_5", "mrr", "ndcg")


def _find_evaluation(data_dir: Path, run_id: str) -> list[dict[str, Any]]:
    for path in data_dir.glob(f"projects/*/out/{run_id}/evaluation.json"):
        data = json.loads(path.read_text(encoding="utf-8"))
        return list(data.get("evaluations", []))
    return []


def _fmt(value: float | None) -> str:
    return "—" if value is None else f"{value:.2f}"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--index", default="evals/benchmark_runs.json")
    parser.add_argument("--data-dir", default="data")
    parser.add_argument("--out", default="")
    args = parser.parse_args()

    index = json.loads(Path(args.index).read_text(encoding="utf-8"))
    entries = index["cases"] if isinstance(index, dict) else index
    rows: list[dict[str, Any]] = []
    missing: list[str] = []
    for entry in entries:
        run_id = entry.get("run_id") or ""
        evaluations = _find_evaluation(Path(args.data_dir), run_id) if run_id else []
        if not evaluations:
            missing.append(entry.get("id", "?"))
            continue
        rows.extend(evaluations)

    lines = [
        "| Case | Source recall | P@5 | MRR | nDCG | Claim recall | Quote integrity | Verified |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for row in rows:
        retrieval = row["retrieval"]
        claims = row["claims"]
        lines.append(
            "| `{id}` | {recall} | {p5} | {mrr} | {ndcg} | {crecall} | {quote} | {n} |".format(
                id=row["benchmark_id"],
                recall=_fmt(retrieval["source_recall"]),
                p5=_fmt(retrieval["precision_at_5"]),
                mrr=_fmt(retrieval["mrr"]),
                ndcg=_fmt(retrieval["ndcg"]),
                crecall=_fmt(claims["recall"]),
                quote=_fmt(claims["citation_quote_integrity"]),
                n=claims["verified_claims"],
            )
        )

    def average(section: str, key: str) -> float | None:
        values = [row[section][key] for row in rows if row[section][key] is not None]
        return mean(values) if values else None

    summary = [
        "",
        f"Cases scored: **{len(rows)}** of **{len(entries)}**.",
        "",
        "| Mean | Value |",
        "|---|---|",
    ]
    for key in SOURCE_KEYS:
        summary.append(f"| {key.replace('_', ' ')} | {_fmt(average('retrieval', key))} |")
    summary.append(f"| claim recall | {_fmt(average('claims', 'recall'))} |")
    summary.append(
        f"| citation quote integrity | {_fmt(average('claims', 'citation_quote_integrity'))} |"
    )
    if rows:
        per_run = mean(row["claims"]["verified_claims"] for row in rows)
        summary.append(f"| verified claims / run | {per_run:.1f} |")

    if missing:
        summary.extend(["", f"Missing evaluations: {', '.join(missing)}"])

    text = "\n".join(lines + summary)
    print(text)
    if args.out:
        Path(args.out).write_text(text + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
