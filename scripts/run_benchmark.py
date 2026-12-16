"""Run every reviewed benchmark case through the pipeline, then score each run.

This is the reproducible driver behind `docs/benchmarks.md`. It does not invent
labels: cases come from the reviewed JSONL produced for `dr evaluate`.

Example (PowerShell):

    ./.venv/Scripts/python.exe scripts/run_benchmark.py `
        --config run.bench.yaml --benchmark evals/benchmark.jsonl --limit 10

Each case runs `dr research -q <question>` in the shared `bench` project; the run id
is parsed from stdout, then `dr evaluate` scores it against the same benchmark and
writes `<run_dir>/evaluation.json`. A `benchmark_runs.json` summary is written next to
the benchmark file.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path

RUN_LINE = re.compile(r"^run (r-\d{8}-\d{6}-[0-9a-f]{4})", re.MULTILINE)


def _git(*args: str) -> str:
    try:
        return subprocess.run(
            ["git", *args], capture_output=True, text=True, check=False,
        ).stdout.strip()
    except OSError:
        return ""


def _dr(data_dir: str, *args: str) -> subprocess.CompletedProcess[str]:
    cmd = [sys.executable, "-m", "dr.cli", "--data-dir", data_dir, *args]
    return subprocess.run(cmd, capture_output=True, text=True, check=False)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", default="run.bench.yaml")
    parser.add_argument("--benchmark", default="evals/benchmark.jsonl")
    parser.add_argument("--data-dir", default="data")
    parser.add_argument("--project", default="bench")
    parser.add_argument("--limit", type=int, default=0, help="run at most N cases (0 = all)")
    parser.add_argument("--only", nargs="*", default=[], help="benchmark ids to run")
    args = parser.parse_args()

    cases = []
    for line in Path(args.benchmark).read_text(encoding="utf-8").splitlines():
        if line.strip() and not line.lstrip().startswith("#"):
            cases.append(json.loads(line))
    if args.only:
        cases = [case for case in cases if case["id"] in args.only]
    if args.limit:
        cases = cases[: args.limit]

    summary: list[dict[str, object]] = []
    for index, case in enumerate(cases, 1):
        question = case["question"]
        print(f"[{index}/{len(cases)}] {case['id']}: {question}", flush=True)
        run_id = ""
        result = _dr(
            args.data_dir, "research", "-c", args.config,
            "-q", question, "--project", args.project,
        )
        match = RUN_LINE.search(result.stdout)
        run_id = match.group(1) if match else ""
        if result.returncode != 0 or not run_id:
            print("  research failed:", (result.stderr or result.stdout)[-800:], flush=True)
            summary.append({"id": case["id"], "question": question, "error": "research failed"})
            continue
        if run_id:
            score = _dr(
                args.data_dir, "evaluate", run_id, "--benchmark", args.benchmark,
            )
            if score.returncode != 0:
                print("  evaluate failed:", (score.stderr or score.stdout)[-800:], flush=True)
            summary.append({"id": case["id"], "question": question, "run_id": run_id})
            print(f"  run_id {run_id} scored (exit {score.returncode})", flush=True)

    target = Path(args.benchmark).with_name("benchmark_runs.json")
    payload = {
        "generated_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "commit": _git("rev-parse", "HEAD"),
        "config": str(Path(args.config).resolve()),
        "cases": summary,
    }
    target.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    print(f"summary written to {target}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
