"""Mechanical oracle check: do each chosen epic's test files fail at the starting commit
and pass at the baseline commit?

    .venv/bin/python -I docs/open-weight/manifest/check_oracles.py [epic ...]

Source repositories are only read (`git archive`, `git log`); snapshots and installs live in
a scratch directory. Test files are those touched by the epic's own commits and present at
the baseline. For the starting commit, the baseline's test files are copied over it, so the
tests run against the old implementation. Writes oracle_check.csv next to this file.
"""

from __future__ import annotations

import csv
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = Path.home() / "GitRepos"
SCRATCH = Path(os.environ.get("ORACLE_SCRATCH", "/tmp/oracle-scratch"))
REPO_PATHS = {
    "claimcode-app": ROOT / "claimcode" / "claimcode-app",
    "claimcode-payer-rules-engine": ROOT / "claimcode" / "claimcode-payer-rules-engine",
    "agent-observability": ROOT / "helmfast" / "agent-observability",
}
TEST_FILE = re.compile(
    r"(^|/)(tests?|__tests__)/|\.(test|spec)\.[jt]sx?$|(^|/)test_[^/]+\.py$|_test\.py$"
)
RUNNABLE = (".py", ".js", ".cjs", ".mjs", ".ts", ".tsx")
NEEDS_SERVICES = re.compile(r"integration|real_postgres|e2e|playwright")
MISSING_CODE = re.compile(
    r"Cannot find module|ModuleNotFoundError|ImportError|is not a function|is not defined|"
    r"No such file|ENOENT|SyntaxError|Failed to resolve import|does not provide an export|"
    r"is not exported",
)


def git(repo: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["git", "--no-optional-locks", "-C", str(repo), *args],
        capture_output=True,
        text=True,
        check=False,
    )


def has_commit(repo: Path, rev: str) -> bool:
    return git(repo, "cat-file", "-e", rev + "^{commit}").returncode == 0


def epic_pattern(epic: str) -> str:
    if epic.startswith("AO-"):
        return f"{re.escape(epic)}($|[^0-9a-z])"
    return f"epic[ -]?0*{re.escape(epic.lstrip('0'))}($|[^0-9a-z])"


def snapshot(repo: Path, rev: str, dest: Path) -> None:
    if dest.exists():
        return
    dest.mkdir(parents=True)
    archive = subprocess.run(
        ["git", "--no-optional-locks", "-C", str(repo), "archive", rev],
        capture_output=True,
        check=True,
    )
    subprocess.run(["tar", "-x", "-C", str(dest)], input=archive.stdout, check=True)


def run(cmd: list[str], cwd: Path, timeout: int = 900) -> tuple[int, str]:
    try:
        proc = subprocess.run(
            cmd, cwd=cwd, capture_output=True, text=True, timeout=timeout, check=False
        )
    except subprocess.TimeoutExpired:
        return 124, "timeout"
    return proc.returncode, (proc.stdout + proc.stderr)


def runner(
    files: list[str], tree: Path, node_modules: Path | None, python: str = sys.executable
) -> list[list[str]]:
    """One or more commands, by file type."""
    cmds: list[list[str]] = []
    node_tests = [f for f in files if f.endswith((".cjs", ".js", ".mjs")) and "functions/" not in f]
    ts_tests = [f for f in files if f.endswith((".ts", ".tsx")) and not f.startswith("functions/")]
    fn_tests = [f for f in files if f.startswith("functions/") and f.endswith((".ts", ".js"))]
    py_tests = [f for f in files if f.endswith(".py")]
    if node_tests:
        cmds.append(["node", "--test", *node_tests])
    if ts_tests and node_modules is not None:
        cmds.append([str(node_modules / ".bin" / "vitest"), "run", *ts_tests])
    if fn_tests and node_modules is not None:
        rel = [f[len("functions/") :] for f in fn_tests]
        cmds.append([str(node_modules / ".bin" / "vitest"), "run", "--root", "functions", *rel])
    for test in py_tests:
        module = test[:-3].replace("/", ".")
        cmds.append([python, "-m", "unittest", module])
    return cmds


def run_all(
    files: list[str], tree: Path, node_modules: Path | None, python: str = sys.executable
) -> tuple[str, str]:
    """Returns (status, tail). status: pass | fail | not_run."""
    cmds = runner(files, tree, node_modules, python)
    if not cmds:
        return "not_run", "no runnable command"
    worst, tail = "pass", ""
    for cmd in cmds:
        code, out = run(cmd, tree)
        tail += f"$ {' '.join(cmd)[:120]} -> {code}\n" + out[-600:] + "\n"
        if code != 0:
            worst = "fail"
    return worst, tail


def check_repo(epic: str, repo_name: str, base: str, node_modules: Path | None) -> dict:
    repo = REPO_PATHS[repo_name]
    pattern = epic_pattern(epic)
    # Baseline: the run's final commit if present in this repo, else the latest epic commit.
    row = {"epic": epic, "repo": repo_name, "base": base[:12]}
    hashes = git(
        repo, "log", "--all", "--no-merges", "-i", "-E", f"--grep={pattern}", "--format=%H"
    ).stdout.split()
    final = FINALS.get(epic, "")
    baseline = final if final and has_commit(repo, final) else (hashes[0] if hashes else "")
    row["baseline"] = baseline[:12]
    row["baseline_source"] = (
        "completed_run" if baseline == final and baseline else "latest_epic_commit"
    )
    names = git(
        repo, "log", "--all", "--no-merges", "-i", "-E", f"--grep={pattern}", "--name-only",
        "--format=",
    ).stdout.split()  # fmt: skip
    wanted, skipped = [], []
    for name in sorted(set(names)):
        if not TEST_FILE.search(name) or not name.endswith(RUNNABLE):
            continue
        if git(repo, "cat-file", "-e", f"{baseline}:{name}").returncode != 0:
            continue
        (skipped if NEEDS_SERVICES.search(name) else wanted).append(name)
    row["test_files"] = len(wanted)
    row["skipped_needs_services"] = len(skipped)
    if not baseline or not wanted:
        row.update(verdict="not_run", detail="no runnable test files at baseline")
        return row
    base_tree = SCRATCH / epic / repo_name / "B"
    final_tree = SCRATCH / epic / repo_name / "F"
    snapshot(repo, base, base_tree)
    snapshot(repo, baseline, final_tree)
    modules = node_modules
    for tree in (final_tree, base_tree):
        link = tree / "node_modules"
        if modules is not None and not link.exists():
            link.unlink(missing_ok=True)
            link.symlink_to(modules)
    if node_modules is None and (final_tree / "package-lock.json").exists():
        install = run(["npm", "ci", "--silent", "--no-audit", "--no-fund"], final_tree, 900)
        row["install"] = f"npm ci -> {install[0]}"
        for tree in (base_tree,):
            if not (tree / "node_modules").exists():
                (tree / "node_modules").symlink_to(final_tree / "node_modules")
        modules = final_tree / "node_modules"
    fn_modules = os.environ.get("FUNCTIONS_NODE_MODULES")
    if fn_modules and repo_name == "claimcode-app":
        for tree in (final_tree, base_tree):
            target = tree / "functions" / "node_modules"
            if target.parent.exists() and not target.exists():
                target.unlink(missing_ok=True)
                target.symlink_to(fn_modules)
    # Overlay baseline test files (and node config) onto the starting commit.
    for name in wanted:
        target = base_tree / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(final_tree / name, target)
    if not (base_tree / "package.json").exists() and (final_tree / "package.json").exists():
        shutil.copy2(final_tree / "package.json", base_tree / "package.json")
    f_status, f_tail = run_all(wanted, final_tree, modules)
    b_status, b_tail = run_all(wanted, base_tree, modules)
    row["baseline_result"] = f_status
    row["base_result"] = b_status
    if f_status != "pass":
        row.update(verdict="baseline_fails", detail=f_tail[-500:])
    elif b_status == "pass":
        row.update(verdict="not_discriminating", detail="tests also pass at the starting commit")
    elif MISSING_CODE.search(b_tail):
        row.update(verdict="fails_missing_code", detail=b_tail[-500:])
    else:
        row.update(verdict="confirmed_fail_to_pass", detail=b_tail[-300:])
    return row


FINALS: dict[str, str] = {}


def main() -> int:
    only = set(sys.argv[1:])
    manifest = list(csv.DictReader((HERE / "epics.csv").open(encoding="utf-8")))
    node_modules = (
        Path(os.environ["APP_NODE_MODULES"]) if os.environ.get("APP_NODE_MODULES") else None
    )
    rows = []
    for epic_row in manifest:
        epic = epic_row["epic"]
        if epic_row["slot"] in ("unselected", "reserve") or (only and epic not in only):
            continue
        FINALS[epic] = epic_row["completed_final_commit"]
        for pair in epic_row["base_commit"].split():
            repo_name, base = pair.split("@")
            app_modules = node_modules if repo_name == "claimcode-app" else None
            result = check_repo(epic, repo_name, base, app_modules)
            rows.append(result)
            print(
                f"{epic:6} {repo_name:30} files={result.get('test_files')} "
                f"F={result.get('baseline_result')} B={result.get('base_result')} "
                f"-> {result['verdict']}",
                flush=True,
            )
    out = HERE / "oracle_check.csv"
    fields = [
        "epic", "repo", "base", "baseline", "baseline_source", "test_files",
        "skipped_needs_services", "install", "baseline_result", "base_result", "verdict", "detail",
    ]  # fmt: skip
    existing = {}
    if out.exists() and only:
        existing = {(r["epic"], r["repo"]): r for r in csv.DictReader(out.open(encoding="utf-8"))}
    for row in rows:
        existing[(row["epic"], row["repo"])] = row
    with out.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(existing.values() if only else rows)
    return 0


if __name__ == "__main__":
    sys.exit(main())
