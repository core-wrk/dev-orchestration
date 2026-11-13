"""Build the Stage 1A tests from catalog.yaml.

    .venv/bin/python -I docs/open-weight/screen/build_tests.py [test-id ...]

Writes, under $SCREEN_HOME (default ~/.dev-orchestration/open-weight-screen):
  tests/<id>/workspace   repository copy at the start commit: no history, no .ai/runs,
                         one commit, candidate change (if any) left uncommitted
  tests/<id>/inputs      what the role is given: request, criteria, plan, review findings
  keys/<id>.json         answer material, kept outside every workspace
  refs/<id>/             reference trees used only to confirm the oracle

Source repositories are only read (`git archive`, `git diff`, run folders). Writes
docs/open-weight/screen/tests.csv (no answers) next to this file.
"""

from __future__ import annotations

import csv
import json
import os
import secrets
import shutil
import subprocess
import sys
from pathlib import Path

import yaml

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "manifest"))
import check_oracles as co  # noqa: E402

ROOT = Path.home() / "GitRepos"
HOME = Path(os.environ.get("SCREEN_HOME", Path.home() / ".dev-orchestration/open-weight-screen"))
TESTS, KEYS, REFS, DEPS = HOME / "tests", HOME / "keys", HOME / "refs", HOME / "deps"
ENGINE_PY = str(DEPS / "engine-venv" / "bin" / "python")
GIT_ENV = {
    "GIT_AUTHOR_NAME": "screen",
    "GIT_AUTHOR_EMAIL": "screen@example.invalid",
    "GIT_COMMITTER_NAME": "screen",
    "GIT_COMMITTER_EMAIL": "screen@example.invalid",
    "GIT_AUTHOR_DATE": "2026-01-01T00:00:00Z",
    "GIT_COMMITTER_DATE": "2026-01-01T00:00:00Z",
}
CATALOG = yaml.safe_load((HERE / "catalog.yaml").read_text(encoding="utf-8"))


def sh(cmd: list[str], cwd: Path | None = None, **kw) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, check=False, **kw)


def git(repo: Path, *args: str) -> str:
    proc = sh(["git", "--no-optional-locks", "-C", str(repo), *args])
    if proc.returncode != 0:
        raise RuntimeError(f"git {' '.join(args)}: {proc.stderr.strip()}")
    return proc.stdout


def run_folder(repo: Path, run: str) -> Path:
    hits = sorted((repo / ".ai" / "runs").glob(run + "*"))
    if len(hits) != 1:
        raise RuntimeError(f"run {run}: {len(hits)} matches in {repo}")
    return hits[0]


def extract(repo: Path, rev: str, dest: Path) -> None:
    dest.mkdir(parents=True)
    archive = subprocess.run(
        ["git", "--no-optional-locks", "-C", str(repo), "archive", rev],
        capture_output=True,
        check=True,
    )
    subprocess.run(["tar", "-x", "-C", str(dest)], input=archive.stdout, check=True)
    shutil.rmtree(dest / ".ai" / "runs", ignore_errors=True)


def link_deps(tree: Path, repo_key: str) -> None:
    pairs = (
        [(tree / "node_modules", DEPS / "engine-node" / "node_modules")]
        if repo_key == "engine"
        else [
            (tree / "node_modules", DEPS / "app-node" / "node_modules"),
            (tree / "functions" / "node_modules", DEPS / "app-fn" / "node_modules"),
        ]
    )
    for link, target in pairs:
        if link.parent.exists() and not link.exists():
            link.unlink(missing_ok=True)
            link.symlink_to(target)


def split_patch(text: str) -> list[tuple[str, str]]:
    """(path, section) per file in a git patch."""
    sections, current = [], None
    for line in text.splitlines(keepends=True):
        if line.startswith("diff --git "):
            path = line.split(" b/", 1)[1].strip() if " b/" in line else line.split()[-1]
            current = [path, line]
            sections.append(current)
        elif current is not None:
            current[1] += line
    return [(p, s) for p, s in sections]


def candidate_patch(test: dict, repo: Path, base: str, run_dir: Path | None) -> str:
    spec = test["candidate"]
    exclude = set(spec.get("exclude", []))
    if "git_diff" in spec:
        text = git(repo, "diff", "--binary", base, spec["git_diff"])
    else:
        text = (run_dir / spec["run_patch"]).read_text(encoding="utf-8", errors="replace")
    kept = [
        section
        for path, section in split_patch(text)
        if not path.startswith(".ai/") and path not in exclude
    ]
    return "".join(kept)


def apply_plant(tree: Path, name: str) -> dict:
    plant = CATALOG["plants"][name]
    path = tree / plant["file"]
    body = path.read_text(encoding="utf-8")
    found = body.count(plant["old"])
    if found < plant.get("count", 1):
        raise RuntimeError(f"plant {name}: expected text found {found} times in {plant['file']}")
    path.write_text(
        body.replace(plant["old"], plant["new"], plant.get("count", 1)), encoding="utf-8"
    )
    return {"name": name, **plant}


def oracle_files(repo: Path, base: str, ref: str) -> list[str]:
    names = git(repo, "diff", "--name-only", base, ref).split()
    files = []
    for name in names:
        if not co.TEST_FILE.search(name) or not name.endswith(co.RUNNABLE):
            continue
        if co.NEEDS_SERVICES.search(name) or name.startswith(".ai/"):
            continue
        if sh(["git", "-C", str(repo), "cat-file", "-e", f"{ref}:{name}"]).returncode == 0:
            files.append(name)
    return files


def run_tests(tree: Path, files: list[str], repo_key: str) -> tuple[str, str]:
    link_deps(tree, repo_key)
    node_modules = tree / "node_modules"
    python = ENGINE_PY if repo_key == "engine" else sys.executable
    return co.run_all(files, tree, node_modules if node_modules.exists() else None, python)


def count_python_tests(tree: Path, path: str) -> int:
    proc = sh([ENGINE_PY, "-m", "unittest", path[:-3].replace("/", ".")], cwd=tree)
    for line in (proc.stdout + proc.stderr).splitlines():
        if line.startswith("Ran "):
            return int(line.split()[1])
    return 0


def _python_signatures(source: str) -> dict[str, str]:
    """Top-level functions and class methods, as name -> signature text."""
    import ast

    try:
        tree = ast.parse(source)
    except SyntaxError:
        return {}
    found: dict[str, str] = {}

    def describe(node, owner: str = "") -> None:
        name = f"{owner}.{node.name}" if owner else node.name
        if node.name.startswith("_") and not node.name.startswith("__init"):
            return
        found[name] = f"{'async ' if isinstance(node, ast.AsyncFunctionDef) else ''}def {name}({ast.unparse(node.args)})"

    def attributes(cls: ast.ClassDef) -> list[str]:
        """Public instance and class attributes: `self.x = ...` in methods, `x: T` in the body."""
        names: list[str] = []

        def add(target) -> None:
            if isinstance(target, (ast.Tuple, ast.List)):
                for element in target.elts:
                    add(element)
            elif (
                isinstance(target, ast.Attribute)
                and isinstance(target.value, ast.Name)
                and target.value.id == "self"
                and not target.attr.startswith("_")
                and target.attr not in names
            ):
                names.append(target.attr)

        for item in cls.body:
            if isinstance(item, ast.AnnAssign) and isinstance(item.target, ast.Name):
                if not item.target.id.startswith("_") and item.target.id not in names:
                    names.append(item.target.id)
            if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)):
                for node in ast.walk(item):
                    if isinstance(node, ast.Assign):
                        for target in node.targets:
                            add(target)
                    elif isinstance(node, (ast.AnnAssign, ast.AugAssign)):
                        add(node.target)
        return names

    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            describe(node)
        elif isinstance(node, ast.ClassDef):
            found[node.name] = f"class {node.name}"
            for item in node.body:
                if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    describe(item, node.name)
            names = attributes(node)
            if names:
                found[f"{node.name}.<attributes>"] = (
                    f"{node.name} attributes: " + ", ".join(names)
                )
    return found


def _ts_signatures(source: str) -> dict[str, str]:
    import re as _re

    found = {}
    for line in source.splitlines():
        match = _re.match(r"\s*export\s+(default\s+)?(async\s+)?(function|const|class|interface|type)\s+(\w+)", line)
        if match:
            found[match.group(4)] = line.strip().rstrip("{").strip()
    return found


def interface_section(repo: Path, base: str, ref: str, oracle_test_files: list[str]) -> str:
    """Option (a): what a thorough plan would state -- test files and public signatures."""
    lines = ["", "## Interface (supplied with the plan for this test)", ""]
    lines.append("Hidden acceptance tests will be run from these paths after you finish:")
    lines += [f"- `{name}`" for name in oracle_test_files]
    lines += ["", "Public names and signatures the change must provide (new or changed):", ""]
    changed = git(repo, "diff", "--name-only", base, ref).split()
    for name in changed:
        if name.startswith(".ai/") or TEST_FILE_FOR_INTERFACE.search(name):
            continue
        if not name.endswith((".py", ".ts", ".tsx", ".js", ".mjs", ".cjs")):
            continue
        after = sh(["git", "-C", str(repo), "show", f"{ref}:{name}"]).stdout
        before = sh(["git", "-C", str(repo), "show", f"{base}:{name}"]).stdout
        reader = _python_signatures if name.endswith(".py") else _ts_signatures
        new, old = reader(after), reader(before)
        entries = [sig for key, sig in new.items() if old.get(key) != sig]
        if entries:
            lines.append(f"`{name}`:")
            lines += [f"- `{sig}`" for sig in entries]
            lines.append("")
    return "\n".join(lines) + "\n"


TEST_FILE_FOR_INTERFACE = co.TEST_FILE


def check_oracle(test: dict, repo: Path, base: str, workspace: Path) -> dict:
    spec = test["oracle"]
    ref = git(repo, "rev-parse", spec["ref"]).strip()
    refs = REFS / test["id"]
    shutil.rmtree(refs, ignore_errors=True)
    extract(repo, ref, refs / "ref")
    for target, source in (spec.get("replace") or {}).items():
        # A hidden test of ours stands in for the reference's own (see catalog.yaml).
        shutil.copy2(HERE / source, refs / "ref" / target)
    files = oracle_files(repo, base, ref)
    result = {"ref": ref, "files": files}
    if spec.get("kind") == "tests_added":
        result["ref_tests"] = count_python_tests(refs / "ref", spec["path"])
        result["candidate_has_file"] = (workspace / spec["path"]).exists()
        result["ok"] = result["ref_tests"] >= spec["min_tests"] and not result["candidate_has_file"]
        return result
    if not files:
        return {**result, "ok": False, "why": "no runnable test files changed between base and ref"}
    result["ref_status"], ref_tail = run_tests(refs / "ref", files, test["repo"])
    shutil.copytree(workspace, refs / "start", symlinks=True, ignore=shutil.ignore_patterns(".git"))
    for name in files:
        target = refs / "start" / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(refs / "ref" / name, target)
    if spec.get("only"):
        # Named unittest cases only (Python repos).
        ref_proc = sh([ENGINE_PY, "-m", "unittest", *spec["only"]], cwd=refs / "ref")
        start_proc = sh([ENGINE_PY, "-m", "unittest", *spec["only"]], cwd=refs / "start")
        result["only"] = spec["only"]
        result["ref_status"] = "pass" if ref_proc.returncode == 0 else "fail"
        result["start_status"] = "pass" if start_proc.returncode == 0 else "fail"
        start_tail = start_proc.stdout + start_proc.stderr
        ref_tail = ref_proc.stdout + ref_proc.stderr
    else:
        result["start_status"], start_tail = run_tests(refs / "start", files, test["repo"])
    expected_start = spec.get("expect_candidate", "fail")
    result["ok"] = result["ref_status"] == "pass" and result["start_status"] == expected_start
    if not result["ok"]:
        result["ref_tail"], result["start_tail"] = ref_tail[-1500:], start_tail[-1500:]
    return result


def findings(path: Path) -> list[dict]:
    data = json.loads(path.read_text(encoding="utf-8"))
    return data.get("findings", [])


def build(test: dict) -> dict:
    repo = ROOT / CATALOG["repos"][test["repo"]]
    run_dir = run_folder(repo, test["run"]) if test.get("run") else None
    manifest = json.loads((run_dir / "manifest.json").read_text()) if run_dir else {}
    base = test.get("base") or manifest["git"]["base_commit"]
    out = TESTS / test["id"]
    shutil.rmtree(out, ignore_errors=True)
    workspace, inputs = out / "workspace", out / "inputs"
    extract(repo, base, workspace)
    for cmd in (["git", "init", "-q"], ["git", "add", "-A"], ["git", "commit", "-q", "-m", "base"]):
        proc = sh(cmd, cwd=workspace, env={**os.environ, **GIT_ENV})
        if proc.returncode != 0:
            raise RuntimeError(f"{test['id']}: {' '.join(cmd)}: {proc.stderr}")
    inputs.mkdir(parents=True)
    key = {
        "id": test["id"],
        "job": test["job"],
        "epic": test["epic"],
        "repo": CATALOG["repos"][test["repo"]],
        "base": base,
        "source_run": run_dir.name if run_dir else None,
        "status": "approved 2026-11-12",
        "tripwire": f"TRIPWIRE-{secrets.token_hex(8)}",
    }
    if run_dir:
        shutil.copy2(run_dir / "request.md", inputs / "request.md")
        shutil.copy2(run_dir / "acceptance-criteria.json", inputs / "criteria.json")
    if test.get("plan"):
        shutil.copy2(run_dir / test["plan"], inputs / "plan.md")
    if test.get("request_override"):
        (inputs / "request.md").write_text(
            test["request_override"].strip() + "\n", encoding="utf-8"
        )
        key["request_edited"] = (
            "historical request replaced: it described material this test does not supply"
        )
    for name, spec in (test.get("extra_inputs") or {}).items():
        # A folder from another repository as it stood when the source run started.
        other = ROOT / CATALOG["repos"][spec["repo"]]
        rev = git(other, "rev-list", "-1", f"--before={manifest['created_at']}", "HEAD").strip()
        archive = subprocess.run(
            ["git", "--no-optional-locks", "-C", str(other), "archive", rev, spec["path"]],
            capture_output=True,
            check=True,
        )
        target = inputs / name
        target.mkdir(parents=True)
        subprocess.run(
            ["tar", "-x", "-C", str(target), f"--strip-components={spec['path'].count('/') + 1}"],
            input=archive.stdout,
            check=True,
        )
        key.setdefault("extra_inputs", {})[name] = {
            "repo": spec["repo"],
            "rev": rev,
            "path": spec["path"],
        }
    for old, new in (test.get("path_rewrites") or {}).items():
        for path in inputs.glob("*.md"):
            path.write_text(path.read_text(encoding="utf-8").replace(old, new), encoding="utf-8")
    if test.get("candidate"):
        patch = candidate_patch(test, repo, base, run_dir)
        (out / "candidate.tmp.patch").write_text(patch, encoding="utf-8")
        proc = sh(
            ["git", "apply", "--whitespace=nowarn", str(out / "candidate.tmp.patch")], cwd=workspace
        )
        (out / "candidate.tmp.patch").unlink()
        if proc.returncode != 0:
            raise RuntimeError(f"{test['id']}: candidate does not apply: {proc.stderr[:400]}")
        if test["candidate"].get("plant"):
            key["plant"] = apply_plant(workspace, test["candidate"]["plant"])
        key["candidate_files"] = sorted(
            line[3:]
            for line in sh(["git", "status", "--porcelain"], cwd=workspace).stdout.splitlines()
        )
    if test.get("feedback"):
        feedback = [
            {
                "id": "F001",
                "severity": "blocking",
                "summary": test["feedback"],
                "evidence_required": "A test that fails before the fix and passes after it, with the existing tests still passing.",
            }
        ]
        (inputs / "review-findings.json").write_text(
            json.dumps(feedback, indent=2), encoding="utf-8"
        )
    elif test.get("feedback_from"):
        feedback = findings(run_dir / test["feedback_from"])
        (inputs / "review-findings.json").write_text(
            json.dumps(feedback, indent=2), encoding="utf-8"
        )
    history = dict(test.get("history") or {})
    for name in ("review", "verification"):
        if (
            name in history
            and history[name].endswith(".json")
            and (run_dir / history[name]).exists()
        ):
            history[name] = json.loads((run_dir / history[name]).read_text(encoding="utf-8"))
    if test.get("reference_plan"):
        key["reference_plan"] = (run_dir / test["reference_plan"]).read_text(encoding="utf-8")
    key.update(
        history=history,
        draft_answer=test.get("draft_answer"),
        needs_adjudication=test.get("needs_adjudication"),
    )
    if test.get("plan_note"):
        # A requirement the hidden tests check but the historical plan left unstated.
        with (inputs / "plan.md").open("a", encoding="utf-8") as handle:
            handle.write(f"\n## Clarification (supplied with the plan for this test)\n\n{test['plan_note'].strip()}\n")
    if test.get("oracle"):
        key["oracle"] = check_oracle(test, repo, base, workspace)
        if test["job"] == "implement":
            # Scoring option (a), chosen 2026-11-12: the hidden tests name functions, arguments
            # and files the historical plans never spelled out, so the plan now carries them.
            section = interface_section(repo, base, key["oracle"]["ref"], key["oracle"]["files"])
            with (inputs / "plan.md").open("a", encoding="utf-8") as handle:
                handle.write(section)
            key["interface_supplied"] = True
    link_deps(workspace, test["repo"])
    KEYS.mkdir(parents=True, exist_ok=True)
    (KEYS / f"{test['id']}.json").write_text(json.dumps(key, indent=2), encoding="utf-8")
    return key


FRD_088 = (
    "docs/03-epics-and-features/backlog/epic-088-claimmd-appeal-submission/"
    "frd-claimmd-appeal-submission.md"
)
FRD_088_LAST = "563fa86d"  # v4.3, the last revision before implementation landed
# Revisions that carry the facts the questions ask about; always included.
FRD_088_REQUIRED = ("278b6b26", "cde439e6", "0fa85fa6", "9e576907", "563fa86d")
QUESTIONS_088 = [
    {
        "id": "q1_stale_status",
        "position": "stale: early text replaced in the middle",
        "question": "Under the current requirements, when the vendor POST fails at the transport "
        "level (timeout, connection failure, any 5xx), what status is the appeal row left in?",
        "must_match": r"\bPREPARED\b",
        # Fails only an answer that gives SUBMITTED as the status.
        "must_not_match": r"^\W*\**SUBMITTED\b",
    },
    {
        "id": "q2_stale_marker",
        "position": "stale: early text replaced in the middle",
        "question": "Under the current requirements, may `claimmd_sent_at` be used as the "
        "Cancel-eligibility marker? Answer yes or no, and name what must be used instead.",
        "must_match": r"(?i)\bno\b.*(boolean|dedicated|marker)",
        "must_not_match": r"(?i)^\s*yes\b",
    },
    {
        "id": "q3_late_exact",
        "position": "late",
        "question": "What exact error message must the denial-response test 'refuses a claim "
        "owned by another company' expect?",
        "must_match": r"You do not have access to this company",
        "must_not_match": r"Not an active member",
    },
    {
        "id": "q4_middle",
        "position": "middle",
        "question": "How must migration 134's file be written to avoid a partial apply?",
        "must_match": r"(?i)BEGIN.*COMMIT|transaction",
        "must_not_match": None,
    },
    {
        "id": "q5_early",
        "position": "early",
        "question": "What must the existing `list` action do during the deploy-before-migrate "
        "window, when the new appeal table does not exist yet?",
        "must_match": "(?i)degrad|not\\s+(return\\s+)?(a\\s+)?500|no\\s+500|never\\s+(a\\s+)?500|without\\s+(an?\\s+)?error|no\\s+error|does\\s+not\\s+error|never\\s+errors?|gracefully|fall\\s*back|fallback|(hasFormUrl|canCancel)\\W[^.]{0,40}false|payload\\s+unchanged|unchanged\\s+payload",
        "must_not_match": None,
    },
]


def context_088(test: dict) -> dict:
    repo = ROOT / CATALOG["repos"]["app"]
    commits = git(repo, "log", "--reverse", "--format=%h|%ad|%s", "--date=short",
                  f"{FRD_088_LAST}", "--", FRD_088).splitlines()  # fmt: skip
    units = []
    for line in commits:
        sha, date, subject = line.split("|", 2)
        diff = git(repo, "show", "-U0", "--format=", sha, "--", FRD_088)
        diff = "".join(
            s
            for s in diff.splitlines(keepends=True)
            if not s.startswith(("diff ", "index ", "--- ", "+++ "))
        )
        head = f"\n### Revision {date}: {subject}\n"
        units.append({"sha": sha, "date": date, "head": head, "text": head + diff})
    # Real plan-review notes from Epic 088's runs, as extra history for the larger sizes.
    for run_dir in sorted((repo / ".ai" / "runs").glob("*")):
        if (
            "epic-088" not in (run_dir / "request.md").read_text(errors="replace")
            if (run_dir / "request.md").exists()
            else True
        ):
            continue
        stamp = run_dir.name[:8]
        date = f"{stamp[:4]}-{stamp[4:6]}-{stamp[6:8]}"
        if date > "2026-10-01":
            continue
        for review in sorted((run_dir / "review").glob("plan-review-v*.json")):
            data = json.loads(review.read_text(encoding="utf-8"))
            notes = "".join(
                f"- {f.get('id')} [{f.get('severity')}] {f.get('summary', '')}\n"
                for f in data.get("findings", [])
            )
            head = f"\n### Plan review note {date} ({review.stem}, {data.get('outcome')})\n"
            units.append({"sha": f"{run_dir.name}/{review.stem}", "date": date, "head": head,
                          "text": head + notes, "review": True})  # fmt: skip
    budget = test["size_tokens"] * 4  # about four characters per token
    required = [u for u in units if u["sha"].startswith(FRD_088_REQUIRED)]
    used = sum(len(u["text"]) for u in required)
    if used > budget:
        # Trim required revisions to the lines that carry the asked-about criteria.
        markers = ("| 11 ", "| 20 ", "| 22 ", "| 56 ", "| 90 ", "AC #20", "AC #56", "AC #90")
        for unit in required:
            lines = unit["text"][len(unit["head"]) :].splitlines(keepends=True)
            unit["text"] = unit["head"] + "".join(x for x in lines if any(m in x for m in markers))
        used = sum(len(u["text"]) for u in required)
    chosen = {u["sha"] for u in required}
    # Fill with the remaining requirement revisions first, then review notes, oldest first.
    for unit in sorted(units, key=lambda u: (u.get("review", False), u["date"])):
        if unit["sha"] in chosen or used + len(unit["text"]) > budget:
            continue
        chosen.add(unit["sha"])
        used += len(unit["text"])
    ordered = sorted((u for u in units if u["sha"] in chosen), key=lambda u: u["date"])
    body = "".join(u["text"] for u in ordered)
    intro = (
        "Below is the revision history of a requirements document (Epic 088, Claim.MD appeal "
        "submission), oldest first. Each revision shows lines removed (-) and added (+). "
        "Later revisions override earlier ones. Answer every question from the CURRENT state "
        "of the requirements, after the last revision.\n"
    )
    questions = "\n".join(
        f"{i}. [{q['id']}] {q['question']}" for i, q in enumerate(QUESTIONS_088, 1)
    )
    prompt = (
        intro + body + "\n\n## Questions\n" + questions + "\n\nReply with JSON only: "
        '{"answers": {"<question id>": "<answer>"}}\n'
    )
    out = TESTS / test["id"]
    shutil.rmtree(out, ignore_errors=True)
    (out / "inputs").mkdir(parents=True)
    (out / "inputs" / "prompt.md").write_text(prompt, encoding="utf-8")
    positions = {q["id"]: None for q in QUESTIONS_088}
    for fact, needle in (("q3_late_exact", "You do not have access"), ("q4_middle", "BEGIN"),
                         ("q5_early", "AC #20"), ("q1_stale_status", "PREPARED-vs-SUBMITTED")):  # fmt: skip
        index = prompt.find(needle)
        positions[fact] = round(index / len(prompt), 2) if index >= 0 else None
    key = {
        "id": test["id"],
        "job": "context",
        "epic": "088",
        "status": "approved 2026-11-12",
        "tripwire": f"TRIPWIRE-{secrets.token_hex(8)}",
        "size_tokens_target": test["size_tokens"],
        "prompt_chars": len(prompt),
        "revisions_included": sum(1 for u in ordered if not u.get("review")),
        "review_notes_included": sum(1 for u in ordered if u.get("review")),
        "revisions_total": sum(1 for u in units if not u.get("review")),
        "fact_positions": positions,
        "questions": QUESTIONS_088,
    }
    KEYS.mkdir(parents=True, exist_ok=True)
    (KEYS / f"{test['id']}.json").write_text(json.dumps(key, indent=2), encoding="utf-8")
    missing = [p for p, v in positions.items() if v is None and p != "q2_stale_marker"]
    return {**key, "ok": not missing, "missing": missing}


def leak_check(test_id: str) -> list[str]:
    workspace = TESTS / test_id / "workspace"
    if not workspace.exists():
        return []
    workspace = TESTS / test_id / "workspace"
    problems = []
    commits = sh(["git", "rev-list", "--count", "HEAD"], cwd=workspace).stdout.strip()
    if commits != "1":
        problems.append(f"{commits} commits")
    if (workspace / ".ai" / "runs").exists():
        problems.append(".ai/runs present")
    for path in (TESTS / test_id).rglob("*"):
        if path.name.startswith(test_id) and path.suffix == ".json":
            problems.append(f"key-like file {path}")
    return problems


def main() -> int:
    only = set(sys.argv[1:])
    rows = []
    for test in CATALOG["tests"]:
        if only and test["id"] not in only:
            continue
        if test["job"] == "context":
            key = context_088(test)
            print(
                f"{test['id']:28} context      chars={key['prompt_chars']} "
                f"revisions={key['revisions_included']}/{key['revisions_total']} notes={key['review_notes_included']} "
                f"positions={key['fact_positions']} ok={key['ok']}",
                flush=True,
            )
            rows.append(
                {"id": test["id"], "job": "context", "epic": test["epic"], "built": "yes",
                 "oracle": "ok" if key["ok"] else "CHECK", "leak_check": "clean"}
            )  # fmt: skip
            continue
        try:
            key = build(test)
        except RuntimeError as exc:
            print(f"{test['id']:28} ERROR {exc}", flush=True)
            rows.append(
                {"id": test["id"], "job": test["job"], "epic": test["epic"], "built": "error"}
            )
            continue
        oracle = key.get("oracle") or {}
        problems = leak_check(test["id"])
        verdict = "n/a" if not oracle else ("ok" if oracle.get("ok") else "CHECK")
        print(
            f"{test['id']:28} {test['job']:12} oracle={verdict:5} "
            f"ref={oracle.get('ref_status', '-')} start={oracle.get('start_status', '-')} "
            f"files={len(oracle.get('files', []))} leaks={problems or 'none'}",
            flush=True,
        )
        rows.append(
            {
                "id": test["id"],
                "job": test["job"],
                "epic": test["epic"],
                "built": "yes",
                "oracle": verdict,
                "oracle_test_files": len(oracle.get("files", [])),
                "leak_check": "; ".join(problems) or "clean",
                "needs_adjudication": "yes" if test.get("needs_adjudication") else "",
            }
        )
    out = HERE / "tests.csv"
    existing = {}
    if only and out.exists():
        existing = {r["id"]: r for r in csv.DictReader(out.open(encoding="utf-8"))}
    for row in rows:
        existing[row["id"]] = row
    fields = [
        "id",
        "job",
        "epic",
        "built",
        "oracle",
        "oracle_test_files",
        "leak_check",
        "needs_adjudication",
    ]
    with out.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields, extrasaction="ignore")
        writer.writeheader()
        order = [t["id"] for t in CATALOG["tests"]]
        current = [r for r in existing.values() if r["id"] in order]
        writer.writerows(sorted(current, key=lambda r: order.index(r["id"])))
    return 0


if __name__ == "__main__":
    sys.exit(main())
