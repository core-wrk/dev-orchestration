"""Re-grade saved non-implementation runs with the current grader, without calling any model.

    .venv/bin/python -I docs/open-weight/screen/regrade.py --models qwen,dsflash

Takes each model's latest completed run per test, feeds the saved answer back through
`grade_run`, and prints one line per test. Items the grader leaves for a person (planning,
plan review, wrongly rejected patches, long-context spot checks) show the saved answer so
they can be graded against answer-keys.md. Writes regrade-scores.csv.
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import run_screen as rs  # noqa: E402

TESTS = [t["id"] for t in rs.CATALOG["tests"] if t["job"] != "implement"]
OUT = HERE / "regrade-scores.csv"


def latest_completed(model_dir: Path, test_id: str) -> Path | None:
    for run in sorted((model_dir / test_id).glob("*/"), reverse=True):
        result = run / "result.json"
        if result.exists() and json.loads(result.read_text(encoding="utf-8"))["status"] == "completed":
            return run
    return None


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--models", default="qwen")
    parser.add_argument("--tests", default=",".join(TESTS))
    args = parser.parse_args()
    rows = []
    for model_key in args.models.split(","):
        for test_id in args.tests.split(","):
            run = latest_completed(rs.RUNS / model_key, test_id)
            if run is None:
                continue
            saved = json.loads((run / "result.json").read_text(encoding="utf-8"))
            test = rs.catalog_entry(test_id)
            key = json.loads((rs.KEYS / f"{test_id}.json").read_text(encoding="utf-8"))
            grade = rs.grade_run(test, key, run, saved.get("output"), "completed")
            rows.append({
                "model": rs.MODELS.get(model_key, model_key), "test": test_id, "job": test["job"],
                "before": saved.get("pass", ""), "after": grade.get("pass", ""),
                "needs_human": grade.get("needs_human", ""),
                "critical": "; ".join(grade.get("critical", [])) if isinstance(grade.get("critical"), list) else "",
                "run_dir": str(run),
            })  # fmt: skip
            print(f"{model_key:8} {test_id:26} before={rows[-1]['before']!s:5} after={rows[-1]['after']!s:5} "
                  f"{rows[-1]['needs_human']}", flush=True)
    if rows:
        with OUT.open("w", encoding="utf-8", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
            writer.writeheader()
            writer.writerows(rows)
    return 0


if __name__ == "__main__":
    sys.exit(main())
