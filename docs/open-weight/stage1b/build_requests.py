"""Build each Stage 1B request: the goal, decisions, boundaries and interface, without the plan's steps.

    .venv/bin/python -I docs/open-weight/stage1b/build_requests.py

Reads the Stage 1A inputs (request.md, plan.md) and epics.yaml; writes requests/<test>.md.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

import yaml

HERE = Path(__file__).resolve().parent
TESTS = Path.home() / ".dev-orchestration" / "open-weight-screen" / "tests"


def sections(plan: str) -> dict[str, str]:
    """Split a plan on its headings; the key is the heading text without its '(supplied ...)' tail."""
    found: dict[str, str] = {}
    name, lines = "_intro", []
    for line in plan.splitlines():
        match = re.match(r"^#{2,3} (.+?)\s*$", line)
        if match and not line.startswith("## proposed_plan"):
            found[name] = "\n".join(lines).strip()
            name, lines = re.sub(r" \(supplied.*\)$", "", match.group(1)), []
        else:
            lines.append(line)
    found[name] = "\n".join(lines).strip()
    return found


def build(entry: dict) -> str:
    test = entry["test"]
    inputs = TESTS / test / "inputs"
    request = entry.get("request") or (inputs / "request.md").read_text(encoding="utf-8").strip()
    for old, new in entry.get("request_replace", []):
        if old not in request:
            raise SystemExit(f"{test}: request text to replace not found: {old[:60]!r}")
        request = request.replace(old, new)
    plan = sections((inputs / "plan.md").read_text(encoding="utf-8"))
    parts = [request]
    spec = entry.get("owner_decisions_from")
    if spec:
        body = plan[spec["section"]]
        item = next(ln for ln in body.splitlines() if ln.startswith(spec["item"]))
        parts.append("Owner decisions:\n" + re.sub(r"^\d+\.\s*", "- ", item))
    for name in entry["keep"]:
        if name not in plan:
            raise SystemExit(f"{test}: plan has no section {name!r} (has {sorted(plan)})")
        label = (
            "Interface (the hidden acceptance tests rely on these names)"
            if name == "Interface"
            else name
        )
        parts.append(f"## {label}\n\n{re.sub(r' in step \d+', '', plan[name])}")
    return "\n\n".join(parts) + "\n"


def main() -> int:
    out = HERE / "requests"
    out.mkdir(exist_ok=True)
    for entry in yaml.safe_load((HERE / "epics.yaml").read_text(encoding="utf-8"))["runs"]:
        text = build(entry)
        (out / f"{entry['test']}.md").write_text(text, encoding="utf-8")
        print(f"{entry['test']:28} {len(text):6} chars")
    return 0


if __name__ == "__main__":
    sys.exit(main())
