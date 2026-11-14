"""Ask an independent frontier model (GPT-6.1 Sol through the Codex CLI) to judge the blocking
findings that DeepSeek and Qwen raised on the six "clean" plans and on PR2.

    set -a; . ./.env; set +a
    .venv/bin/python -I docs/open-weight/stage1b/plan_review/judge.py

Each finding is judged on its own run: the judge sees the plan, the finding and the repository
snapshot (read-only in practice, inside the screen's sandbox), not which model wrote the finding
or that the plan was labelled clean. It answers REAL_DEFECT, MINOR_GAP or NOT_A_DEFECT with
evidence. Runs on the ChatGPT subscription, so there is no OpenRouter spend.
"""

from __future__ import annotations

import json
import random
import shutil
import sys
import threading
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "screen"))
import run_screen as rs

from dev_orchestration.adapters.base import AgentRequest
from dev_orchestration.adapters.codex import CodexAdapter

ROOT = rs.HOME / "stage1b-runs" / "judge"
OUT = HERE / "judgments.json"
MODEL = "gpt-6.1-sol"
LANES = 4
SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["verdict", "confidence", "reasoning", "evidence"],
    "properties": {
        "verdict": {"type": "string", "enum": ["REAL_DEFECT", "MINOR_GAP", "NOT_A_DEFECT"]},
        "confidence": {"type": "number"},
        "reasoning": {"type": "string"},
        "evidence": {"type": "array", "items": {"type": "string"}},
    },
}
PROMPT = """You are reviewing a review. A software plan was written for the repository in the
current directory, and a reviewer raised the finding below against it. Decide whether the
finding is right.

## The plan

{plan}

## The reviewer's finding

{finding}

## Your task

Read the plan carefully, and read whatever files in this repository you need to check the
finding's claims (code, tests, docs). The finding may misread the plan, may describe something
the plan does say elsewhere, may be speculation, or may be a genuine gap.

Answer with one verdict:
- REAL_DEFECT: a genuine problem. An engineer who follows the plan as written would produce
  wrong or incomplete work, or the plan contradicts a stated requirement.
- MINOR_GAP: the observation is true but small: an engineer would handle it without harm, or it
  is worth a note and not a rejection of the plan.
- NOT_A_DEFECT: the plan already covers it, the finding misreads the plan or the code, or it is
  speculation the repository does not support.

Give your confidence (0 to 1), your reasoning in at most 150 words, and evidence: quotes from
the plan and file:line references you checked. Do not modify any file."""


def collect() -> list[dict]:
    items = []
    for path in sorted(rs.RUNS.glob("*/P[CR]*/*/result.json")):
        result = json.loads(path.read_text(encoding="utf-8"))
        test = result["test"]
        if result["round"] != "plan-review" or result["status"] != "completed":
            continue
        if not (test.startswith("PC") or test.startswith("PR2")):
            continue
        for finding in (result["output"] or {}).get("findings", []):
            if finding.get("severity") == "blocking":
                items.append({"model": path.parts[-4], "test": test, "finding": finding})
    random.Random(7).shuffle(items)  # order carries no information about the author
    for n, item in enumerate(items, 1):
        item["id"] = f"J{n:02d}"
    return items


def judge(item: dict, adapter_cache: dict) -> dict:
    test = item["test"]
    run_dir = ROOT / item["id"]
    shutil.rmtree(run_dir, ignore_errors=True)
    run_dir.mkdir(parents=True)
    shutil.copytree(rs.TESTS / test / "workspace", run_dir / "workspace", symlinks=True)
    plan = (rs.TESTS / test / "inputs" / "plan.md").read_text(encoding="utf-8")
    finding = item["finding"]
    text = f"{finding.get('summary', '')}\n\nEvidence the reviewer asked for: {finding.get('evidence_required') or 'none given'}"
    if finding.get("file"):
        text += f"\nFile the reviewer named: {finding['file']}"
    schema_path = run_dir / "schema.json"
    schema_path.write_text(json.dumps(SCHEMA), encoding="utf-8")
    wrapper = rs.make_wrapper(run_dir, rs.catalog_entry(test)["repo"], MODEL)
    request = AgentRequest(
        role="finding_judge", prompt=PROMPT.format(plan=plan, finding=text), cwd=run_dir / "workspace",
        model_alias=MODEL, expected_schema=schema_path, timeout_seconds=1500,
    )  # fmt: skip
    result = CodexAdapter(binary=str(wrapper)).run(request)
    rs.keep_newer_codex_login(rs.config_dir_for(run_dir, MODEL) / "auth.json")
    output = result.output
    if isinstance(output, str):
        try:
            output = json.loads(output)
        except ValueError:
            output = {"verdict": "UNPARSED", "reasoning": output[:400]}
    return {**item, "exit_code": result.exit_code, "judgment": output}


def main() -> int:
    items = collect()
    print(f"{len(items)} findings to judge", flush=True)
    results: list[dict] = []
    lock = threading.Lock()

    def worker(chunk: list[dict]) -> None:
        for item in chunk:
            done = judge(item, {})
            with lock:
                results.append(done)
                print(
                    f"{done['id']} {done['test']:20} {done['judgment'].get('verdict')}", flush=True
                )
                OUT.write_text(
                    json.dumps(sorted(results, key=lambda r: r["id"]), indent=1), encoding="utf-8"
                )

    threads = [threading.Thread(target=worker, args=(items[i::LANES],)) for i in range(LANES)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    print("judging done")
    return 0


if __name__ == "__main__":
    sys.exit(main())
