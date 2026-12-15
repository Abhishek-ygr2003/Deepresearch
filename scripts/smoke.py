"""M0 smoke test: one structured call per model role + embeddings, all ledgered.

    python scripts/smoke.py [--config run.yaml]
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from dr.budget import Gate  # noqa: E402
from dr.config import load_config  # noqa: E402
from dr.llm import LLM, LLMError  # noqa: E402
from dr.projects import project_paths  # noqa: E402
from dr.store import Store  # noqa: E402

ROLES = ("planner", "extractor", "writer", "verifier")
SCHEMA = {
    "type": "object",
    "properties": {
        "ok": {"type": "boolean"},
        "role": {"type": "string"},
        "answer": {"type": "string"},
    },
    "required": ["ok", "role", "answer"],
    "additionalProperties": False,
}


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("-c", "--config", default="run.yaml")
    args = parser.parse_args()

    cfg = load_config(args.config)
    paths = project_paths(cfg.paths.data_dir, "smoke")
    store = Store(paths.db)
    run_id = store.new_run("smoke", "M0 smoke test", cfg.model_dump())
    gate = Gate(store, run_id, cfg.budget)
    llm = LLM(cfg.models, gate)
    failures = 0
    status = "failed"

    try:
        try:
            installed = set(llm.models())
        except LLMError as exc:
            print(f"FATAL: {exc}")
            return 1
        print(f"LM Studio: {len(installed)} models, run {run_id}\n")

        for role in ROLES:
            model = getattr(cfg.models, role)
            if model not in installed:
                print(f"{role:10} SKIP  {model} not installed")
                continue
            try:
                result = llm.structured(
                    model,
                    "You are a health check for a local research pipeline.",
                    f'Reply with JSON: ok=true, role="{role}", answer="ready".',
                    SCHEMA,
                    schema_name="health",
                    max_tokens=1024,
                    phase="smoke",
                )
                good = bool(result.get("ok")) and result.get("role") == role
                print(f"{role:10} {'OK  ' if good else 'WARN'}  {model}  -> {result}")
                failures += 0 if good else 1
            except LLMError as exc:
                print(f"{role:10} FAIL  {model}  {exc}")
                failures += 1

        try:
            vectors = llm.embed(["solid-state batteries are scaling", "a second, unrelated sentence"])
            dims = [len(v) for v in vectors]
            print(f"{'embedder':10} OK    {cfg.models.embedder}  -> dims {dims}")
            if not dims or len(set(dims)) != 1:
                failures += 1
        except LLMError as exc:
            print(f"{'embedder':10} FAIL  {exc}")
            failures += 1

        totals = store.totals(run_id)
        print(f"\nledger: {totals['calls']} calls, {totals['in']} in / {totals['out']} out tokens, "
              f"{totals['wall_ms']} ms")
        print(f"db: {paths.db}")
        if totals["calls"] == 0:
            failures += 1
        status = "done" if failures == 0 else "failed"
        print("RESULT:", "ok" if failures == 0 else f"{failures} problem(s)")
        return 0 if failures == 0 else 1
    finally:
        store.set_run(run_id, status=status, phase=status, stop_requested=0)
        store.close()
        llm.close()


if __name__ == "__main__":
    raise SystemExit(main())
