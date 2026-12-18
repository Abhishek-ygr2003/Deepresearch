"""Run every reviewed benchmark case through the pipeline, then score each run.

This is the reproducible driver behind `docs/benchmarks.md`. It does not invent
labels: cases come from the reviewed JSONL produced for `dr evaluate`.

Example (PowerShell):

    ./.venv/Scripts/python.exe scripts/run_benchmark.py `
        --config run.bench.yaml --benchmark evals/benchmark.jsonl --isolate

Each case runs `dr research -q <question>` in the `bench` project; with
`--isolate`, each case gets its own project (`<project>-<case-id>`) so pages,
chunks, and caches from another case cannot leak into its corpus. The run id
is parsed from stdout, then `dr evaluate` scores it against the same benchmark
and writes `<run_dir>/evaluation.json`. The summary index defaults to
`<benchmark-stem>_runs.json` next to the benchmark file, so scoring the
holdout never overwrites the benchmark index.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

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


def _evaluation(data_dir: str, project: str, run_id: str, benchmark_id: str) -> dict[str, Any]:
    path = Path(data_dir) / "projects" / project / "out" / run_id / "evaluation.json"
    if not path.is_file():
        return {}
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    for item in payload.get("evaluations", []):
        if item.get("benchmark_id") == benchmark_id:
            return item
    return {}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", default="run.bench.yaml")
    parser.add_argument("--benchmark", default="evals/benchmark.jsonl")
    parser.add_argument("--data-dir", default="data")
    parser.add_argument("--project", default="bench")
    parser.add_argument(
        "--isolate",
        action="store_true",
        help="run each case in its own project (<project>-<case-id>) for corpus/cache isolation",
    )
    parser.add_argument("--limit", type=int, default=0, help="run at most N cases (0 = all)")
    parser.add_argument("--only", nargs="*", default=[], help="benchmark ids to run")
    parser.add_argument(
        "--out",
        default="",
        help="summary index path (default: <benchmark stem>_runs.json beside the benchmark)",
    )
    args = parser.parse_args()

    benchmark_path = Path(args.benchmark)
    cases = []
    for line in benchmark_path.read_text(encoding="utf-8").splitlines():
        if line.strip() and not line.lstrip().startswith("#"):
            cases.append(json.loads(line))
    if args.only:
        cases = [case for case in cases if case["id"] in args.only]
    if args.limit:
        cases = cases[: args.limit]

    config_path = Path(args.config)
    config_bytes = config_path.read_bytes() if config_path.is_file() else b""
    config_sha = hashlib.sha256(config_bytes).hexdigest() if config_bytes else ""
    target = (
        Path(args.out)
        if args.out
        else benchmark_path.with_name(f"{benchmark_path.stem}_runs.json")
    )

    summary: list[dict[str, object]] = []

    def write_index() -> None:
        payload = {
            "generated_at": datetime.now(UTC).isoformat(timespec="seconds"),
            "commit": _git("rev-parse", "HEAD"),
            "config": str(config_path.resolve()),
            "config_sha256": config_sha,
            "benchmark": str(benchmark_path.resolve()),
            "isolated_projects": bool(args.isolate),
            "cases": summary,
        }
        target.write_text(json.dumps(payload, indent=2), encoding="utf-8")

    for index, case in enumerate(cases, 1):
        question = case["question"]
        project = f"{args.project}-{case['id']}" if args.isolate else args.project
        print(f"[{index}/{len(cases)}] {case['id']} ({project}): {question}", flush=True)
        result = _dr(
            args.data_dir, "research", "-c", args.config,
            "-q", question, "--project", project,
        )
        match = RUN_LINE.search(result.stdout)
        run_id = match.group(1) if match else ""
        if result.returncode != 0 or not run_id:
            print("  research failed:", (result.stderr or result.stdout)[-800:], flush=True)
            summary.append({
                "id": case["id"], "question": question, "project": project,
                "error": "research failed",
            })
            write_index()
            continue
        if run_id:
            score = _dr(
                args.data_dir, "evaluate", run_id, "--benchmark", args.benchmark,
            )
            if score.returncode != 0:
                print("  evaluate failed:", (score.stderr or score.stdout)[-800:], flush=True)
            entry: dict[str, object] = {
                "id": case["id"], "question": question, "project": project,
                "run_id": run_id, "evaluate_exit": score.returncode,
            }
            evaluation = _evaluation(args.data_dir, project, run_id, case["id"])
            if evaluation:
                entry["retrieval"] = evaluation.get("retrieval")
                entry["claims"] = evaluation.get("claims")
            else:
                entry["error"] = "evaluation missing"
            summary.append(entry)
            write_index()
            print(f"  run_id {run_id} scored (exit {score.returncode})", flush=True)

    write_index()
    print(f"summary written to {target}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
