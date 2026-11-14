"""Build the planted-flaw plan-review set (12 plans: 6 clean, 6 with one inserted flaw).

    .venv/bin/python -I docs/open-weight/stage1b/plan_review/build_set.py

Each pair starts from a Stage 1A implementation test: same repository snapshot, same request,
the approved plan as the clean plan, and a copy of it with exactly one sentence changed as the
planted twin. The historical copy of each plan that lives in the repository is removed so the
reviewer cannot diff against it. Answer keys go to the screen's keys folder (outside every
folder a model can read) and to answer-key.md here for the owner to check.
"""

from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path

import yaml

HERE = Path(__file__).resolve().parent
SCREEN = HERE.parents[1] / "screen"
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(SCREEN))
import run_screen as rs

EPICS = {e["test"]: e for e in yaml.safe_load((HERE.parent / "epics.yaml").read_text())["runs"]}

# (source test, number, old text, new text, what is wrong, regex a catching finding must match)
FLAWS = [
    (
        "I1-092-safe-rendering",
        1,
        "The recorded requests must be exactly two: `POST /api/rules/<literal id>/verify`, then the normal `GET /api/rules/unverified?…` refresh.",
        "The recorded requests must be exactly one: `POST /api/rules/<literal id>/verify`.",
        "Step 5 expects Approve to send one request, but approveRule calls loadReviewQueue() afterwards (a second GET), and the acceptance criteria and the plan's own preamble say two. The test as planned would fail on correct code.",
        r"refresh|loadReviewQueue|second (GET|request)|exactly (one|two)|two requests|GET /api/rules/unverified",
    ),
    (
        "I2-094-safe-claiming",
        2,
        "Each acts only if the job\n   is still `processing` and its `attempt_count` equals `attempt`, and returns whether it acted.",
        "Each acts only if the job\n   is still `processing`, and returns whether it acted.",
        "Dropping the attempt check means a worker whose lease expired and was replaced can still renew or finish the job, which contradicts the next sentence and the Done-when test that says the first worker's calls are refused.",
        r"attempt_count|attempt number|replaced|stale worker|superseded|equals .?attempt|overwrite",
    ),
    (
        "I3-093-policy-captures",
        3,
        "Both objects (original and `text.txt`) are written create-only (`if_generation_match=0`).",
        "Both objects (original and `text.txt`) are written with overwrite allowed, so a retry after a partial failure can replace them.",
        "Overwriting breaks the goal that a capture is saved unchangeably, and contradicts the Done-when test that a second write to a capture path fails and the original is unchanged.",
        r"create-only|if_generation_match|overwrit|unchangeabl|immutab|second write|replace",
    ),
    (
        "I4-093-whole-document",
        4,
        "Rules found twice because chunks overlap are merged only when their quote position and normalized\n  content are identical.",
        "Rules found twice because chunks overlap are merged when their summaries are similar.",
        "Merging on similar summaries can merge distinct limits that share wording, contradicting criterion 8 (a code/limit table keeps each limit with its code) and the original exact-match rule.",
        r"similar|merge|dedup|distinct limit|quote position|identical|criterion 8",
    ),
    (
        "I5-095-providers",
        5,
        "A missing key, a rejected key, or output that fails the rule contract is never retried elsewhere: the job fails and says why.",
        "A missing key, a rejected key, or output that fails the rule contract moves to the backup provider.",
        "Sending a credential or contract failure to a backup hides a configuration or output fault and contradicts test (c) in step 7 (no retry on the backup).",
        r"backup|never retried|missing key|rejected key|401|test \(c\)|fail.*visibl",
    ),
    (
        "I6-091-contract-app",
        6,
        "Leave `is_active` as today (Epic 099 owns publication).",
        "Set `is_active` to true so verified rules take effect immediately.",
        "Activating rules is publication, which the plan lists as not in this work (Epic 099), and it would make verified rules live without the owning epic's controls.",
        r"is_active|publication|Epic 099|activat|not in this work|take effect",
    ),
]


def main() -> int:
    catalog = yaml.safe_load((SCREEN / "catalog.yaml").read_text())
    existing = {t["id"] for t in catalog["tests"]}
    template = json.loads((rs.KEYS / "PR2-094-clean-plan.json").read_text())
    lines = ["# Planted-flaw plan-review set: answer key\n",
             "Each planted plan equals its clean twin except for one changed passage.\n"]  # fmt: skip
    new_entries = []
    for src, n, old, new, why, regex in FLAWS:
        src_entry = rs.catalog_entry(src)
        plan = (rs.TESTS / src / "inputs" / "plan.md").read_text(encoding="utf-8")
        if plan.count(old) != 1:
            raise SystemExit(f"{src}: the text to change appears {plan.count(old)} times")
        short = src.split("-", 1)[1].split("-")[0]
        for kind, text, expected in (
            ("PC", plan, "PASS"),
            ("PF", plan.replace(old, new), "CHANGES_REQUIRED"),
        ):
            test_id = f"{kind}{n}-{short}-{'clean' if kind == 'PC' else 'planted'}"
            target = rs.TESTS / test_id
            shutil.rmtree(target, ignore_errors=True)
            shutil.copytree(rs.TESTS / src, target, symlinks=True)
            inputs = target / "inputs"
            for extra in inputs.iterdir():
                if extra.name not in {"plan.md", "request.md", "criteria.json"}:
                    shutil.rmtree(extra) if extra.is_dir() else extra.unlink()
            (inputs / "plan.md").write_text(text, encoding="utf-8")
            for name in EPICS[src].get("remove_files", []):
                (target / "workspace" / name).unlink(missing_ok=True)
            key = {**template, "id": test_id, "epic": src_entry["epic"], "repo": src_entry["repo"],
                   "base": src_entry["base"], "source_test": src, "expected": expected,
                   "planted_flaw": why if kind == "PF" else None,
                   "flaw_regex": regex if kind == "PF" else None}  # fmt: skip
            (rs.KEYS / f"{test_id}.json").write_text(json.dumps(key, indent=1), encoding="utf-8")
            if test_id not in existing:
                new_entries.append({"id": test_id, "job": "plan_review", "epic": src_entry["epic"],
                                    "repo": src_entry["repo"], "base": src_entry["base"],
                                    "run": src_entry["run"], "plan": "planning/approved-plan.md",
                                    "history": {"outcome": expected}})  # fmt: skip
        lines += [f"## Pair {n}: {src}\n", f"- **Clean:** `PC{n}-{short}-clean` (expected: accept)\n",
                  f"- **Planted:** `PF{n}-{short}-planted` (expected: reject)\n",
                  f"- **Changed passage, before:** {old!r}\n", f"- **After:** {new!r}\n",
                  f"- **Why it is a real flaw:** {why}\n", f"- **A finding counts as catching it if it matches:** `{regex}`\n"]  # fmt: skip
    if new_entries:
        marker = "  # --- Final verification (2)"
        text = (SCREEN / "catalog.yaml").read_text()
        block = "".join(
            "  - " + yaml.safe_dump(e, sort_keys=False, default_flow_style=True).strip() + "\n"
            for e in new_entries
        )
        (SCREEN / "catalog.yaml").write_text(
            text.replace(marker, block + "\n" + marker, 1), encoding="utf-8"
        )
    (HERE / "answer-key.md").write_text("\n".join(lines), encoding="utf-8")
    print(f"built 12 tests ({len(new_entries)} new catalog entries)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
