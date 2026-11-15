"""Acceptance run for `--path custom`: I1 with the worker on DeepSeek, the rest on subscription.

    set -a; . ./.env; set +a
    .venv/bin/python -I docs/open-weight/stage1b/custom_check.py

Unlike replay.py this keeps your normal HOME, so the Claude and Codex roles use your signed-in
plans. It prints the run's saved path and roles. Nothing is pushed, merged or deployed.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / "screen"))
import replay

TEST = "I1-092-safe-rendering"


def main() -> int:
    if not os.environ.get("OPENROUTER_API_KEY"):
        print("OPENROUTER_API_KEY is not set", file=sys.stderr)
        return 2
    run_dir = replay.prepare("custom", TEST, label="custom-mix")
    workspace = run_dir / "workspace"
    request = (run_dir / "request.md").read_text(encoding="utf-8").strip()
    cmd = [str(replay.DEV_ORCH), "run", request, "--path", "custom", "--goal", TEST]
    for criterion in json.loads((run_dir / "criteria.json").read_text(encoding="utf-8")):
        cmd += ["--criterion", criterion]
    print(run_dir, flush=True)
    with (run_dir / "dev-orch.out").open("w", encoding="utf-8") as out:
        code = subprocess.run(
            cmd, cwd=workspace, env={**os.environ, **replay.GIT_IDENTITY},
            stdout=out, stderr=subprocess.STDOUT, check=False,
        ).returncode  # fmt: skip
    print(f"dev-orch exit {code}")
    for manifest in workspace.glob(".ai/runs/*/manifest.json"):
        saved = json.loads(manifest.read_text(encoding="utf-8"))
        print(saved["run_id"], saved["status"], "run_path =", saved.get("run_path"))
        for role, binding in saved["roles"].items():
            print(f"  {role:24} {binding['adapter']:6} {binding['model_alias']}")
    print_cost(workspace)
    return code


def print_cost(workspace: Path) -> None:
    """DeepSeek roles only: the subscription roles have no per-token price."""
    fresh, cached, out = replay.PRICES["@preset/dorch-deepseek"]
    cost = 0.0
    for event in replay.token_events(workspace):
        if event.get("model") != "@preset/dorch-deepseek":
            continue
        usage = event["usage"]
        tokens_in = usage.get("input_tokens", 0) + usage.get("cache_creation_tokens", 0)
        cost += (tokens_in * fresh + usage.get("cached_input_tokens", 0) * cached
                 + usage.get("output_tokens", 0) * out) / 1e6  # fmt: skip
    print(f"DeepSeek token estimate ${cost:.3f} (billed about ${cost * replay.COST_UPLIFT:.3f})")


if __name__ == "__main__":
    sys.exit(main())
