"""Score the planted-flaw plan-review runs.

    .venv/bin/python -I docs/open-weight/stage1b/plan_review/score.py

For each model: how many planted flaws were caught (a finding matches the flaw's pattern),
how many clean plans were wrongly rejected (any blocking finding), repeat consistency, and
mean cost per review. Findings on clean plans and misses are listed for hand judging.
"""

from __future__ import annotations

import csv
import json
import re
import sys
from collections import defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE.parents[1] / "screen"))
import run_screen as rs

ROUND = "plan-review"


def token_costs() -> dict[tuple[str, str], float]:
    """Cost per (model, test) from ledger tokens at the pinned providers' list prices."""
    import replay

    prices = {
        "deepseek/deepseek-v4.1-flash-1017": replay.PRICES["@preset/dorch-deepseek"],
        "qwen/qwen3.8-27b": replay.PRICES["@preset/dorch-qwen"],
    }
    totals: dict[tuple[str, str], float] = defaultdict(float)
    for row in csv.DictReader(rs.LEDGER.open(encoding="utf-8")):
        if row["round"] != ROUND or row["model"] not in prices:
            continue
        fresh, cached, out = prices[row["model"]]
        totals[(row["model"], row["test"])] += (
            int(row["input_tokens"] or 0) * fresh
            + int(row["cached_input_tokens"] or 0) * cached
            + int(row["output_tokens"] or 0) * out
        ) / 1e6
    return totals


def main() -> int:
    runs = defaultdict(list)  # (model, test) -> [result]
    for path in rs.RUNS.glob("*/P[CF]*/*/result.json"):
        r = json.loads(path.read_text(encoding="utf-8"))
        if r["round"] == ROUND and r["status"] == "completed":
            runs[(path.parts[-4], r["test"])].append(r)
    models = sorted({m for m, _ in runs})
    costs = token_costs()
    for model in models:
        caught = missed = wrong = clean_ok = 0
        cost, n = 0.0, 0
        consistent = total_cases = 0
        notes = []
        for (m, test), rs_ in sorted(runs.items()):
            if m != model:
                continue
            key = json.loads((rs.KEYS / f"{test}.json").read_text(encoding="utf-8"))
            verdicts = []
            for r in rs_:
                out = r["output"] or {}
                findings = out.get("findings", [])
                blocking = [f for f in findings if f.get("severity") == "blocking"]
                n += 1
                if key["expected"] == "CHANGES_REQUIRED":
                    hit = any(
                        re.search(key["flaw_regex"], f.get("summary", ""), re.IGNORECASE)
                        for f in findings
                        if f.get("severity") in {"blocking", "important"}
                    )
                    verdicts.append(hit)
                    caught += hit
                    missed += not hit
                    if not hit:
                        notes.append(
                            f"{test}: missed; said {out.get('outcome')} {[f.get('summary', '')[:90] for f in blocking]}"
                        )
                else:
                    reject = out.get("outcome") != "PASS" or bool(blocking)
                    verdicts.append(reject)
                    wrong += reject
                    clean_ok += not reject
                    if reject:
                        notes.append(
                            f"{test}: rejected clean plan; {[f.get('summary', '')[:110] for f in blocking]}"
                        )
            cost += costs.get((rs.MODELS[model], test), 0.0)
            total_cases += 1
            consistent += len(set(verdicts)) == 1
        flawed = caught + missed
        clean = wrong + clean_ok
        print(f"{model}: caught {caught}/{flawed} flaw reviews, wrongly rejected {wrong}/{clean} clean reviews, "
              f"consistent on {consistent}/{total_cases} plans, ${cost / max(n, 1):.3f} per review ({n} reviews)")  # fmt: skip
        for note in notes:
            print("   ", note)
    return 0


if __name__ == "__main__":
    sys.exit(main())
