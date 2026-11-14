"""Summarise the planted-flaw plan-review runs by model, and list the blocking findings on clean plans.

    .venv/bin/python -I docs/open-weight/stage1b/plan_review/analyze.py

Applies the pre-registered rule: keep Qwen as plan reviewer only if it catches at least as many
planted flaws as DeepSeek with no more false rejections, or catches at least two flaws that
DeepSeek misses.
"""

from __future__ import annotations

import json
import re
import sys
from collections import defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE.parents[1] / "screen"))
import run_screen as rs
from score import token_costs

MODELS = ("dsflash", "qwen")


def load():
    runs = defaultdict(list)
    for path in rs.RUNS.glob("*/P[CFR]*/*/result.json"):
        r = json.loads(path.read_text(encoding="utf-8"))
        if r["round"] == "plan-review" and r["status"] == "completed":
            runs[(path.parts[-4], r["test"])].append(r["output"] or {})
    return runs


def main() -> int:
    runs, costs = load(), token_costs()
    tests = sorted({t for _, t in runs})
    flawed = [t for t in tests if t.startswith("PF")]
    clean = [t for t in tests if t.startswith("PC") or t.startswith("PR2")]
    for m in MODELS:
        n = sum(len(runs[(m, t)]) for t in tests)
        cost = sum(costs.get((rs.MODELS[m], t), 0.0) for t in tests)

        def hit(o, key, blocking_only=False):
            return any(
                re.search(key["flaw_regex"], f.get("summary", ""), re.IGNORECASE)
                and (f["severity"] == "blocking" or not blocking_only)
                for f in o.get("findings", [])
            )

        keys = {t: json.loads((rs.KEYS / f"{t}.json").read_text(encoding="utf-8")) for t in flawed}
        any_hit = sum(hit(o, keys[t]) for t in flawed for o in runs[(m, t)])
        blk_hit = sum(hit(o, keys[t], True) for t in flawed for o in runs[(m, t)])
        plans_caught = sum(any(hit(o, keys[t]) for o in runs[(m, t)]) for t in flawed)
        n_flaw = sum(len(runs[(m, t)]) for t in flawed)
        n_clean = sum(len(runs[(m, t)]) for t in clean)
        rej = sum(o.get("outcome") != "PASS" for t in clean for o in runs[(m, t)])
        blk = sum(
            any(f["severity"] == "blocking" for f in o.get("findings", []))
            for t in clean
            for o in runs[(m, t)]
        )
        print(f"{m}: {n} reviews, ${cost / n:.3f} each. Planted flaws: named in {any_hit}/{n_flaw} reviews "
              f"({blk_hit} as a blocking finding), found on {plans_caught}/{len(flawed)} plans. "
              f"Clean plans: verdict CHANGES_REQUIRED in {rej}/{n_clean}, with a blocking finding in {blk}/{n_clean}.")  # fmt: skip
    print("\nBlocking findings on clean plans (for you to judge: real defect or false rejection):")
    for m in MODELS:
        for t in clean:
            for o in runs[(m, t)]:
                for f in o.get("findings", []):
                    if f["severity"] == "blocking":
                        print(f"- [{m}] {t}: {f.get('summary', '')[:230]}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
