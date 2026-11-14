"""Check that the Stage 1B role files load with dev-orch's own config models and route as planned.

    .venv/bin/python -I docs/open-weight/stage1b/check_configs.py

No network calls. Exits non-zero on the first mismatch.
"""

from __future__ import annotations

import sys
from pathlib import Path

import yaml

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[2] / "src"))
from dev_orchestration.config.models import RoleConfig

ROLES = {
    "classifier", "planner", "plan_reviewer", "plan_reconciler",
    "implementation_worker", "implementation_reviewer", "verifier",
}  # fmt: skip
DEEPSEEK, QWEN = "@preset/dorch-deepseek", "@preset/dorch-qwen"
EXPECTED = {
    "roles-a.yaml": dict.fromkeys(ROLES, DEEPSEEK),
    "roles-b.yaml": {
        r: QWEN if r in {"classifier", "plan_reviewer", "verifier"} else DEEPSEEK for r in ROLES
    },
}


def main() -> int:
    for name, expected in EXPECTED.items():
        roles = yaml.safe_load((HERE / name).read_text(encoding="utf-8"))["roles"]
        parsed = {role: RoleConfig(**spec) for role, spec in roles.items()}
        if set(parsed) != ROLES:
            print(f"FAIL {name}: roles {sorted(set(parsed) ^ ROLES)} missing or extra")
            return 1
        for role, config in parsed.items():
            if config.model != expected[role] or config.endpoint is None:
                print(f"FAIL {name}: {role} routes to {config.model}, expected {expected[role]}")
                return 1
            if config.endpoint.api_key_env != "OPENROUTER_API_KEY":
                print(f"FAIL {name}: {role} reads its key from {config.endpoint.api_key_env}")
                return 1
        print(f"ok   {name}: {len(parsed)} roles load; models {sorted(set(expected.values()))}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
