"""Tiny repeat of configuration A: one fresh run of each Stage 1B goal, in parallel.

    set -a; . ./.env; set +a
    .venv/bin/python -I docs/open-weight/stage1b/repeat_a.py

Starts six replay.py runs at once (results labelled a-r1). While they run, nothing else spends
on the key, so the key's usage counter gives their exact cost. A watcher stops every run if that
cost passes the ceiling. Prints the exact total and per-run token estimates at the end.
"""

from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / "screen"))
import replay
import run_screen as rs

LABEL = "a-r1"
CEILING_USD = 3.5  # exact key movement, all runs together
RUN_CAP_USD = 1.0  # per run, token estimate times the cost margin
GOALS = ["I1-092-safe-rendering", "I2-094-safe-claiming", "I3-093-policy-captures",
         "I4-093-whole-document", "I5-095-providers", "I6-091-contract-app"]  # fmt: skip
PYTHON = replay.REPO / ".venv" / "bin" / "python"


def main() -> int:
    if not os.environ.get("OPENROUTER_API_KEY"):
        print("OPENROUTER_API_KEY is not set")
        return 2
    before = rs.counter_usage()
    logs = replay.ROOT / "a-r1-logs"
    logs.mkdir(parents=True, exist_ok=True)
    procs = {}
    for goal in GOALS:
        cmd = [str(PYTHON), "-I", str(HERE / "replay.py"), "--config", "a", "--label", LABEL,
               "--test", goal, "--cap-usd", str(RUN_CAP_USD), "--max-hours", "2"]  # fmt: skip
        log = (logs / f"{goal}.log").open("w", encoding="utf-8")
        procs[goal] = subprocess.Popen(
            cmd, stdout=log, stderr=subprocess.STDOUT, start_new_session=True
        )
    stopped = False
    while any(p.poll() is None for p in procs.values()):
        time.sleep(60)
        now = rs.counter_usage()
        if before is not None and now is not None and now - before > CEILING_USD and not stopped:
            stopped = True
            print(
                f"stopping all runs: ${now - before:.2f} passed the ${CEILING_USD} ceiling",
                flush=True,
            )
            for p in procs.values():
                if p.poll() is None:
                    os.killpg(p.pid, signal.SIGTERM)
    after = rs.settled_usage()
    exact = (after - before) if before is not None and after is not None else None
    estimate = 0.0
    for goal in GOALS:
        for path in (replay.ROOT / LABEL / goal).glob("*/result.json"):
            result = json.loads(path.read_text(encoding="utf-8"))
            estimate += result.get("token_cost_usd", 0.0)
            print(f"{goal}: {result['final_state']}, hidden tests {result.get('oracle_status')}, "
                  f"{result.get('checks_passed', '-')}/{result.get('checks_total', '-')} checks, "
                  f"${result['token_cost_usd']} estimated, {result['seconds'] / 60:.0f} min")  # fmt: skip
    print(f"total: exact key movement ${exact}, token estimate ${estimate:.2f}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
