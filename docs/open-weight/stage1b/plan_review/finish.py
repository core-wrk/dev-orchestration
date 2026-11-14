"""Run the plan-review reviews that are still missing, in four parallel lanes.

    set -a; . ./.env; set +a
    .venv/bin/python -I docs/open-weight/stage1b/plan_review/finish.py

The first launch stopped on budget guards that cannot work with parallel lanes. This counts the
completed reviews per model and plan and runs only what is missing to reach three each.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "screen"))
import run_screen as rs

REPO = HERE.parents[3]
TESTS = [
    "PC1-092-clean", "PF1-092-planted", "PC2-094-clean", "PF2-094-planted", "PC3-093-clean",
    "PF3-093-planted", "PR1-094-flawed-plan", "PC4-093-clean", "PF4-093-planted", "PC5-095-clean",
    "PF5-095-planted", "PC6-091-clean", "PF6-091-planted", "PR2-094-clean-plan",
]  # fmt: skip
TARGET = 3


def done() -> Counter:
    counts: Counter = Counter()
    for path in rs.RUNS.glob("*/*/*/result.json"):
        r = json.loads(path.read_text(encoding="utf-8"))
        if r["round"] == "plan-review" and r["status"] == "completed":
            counts[(path.parts[-4], r["test"])] += 1
    return counts


def lane(model: str, jobs: list[tuple[str, int]]) -> None:
    env = {**os.environ, "SCREEN_PARALLEL": "1"}
    for test, repeat in jobs:
        cmd = [str(REPO / ".venv/bin/python"), "-I", str(rs.HERE / "run_screen.py"), "--round", "plan-review",
               "--route", "dsflash=@preset/dorch-deepseek", "--route", "qwen=@preset/dorch-qwen",
               "--repeat", str(repeat), "--models", model, "--tests", test]  # fmt: skip
        log = (
            Path.home() / ".dev-orchestration/open-weight-screen/stage1b-runs/pr-finish.log"
        ).open("a")
        subprocess.run(cmd, stdout=log, stderr=subprocess.STDOUT, check=False, env=env, cwd=REPO)


def main() -> int:
    counts = done()
    lanes = []
    for model in ("dsflash", "qwen"):
        jobs = [(t, TARGET - counts[(model, t)]) for t in TESTS if counts[(model, t)] < TARGET]
        print(model, {t: n for t, n in jobs})
        lanes += [(model, jobs[0::2]), (model, jobs[1::2])]
    threads = [threading.Thread(target=lane, args=args) for args in lanes]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    print("plan review finishing runs done")
    return 0


if __name__ == "__main__":
    sys.exit(main())
