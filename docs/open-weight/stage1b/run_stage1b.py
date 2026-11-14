"""Run Stage 1B: configurations A and B in parallel, six epic goals each, one after another.

    set -a; . ./.env; set +a
    .venv/bin/python -I docs/open-weight/stage1b/run_stage1b.py            # both lanes
    .venv/bin/python -I docs/open-weight/stage1b/run_stage1b.py --lanes a  # one lane

Each lane runs replay.py for I1..I6 in order and skips a test that already has a finished result
in stage1b-runs/<lane>/. Cost comes from recorded tokens, so the lanes can overlap. Before each
run the launcher checks the stage-wide spend estimate and the key's usage; either over its cap
stops that lane. Logs go to stage1b-runs/<lane>.log.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import threading
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / "screen"))
import replay
import run_screen as rs

ORDER = ["I1-092-safe-rendering", "I2-094-safe-claiming", "I3-093-policy-captures",
         "I4-093-whole-document", "I5-095-providers", "I6-091-contract-app"]  # fmt: skip
PYTHON = replay.REPO / ".venv" / "bin" / "python"


def finished(lane: str, test: str) -> bool:
    return any(
        json.loads(p.read_text(encoding="utf-8")).get("final_state")
        for p in (replay.ROOT / lane / test).glob("*/result.json")
    )


def stage_estimate() -> float:
    """Token-based spend of every Stage 1B result so far, with the cap margin."""
    return sum(
        json.loads(p.read_text(encoding="utf-8")).get("token_cost_usd", 0.0) * replay.COST_UPLIFT
        for p in replay.ROOT.glob("*/*/*/result.json")
    )


def lane(name: str, tests: list[str], args: argparse.Namespace) -> None:
    log = (replay.ROOT / f"{name}.log").open("a", encoding="utf-8")
    for test in tests:
        if finished(name, test):
            print(f"[{name}] {test}: already finished, skipping", file=log, flush=True)
            continue
        estimate, key_usage = stage_estimate(), rs.counter_usage() or 0.0
        if estimate > args.stage_cap_usd or key_usage > args.key_ceiling_usd:
            print(f"[{name}] stopping before {test}: stage estimate ${estimate:.2f} "
                  f"(cap ${args.stage_cap_usd}), key usage ${key_usage:.2f} (ceiling ${args.key_ceiling_usd})",
                  file=log, flush=True)  # fmt: skip
            return
        cmd = [str(PYTHON), "-I", str(HERE / "replay.py"), "--config", name, "--test", test,
               "--cap-usd", str(args.run_cap_usd), "--max-hours", str(args.max_hours)]  # fmt: skip
        print(f"[{name}] starting {test}", file=log, flush=True)
        proc = subprocess.run(
            cmd, stdout=log, stderr=subprocess.STDOUT, check=False, env=os.environ.copy()
        )
        print(f"[{name}] {test}: exit {proc.returncode}", file=log, flush=True)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--lanes", default="a")  # configuration B was retired on 2026-11-14
    parser.add_argument("--tests", default=",".join(ORDER))
    parser.add_argument("--run-cap-usd", type=float, default=3.0)
    parser.add_argument("--max-hours", type=float, default=3.0)
    parser.add_argument("--stage-cap-usd", type=float, default=20.0)
    parser.add_argument("--key-ceiling-usd", type=float, default=58.0)
    args = parser.parse_args()
    if not os.environ.get("OPENROUTER_API_KEY"):
        print("OPENROUTER_API_KEY is not set")
        return 2
    replay.ROOT.mkdir(parents=True, exist_ok=True)
    tests = args.tests.split(",")
    threads = [
        threading.Thread(target=lane, args=(name, tests, args)) for name in args.lanes.split(",")
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    print(f"done; stage estimate ${stage_estimate():.2f}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
