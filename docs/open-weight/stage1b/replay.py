"""Stage 1B replay: run the real `dev-orch run` on one historical goal with a role configuration.

    set -a; . ./.env; set +a
    .venv/bin/python -I docs/open-weight/stage1b/replay.py --config a --test I1-092-safe-rendering

What it does, in order:
  1. copies the Stage 1A snapshot for the test (no git history, hidden tests and answers kept
     elsewhere), deletes the historical plan files and the run's inputs folder, and commits;
  2. writes the chosen role file (roles-a.yaml / roles-b.yaml) into .ai/project.yaml;
  3. starts `dev-orch run` with a private HOME, a `claude` shim that runs the real Claude CLI
     inside the screen's macOS sandbox, and a minimal environment (no Anthropic login);
  4. watches wall time and OpenRouter spend, and ends the run if either cap is passed;
  5. copies the final worktree, lays the hidden tests over it and scores every check.

Nothing is pushed, merged or deployed. Results go to stage1b-runs/ next to the screen's runs.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import time
import uuid
from datetime import UTC, datetime
from pathlib import Path

import yaml

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "screen"))
import rescore
import run_screen as rs

REPO = HERE.parents[2]
DEV_ORCH = REPO / ".venv" / "bin" / "dev-orch"
ROOT = rs.HOME / "stage1b-runs"
EPICS = {
    e["test"]: e for e in yaml.safe_load((HERE / "epics.yaml").read_text(encoding="utf-8"))["runs"]
}
ROLE_TIMEOUT_SECONDS = 1800
# Defaults, per run. An epic that needs more is a result (over budget), not a crash.
DEFAULT_CAP_USD = 3.0
DEFAULT_MAX_HOURS = 3.0
# List prices per million tokens at the pinned primary providers (DeepInfra fp8 for DeepSeek,
# Modal for Qwen), as (uncached input, cached input, output). Cost is computed from the
# tokens dev-orch records, so runs can go in parallel (the key's spend counter is shared).
PRICES = {
    "@preset/dorch-deepseek": (0.098, 0.003, 0.294),
    "@preset/dorch-qwen": (0.04, 0.020, 2.30),
}


# Token-based cost ran about 30% below OpenRouter's charge on the first run ($0.166 against
# $0.238), so spend caps use the estimate times this margin.
COST_UPLIFT = 1.55  # 1.45 until the six-run repeat measured 1.55


def token_events(workspace: Path) -> list[dict]:
    events = []
    for path in workspace.glob(".ai/runs/*/events.jsonl"):
        for line in path.read_text(encoding="utf-8").splitlines():
            try:
                event = json.loads(line)
            except ValueError:
                continue
            if event.get("event") == "token_usage" and event.get("usage"):
                events.append(event)
    return events


def token_cost(workspace: Path) -> tuple[float, dict[str, float]]:
    """Total and per-role cost in dollars from the recorded token counts."""
    by_role: dict[str, float] = {}
    for event in token_events(workspace):
        usage, model = event["usage"], event.get("model", "")
        if model not in PRICES:
            raise ValueError(f"no price for model {model!r}")
        fresh, cached, out = PRICES[model]
        tokens_in = usage.get("input_tokens", 0) + usage.get("cache_creation_tokens", 0)
        cost = (tokens_in * fresh + usage.get("cached_input_tokens", 0) * cached
                + usage.get("output_tokens", 0) * out) / 1e6  # fmt: skip
        by_role[event["role"]] = by_role.get(event["role"], 0.0) + cost
    return sum(by_role.values()), by_role


GIT_IDENTITY = {
    "GIT_AUTHOR_NAME": "stage1b", "GIT_AUTHOR_EMAIL": "stage1b@example.invalid",
    "GIT_COMMITTER_NAME": "stage1b", "GIT_COMMITTER_EMAIL": "stage1b@example.invalid",
}  # fmt: skip


def git(cwd: Path, *args: str) -> str:
    proc = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, check=False,
                          env={**os.environ, **GIT_IDENTITY})  # fmt: skip
    if proc.returncode:
        raise RuntimeError(f"git {' '.join(args)} failed: {proc.stderr.strip()[:300]}")
    return proc.stdout


def prepare(config: str, test_id: str, label: str | None = None) -> Path:
    test = rs.catalog_entry(test_id)
    entry = EPICS[test_id]
    stamp = datetime.now(UTC).strftime("%Y%m%d-%H%M%S") + "-" + uuid.uuid4().hex[:4]
    run_dir = ROOT / (label or config) / test_id / stamp
    run_dir.parent.mkdir(parents=True, exist_ok=True)
    shutil.copytree(rs.TESTS / test_id, run_dir, symlinks=True)
    workspace = run_dir / "workspace"
    exclude = workspace / ".git" / "info" / "exclude"
    exclude.parent.mkdir(parents=True, exist_ok=True)
    with exclude.open("a", encoding="utf-8") as handle:
        handle.write("\n.ai/runs/\nnode_modules\n")
    inputs = run_dir / "inputs"
    criteria = json.loads((inputs / "criteria.json").read_text(encoding="utf-8"))
    # I6 reads the engine's published contract files from inputs/engine-contracts: keep them in the repo.
    if (inputs / "engine-contracts").exists():
        shutil.copytree(
            inputs / "engine-contracts", workspace / "inputs" / "engine-contracts", symlinks=True
        )
    shutil.copy2(inputs / "criteria.json", run_dir / "criteria.json")
    shutil.copy2(HERE / "requests" / f"{test_id}.md", run_dir / "request.md")
    shutil.rmtree(inputs)  # holds the approved plan, which the model must write for itself
    for name in entry.get("remove_files", []):
        (workspace / name).unlink(missing_ok=True)
    # Role routing for this configuration.
    project_path = workspace / ".ai" / "project.yaml"
    project = yaml.safe_load(project_path.read_text(encoding="utf-8"))
    roles = yaml.safe_load((HERE / f"roles-{config}.yaml").read_text(encoding="utf-8"))["roles"]
    for spec in roles.values():
        spec["timeout_seconds"] = ROLE_TIMEOUT_SECONDS
    project["roles"] = roles
    project_path.write_text(yaml.safe_dump(project, sort_keys=False), encoding="utf-8")
    git(workspace, "add", "-A")
    git(workspace, "commit", "-q", "--allow-empty", "-m", "stage1b: roles, plan files removed")
    (run_dir / "home").mkdir()
    (run_dir / "tmp").mkdir(exist_ok=True)
    (run_dir / "meta.json").write_text(json.dumps({
        "config": config, "label": label or config, "test": test_id, "repo": test["repo"], "criteria": criteria,
        "framework_commit": subprocess.run(["git", "rev-parse", "HEAD"], cwd=REPO, capture_output=True,
                                           text=True, check=False).stdout.strip(),
        "dev_orch_version": subprocess.run([str(DEV_ORCH), "--version"], capture_output=True,
                                           text=True, check=False).stdout.strip(),
    }, indent=1), encoding="utf-8")  # fmt: skip
    return run_dir


def environment(run_dir: Path, repo_key: str) -> dict[str, str]:
    """A minimal environment: no Anthropic login, the OpenRouter key, and the sandboxed `claude`."""
    wrapper = rs.make_wrapper(run_dir, repo_key, rs.MODELS["dsflash"])
    shim = run_dir / "bin"
    shim.mkdir(exist_ok=True)
    (shim / "claude").unlink(missing_ok=True)
    (shim / "claude").symlink_to(wrapper)
    path = [str(shim)]
    if repo_key == "engine":
        path.append(str(rs.ENGINE_BIN))
    path += [p for p in os.environ["PATH"].split(":") if p]
    return {
        "PATH": ":".join(path), "HOME": str(run_dir / "home"), "TMPDIR": str(run_dir / "tmp"),
        "OPENROUTER_API_KEY": os.environ["OPENROUTER_API_KEY"],
        "LANG": os.environ.get("LANG", "en_US.UTF-8"), "TERM": "dumb", **GIT_IDENTITY,
    }  # fmt: skip


def run_dev_orch(
    run_dir: Path, test_id: str, env: dict[str, str], cap_usd: float, max_hours: float
) -> dict:
    workspace = run_dir / "workspace"
    request = (run_dir / "request.md").read_text(encoding="utf-8").strip()
    criteria = json.loads((run_dir / "criteria.json").read_text(encoding="utf-8"))
    cmd = [str(DEV_ORCH), "run", request, "--path", "deepseek",
           "--goal", EPICS[test_id].get("goal", test_id)]  # fmt: skip
    for criterion in criteria:
        cmd += ["--criterion", criterion]
    started = time.monotonic()
    out = (run_dir / "dev-orch.out").open("w", encoding="utf-8")
    proc = subprocess.Popen(cmd, cwd=workspace, env=env, stdout=out, stderr=subprocess.STDOUT,
                            start_new_session=True)  # fmt: skip
    ended = ""
    while proc.poll() is None:
        time.sleep(30)
        elapsed = time.monotonic() - started
        spent = token_cost(workspace)[0] * COST_UPLIFT
        if spent > cap_usd:
            ended = f"over_budget: ${spent:.2f} passed the ${cap_usd:.2f} cap"
        elif elapsed > max_hours * 3600:
            ended = f"timeout: {elapsed / 3600:.1f} hours passed the {max_hours} hour cap"
        if ended:
            os.killpg(proc.pid, signal.SIGTERM)
            try:
                proc.wait(timeout=60)
            except subprocess.TimeoutExpired:
                os.killpg(proc.pid, signal.SIGKILL)
            break
    out.close()
    text = (run_dir / "dev-orch.out").read_text(encoding="utf-8")
    state = re.findall(r"^\S+: ([A-Z_]+)\s*$", text, re.MULTILINE)
    return {
        "exit_code": proc.returncode, "final_state": state[-1] if state else "NO_STATE",
        "ended_early": ended, "seconds": round(time.monotonic() - started, 1),
        "spend_usd": round(token_cost(workspace)[0], 4),
    }  # fmt: skip


def collect(run_dir: Path, env: dict[str, str], test_id: str) -> dict:
    """Usage, events and the hidden-test score for the final worktree."""
    workspace = run_dir / "workspace"
    usage = subprocess.run([str(DEV_ORCH), "usage"], cwd=workspace, env=env, capture_output=True,
                           text=True, check=False)  # fmt: skip
    (run_dir / "usage.txt").write_text(usage.stdout + usage.stderr, encoding="utf-8")
    worktrees = sorted(
        (run_dir / "home" / ".dev-orchestration" / "worktrees").glob("*/*")
    ) or sorted((run_dir / "home" / ".dev-orchestration" / "worktrees").glob("*"))
    result: dict = {"worktree": str(worktrees[-1]) if worktrees else ""}
    events = list(workspace.glob(".ai/runs/*/events.jsonl")) + list(
        run_dir.glob("home/.dev-orchestration/**/events.jsonl")
    )
    counts: dict[str, int] = {}
    for path in events:
        for line in path.read_text(encoding="utf-8").splitlines():
            try:
                name = json.loads(line).get("event", "?")
            except ValueError:
                continue
            counts[name] = counts.get(name, 0) + 1
    result["events"] = counts
    total, by_role = token_cost(workspace)
    result["token_cost_usd"] = round(total, 4)
    result["token_cost_by_role"] = {k: round(v, 4) for k, v in by_role.items()}
    if worktrees:
        score_dir = run_dir / "score"
        shutil.rmtree(score_dir, ignore_errors=True)
        score_dir.mkdir()
        shutil.copytree(worktrees[-1], score_dir / "workspace", symlinks=True,
                        ignore=shutil.ignore_patterns(".git"))  # fmt: skip
        # dev-orch removes its linked dependency folders when the run ends: link them back.
        project = yaml.safe_load((workspace / ".ai" / "project.yaml").read_text(encoding="utf-8"))
        for link in project.get("validation_links", []):
            target, source = score_dir / "workspace" / link, workspace / link
            if source.exists() and not target.exists():
                target.parent.mkdir(parents=True, exist_ok=True)
                target.symlink_to(source)
        test = rs.catalog_entry(test_id)
        key = json.loads((rs.KEYS / f"{test_id}.json").read_text(encoding="utf-8"))
        oracle = rs.overlay_and_test(test, key, score_dir)
        result["oracle_status"] = oracle["oracle_status"]
        if not test_id.startswith("I1"):  # I1's tests use node --test; its score is pass or fail
            result["checks"] = rescore.score(test_id, score_dir)
            result["checks_passed"] = sum(result["checks"].values())
            result["checks_total"] = len(result["checks"])
    result["audit"] = rs.audit_run(run_dir, None)
    return result


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--config", choices=["a", "b"])
    parser.add_argument("--test", choices=sorted(EPICS))
    parser.add_argument(
        "--rescore", type=Path, help="re-score a finished run folder; no model calls"
    )
    parser.add_argument(
        "--label", help="results folder name, e.g. a-v2, when the framework changed"
    )
    parser.add_argument("--cap-usd", type=float, default=DEFAULT_CAP_USD)
    parser.add_argument("--max-hours", type=float, default=DEFAULT_MAX_HOURS)
    args = parser.parse_args()
    if args.rescore:
        run_dir = args.rescore
        saved = json.loads((run_dir / "result.json").read_text(encoding="utf-8"))
        env = environment(run_dir, rs.catalog_entry(saved["test"])["repo"])
        saved.update(collect(run_dir, env, saved["test"]))
        (run_dir / "result.json").write_text(
            json.dumps(saved, indent=1, default=str), encoding="utf-8"
        )
        print(f"{saved['config']} {saved['test']}: hidden tests {saved.get('oracle_status')}, "
              f"{saved.get('checks_passed', '-')}/{saved.get('checks_total', '-')} checks")  # fmt: skip
        return 0
    if not args.config or not args.test:
        parser.error("--config and --test are required unless --rescore is given")
    if not os.environ.get("OPENROUTER_API_KEY"):
        print("OPENROUTER_API_KEY is not set")
        return 2
    run_dir = prepare(args.config, args.test, args.label)
    print(f"run folder: {run_dir}", flush=True)
    env = environment(run_dir, rs.catalog_entry(args.test)["repo"])
    run = run_dev_orch(run_dir, args.test, env, args.cap_usd, args.max_hours)
    result = {**json.loads((run_dir / "meta.json").read_text(encoding="utf-8")), **run,
              **collect(run_dir, env, args.test)}  # fmt: skip
    (run_dir / "result.json").write_text(
        json.dumps(result, indent=1, default=str), encoding="utf-8"
    )
    passed = result.get("oracle_status") == "pass"
    print(f"{args.config} {args.test}: {run['final_state']}, hidden tests {'pass' if passed else 'fail'}, "
          f"{result.get('checks_passed', '-')}/{result.get('checks_total', '-')} checks, "
          f"${run['spend_usd']}, {run['seconds']:.0f}s {run['ended_early']}", flush=True)  # fmt: skip
    return 0


if __name__ == "__main__":
    sys.exit(main())
