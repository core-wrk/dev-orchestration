"""Acceptance run for `--path subscription --vendor antigravity` on Stage 1B I1.

    .venv/bin/python -I docs/open-weight/stage1b/vendor_check.py

Keeps your normal HOME so `agy` uses your signed-in Antigravity plan. No OpenRouter
spend. Prints the run's saved path, vendor and roles. Nothing is pushed, merged or deployed.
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
VENDOR = sys.argv[1] if len(sys.argv) > 1 else "antigravity"


def main() -> int:
    run_dir = replay.prepare(VENDOR, TEST, label=f"vendor-{VENDOR}")
    workspace = run_dir / "workspace"
    request = (run_dir / "request.md").read_text(encoding="utf-8").strip()
    cmd = [str(replay.DEV_ORCH), "run", request, "--path", "subscription", "--vendor", VENDOR]
    cmd += ["--goal", TEST]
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
        print(saved["run_id"], saved["status"], "path =", saved.get("run_path"),
              "vendor =", saved.get("run_vendor"))  # fmt: skip
        for role, binding in saved["roles"].items():
            print(f"  {role:24} {binding['adapter']:12} {binding['model_alias']}")
    return code


if __name__ == "__main__":
    sys.exit(main())
