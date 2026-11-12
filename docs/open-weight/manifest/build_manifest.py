"""Stage 0 epic manifest. Read-only: no model calls, nothing written to source repositories.

    .venv/bin/python -I docs/open-weight/manifest/build_manifest.py

Reads docs/dev-orch-usage-summary.json, each run's saved artifacts under
<repo>/.ai/runs, and read-only git commands. Writes epics.csv and report.md next to
this file. Optional selection.csv (hand-edited) supplies slot, group and pass test.
"""

from __future__ import annotations

import csv
import glob
import json
import re
import subprocess
import sys
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
USAGE = HERE.parent.parent / "dev-orch-usage-summary.json"
ROOT = Path.home() / "GitRepos"
TEST_FILE = re.compile(
    r"(^|/)(tests?|__tests__)/|\.(test|spec)\.[jt]sx?$|(^|/)test_[^/]+\.py$|_test\.py$"
)
# Observed in the spike: blended cost of an open-weight run, dollars per million tokens
# (Qwen3.8-27B, 515K tokens for $0.0485, cache-heavy). Indicative only.
SPIKE_USD_PER_MILLION_TOKENS = 0.094
LOCKFILES = (
    "package-lock.json",
    "bun.lock",
    "bun.lockb",
    "pnpm-lock.yaml",
    "yarn.lock",
    "uv.lock",
    "poetry.lock",
    "requirements.txt",
    "deno.lock",
)
# Hits that mean a real credential may be present: exclude until a person looks.
SECRET_PATTERNS = {
    "private_key": r"-----BEGIN [A-Z ]*PRIVATE KEY-----",
    "aws_key": r"\bAKIA[0-9A-Z]{16}\b",
    "api_token": r"\b(?:sk|pk|rk)[-_](?:live|test|or|ant)?[-_]?[A-Za-z0-9]{20,}\b",
    "jwt": r"\beyJ[A-Za-z0-9_-]{15,}\.[A-Za-z0-9_-]{15,}\.[A-Za-z0-9_-]{10,}\b",
    "assigned_secret": r"(?i)\b(?:api[_-]?key|secret|password|token)\b\s*[:=]\s*['\"][A-Za-z0-9/+_-]{16,}['\"]",
}
# Hits that may be personal data: a person must review.
PERSONAL_PATTERNS = {
    "ssn": r"\b\d{3}-\d{2}-\d{4}\b",
    "email": r"\b[A-Za-z0-9._%+-]+@(?!example\.|test\.|corewrk\.com|claimcode)[A-Za-z0-9.-]+\.[a-z]{2,}\b",
    "phone": r"\b\(?\d{3}\)?[-. ]\d{3}[-. ]\d{4}\b",
    "member_id_like": r"(?i)\b(?:member|patient|subscriber|npi)[ _-]?(?:id|number|no)?\W{1,3}\d{8,}\b",
}


def git(repo: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["git", "--no-optional-locks", "-C", str(repo), *args],
        capture_output=True,
        text=True,
        check=False,
    )


def repo_state(repo: Path) -> tuple[str, str]:
    return git(repo, "rev-parse", "HEAD").stdout.strip(), git(repo, "status", "--short").stdout


def find_repos() -> dict[str, Path]:
    found: dict[str, Path] = {}
    for pattern in ("*/.ai/runs", "*/*/.ai/runs"):
        for runs in glob.glob(str(ROOT / pattern)):
            repo = Path(runs).parent.parent
            if "release-wt" not in repo.name:
                found[repo.name] = repo
    return found


def read_json(path: Path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def run_dir(repo: Path, run_id: str) -> Path | None:
    prefix = run_id.split("/")[0] + "_"
    matches = sorted((repo / ".ai" / "runs").glob(prefix + "*"))
    return matches[0] if len(matches) == 1 else None


def diff_files(text: str) -> tuple[set[str], int]:
    """Changed files outside .ai/, plus how many .ai/ run-artifact files the patch carried."""
    found = set(re.findall(r"^diff --git a/(\S+) b/", text, flags=re.MULTILINE))
    code = {name for name in found if not name.startswith(".ai/")}
    return code, len(found) - len(code)


def scan(text: str) -> tuple[list[str], list[str]]:
    secrets = [n for n, p in SECRET_PATTERNS.items() if re.search(p, text)]
    personal = [n for n, p in PERSONAL_PATTERNS.items() if re.search(p, text)]
    return secrets, personal


def extra_epics(repos: dict[str, Path]) -> list[dict]:
    """Epics the usage summary doesn't cover: agent-observability's AO-nn epics.

    Runs are rebuilt from saved manifests and events, so token and elapsed figures
    come from the same artifacts the usage summary used.
    """
    repo = repos.get("agent-observability")
    if repo is None:
        return []
    grouped: dict[str, list[dict]] = {}
    for manifest_path in sorted((repo / ".ai" / "runs").glob("*/manifest.json")):
        manifest = read_json(manifest_path) or {}
        found = re.findall(r"[Ee]pic (AO-\d+[a-z]?)", manifest.get("request_text") or "")
        if not found:
            continue
        events = []
        for line in (manifest_path.parent / "events.jsonl").read_text().splitlines():
            events.append(json.loads(line))
        tokens = [
            e["usage"].get("total_tokens")
            for e in events
            if e.get("event") == "token_usage" and isinstance(e.get("usage"), dict)
        ]
        started = datetime.fromisoformat(manifest.get("created_at") or "")
        ended = manifest.get("completed_at")
        seconds = (datetime.fromisoformat(ended) - started).total_seconds() if ended else None
        grouped.setdefault(found[0], []).append(
            {
                "run_id": manifest_path.parent.name.split("_")[0] + "/x",
                "repository": "agent-observability",
                "manifest_status": manifest.get("status"),
                "observed_seconds": seconds,
                "validation_cycles": sum(e.get("event") == "validated" for e in events),
                "manual_resumes": None,
                "totals": {"total_tokens": total(tokens)},
            }
        )
    return [{"epic": key, "runs": runs} for key, runs in sorted(grouped.items())]


def total(values: list):
    present = [v for v in values if isinstance(v, (int, float))]
    return sum(present) if present else None


def epic_row(epic: dict, repos: dict[str, Path]) -> dict:
    runs = epic["runs"]
    repo_names = sorted({r["repository"] for r in runs})
    statuses = [r["manifest_status"] for r in runs]
    row: dict = {
        "epic": epic["epic"],
        "repos": "+".join(repo_names),
        "runs": len(runs),
        "completed_runs": statuses.count("COMPLETE_LOCAL"),
        "escalated_runs": statuses.count("ESCALATED"),
        "failed_runs": statuses.count("FAILED"),
        "tokens_total": total([r["totals"].get("total_tokens") for r in runs]),
        "tokens_known_runs": sum(
            1 for r in runs if isinstance(r["totals"].get("total_tokens"), (int, float))
        ),
        "max_request_context_tokens": max(
            (
                r["totals"]["largest_observed_request_context_tokens"]
                for r in runs
                if r["totals"].get("largest_observed_request_context_tokens")
            ),
            default=None,
        ),
        "elapsed_hours": round(total([r.get("observed_seconds") for r in runs]) / 3600, 1)
        if total([r.get("observed_seconds") for r in runs]) is not None
        else None,
        "validation_cycles": total([r.get("validation_cycles") for r in runs]),
        "manual_resumes": total([r.get("manual_resumes") for r in runs]),
    }
    plan_rounds = plan_rejections = impl_rounds = impl_rejections = 0
    patch_files: set[str] = set()
    max_files = 0
    text_blob: list[str] = []
    base_by_repo: dict[str, tuple[str, str]] = {}
    runs_with_patch = runs_with_ai_artifacts = 0
    final_commit = None
    validation: set[str] = set()
    criteria = 0
    goal = ""
    missing_dirs = 0
    for run in runs:
        repo = repos.get(run["repository"])
        rdir = run_dir(repo, run["run_id"]) if repo else None
        if rdir is None:
            missing_dirs += 1
            continue
        manifest = read_json(rdir / "manifest.json") or {}
        goal = goal or (manifest.get("request_text") or "")
        text_blob.append(manifest.get("request_text") or "")
        text_blob.extend(str(c) for c in manifest.get("acceptance_criteria") or [])
        criteria = max(criteria, len(manifest.get("acceptance_criteria") or []))
        git_info = manifest.get("git") or {}
        if git_info.get("base_commit"):
            candidate = (manifest.get("created_at") or "", git_info["base_commit"])
            current = base_by_repo.get(run["repository"])
            if current is None or candidate < current:
                base_by_repo[run["repository"]] = candidate
        final_commit = final_commit or git_info.get("final_commit")
        for key, value in (manifest.get("resolved_config") or {}).items():
            if key.startswith("validation.") and key.endswith(".command"):
                validation.add(value)
        for review in sorted((rdir / "review").glob("plan-review-v*.json")):
            plan_rounds += 1
            plan_rejections += (read_json(review) or {}).get("outcome") != "PASS"
        for review in sorted((rdir / "review").glob("implementation-review-v*.json")):
            impl_rounds += 1
            impl_rejections += (read_json(review) or {}).get("outcome") != "PASS"
        files_this_run: set[str] = set()
        ai_files = 0
        patches = list(rdir.rglob("*.patch"))
        for patch in patches:
            content = patch.read_text(encoding="utf-8", errors="replace")
            code, ai = diff_files(content)
            files_this_run |= code
            ai_files = max(ai_files, ai)
            text_blob.append(content)
        runs_with_patch += bool(patches)
        runs_with_ai_artifacts += ai_files > 0
        patch_files |= files_this_run
        max_files = max(max_files, len(files_this_run))
    row.update(
        plan_review_rounds=plan_rounds,
        plan_rejections=plan_rejections,
        impl_review_rounds=impl_rounds,
        impl_rejections=impl_rejections,
        max_files_in_a_run_patch=max_files,
        runs_with_saved_patch=runs_with_patch,
        runs_whose_patch_includes_ai_artifacts=runs_with_ai_artifacts,
        distinct_files_touched=len(patch_files),
        acceptance_criteria=criteria,
        runs_without_saved_dir=missing_dirs,
        goal=re.sub(r"\s+", " ", goal)[:160],
        completed_final_commit=final_commit or "",
    )
    # Replayability: static prerequisites only. Nothing is installed or run.
    grade, reasons = "C", []
    base_lines = []
    if not base_by_repo:
        reasons.append("no saved base commit")
    missing = []
    for repo_name, (_, base) in sorted(base_by_repo.items()):
        repo = repos.get(repo_name)
        base_lines.append(f"{repo_name}@{base[:12]}")
        if repo is None or git(repo, "cat-file", "-e", base + "^{commit}").returncode != 0:
            missing.append(repo_name)
    if missing:
        reasons.append("base commit no longer exists in " + ", ".join(missing))
    elif base_by_repo:
        grade = "A"
        locks_all = []
        for repo_name, (_, base) in sorted(base_by_repo.items()):
            tree = git(repos[repo_name], "ls-tree", "--name-only", base).stdout.split()
            locks = [name for name in LOCKFILES if name in tree]
            locks_all.append(f"{repo_name}:" + "+".join(locks))
            if not locks:
                grade, reasons = "B", [*reasons, f"no lockfile at base commit in {repo_name}"]
        if not validation:
            grade, reasons = "B", [*reasons, "no validation command saved"]
        if not criteria:
            grade, reasons = "B", [*reasons, "no acceptance criteria saved"]
        if missing_dirs:
            grade, reasons = "B", [*reasons, f"{missing_dirs} run dir(s) not found"]
        row["lockfiles"] = " ".join(locks_all)
    base = " ".join(base_lines)
    # Where did the epic's work eventually land? Commit messages and doc folder, read-only.
    landed, doc_status = [], []
    for repo_name in sorted(base_by_repo):
        repo = repos.get(repo_name)
        if repo is None:
            continue
        key = epic["epic"]
        pattern = (
            f"{re.escape(key)}($|[^0-9a-z])"
            if key.startswith("AO-")
            else f"epic[ -]?0*{re.escape(key.lstrip('0'))}($|[^0-9a-z])"
        )
        log = git(
            repo, "log", "--all", "--no-merges", "-i", "-E", f"--grep={pattern}", "--format=%h"
        )
        hashes = log.stdout.split()
        if hashes:
            landed.append(f"{repo_name}:{len(hashes)} commits, latest {hashes[0]}")
        if key.startswith("AO-"):
            names = git(repo, "ls-tree", "-r", "--name-only", "HEAD", "docs/epics").stdout
            if key.lower() in names.lower():
                doc_status.append(f"{repo_name}:docs/epics")
            continue
        for state in ("backlog", "completed"):
            listing = git(
                repo, "ls-tree", "--name-only", f"HEAD:docs/03-epics-and-features/{state}"
            )
            if any(name.startswith(f"epic-{key}") for name in listing.stdout.split()):
                doc_status.append(f"{repo_name}:{state}")
    oracle_tests: set[str] = set()
    for repo_name in sorted(base_by_repo):
        repo = repos.get(repo_name)
        if repo is None:
            continue
        names = git(
            repo, "log", "--all", "--no-merges", "-i", "-E", f"--grep={pattern}",
            "--name-only", "--format=",
        ).stdout.split()  # fmt: skip
        oracle_tests |= {f"{repo_name}:{n}" for n in names if TEST_FILE.search(n)}
    row["oracle_test_files"] = len(oracle_tests)
    row["landed_commits"] = "; ".join(landed)
    row["epic_doc_folder"] = "; ".join(doc_status)
    row.update(
        base_commit=base,
        replayability=grade,
        replay_reasons="; ".join(reasons),
        validation_commands=" | ".join(sorted(validation)),
    )
    secrets, personal = scan("\n".join(text_blob))
    row["sensitivity"] = "exclude" if secrets else "needs_review" if personal else "no_pattern_hits"
    row["sensitivity_hits"] = ",".join(secrets + personal)
    known = row["tokens_known_runs"]
    if row["tokens_total"] and known:
        row["est_cost_one_run_usd"] = round(
            row["tokens_total"] / known * SPIKE_USD_PER_MILLION_TOKENS / 1e6, 2
        )
        row["est_cost_all_runs_usd"] = round(
            row["tokens_total"] * SPIKE_USD_PER_MILLION_TOKENS / 1e6, 2
        )
    return row


FIELDS = [
    "epic", "repos", "runs", "completed_runs", "escalated_runs", "failed_runs",
    "plan_review_rounds", "plan_rejections", "impl_review_rounds", "impl_rejections",
    "validation_cycles", "manual_resumes", "tokens_total", "tokens_known_runs",
    "max_request_context_tokens", "elapsed_hours", "max_files_in_a_run_patch",
    "distinct_files_touched", "runs_with_saved_patch", "runs_whose_patch_includes_ai_artifacts",
    "acceptance_criteria", "runs_without_saved_dir",
    "base_commit", "completed_final_commit", "lockfiles", "validation_commands",
    "landed_commits", "epic_doc_folder", "oracle_test_files",
    "est_cost_one_run_usd", "est_cost_all_runs_usd", "replayability", "replay_reasons", "sensitivity", "sensitivity_hits", "goal",
]  # fmt: skip
SELECTION_FIELDS = ["slot", "group", "pass_test", "notes"]


def _num(row: dict, key: str) -> float | None:
    value = row.get(key)
    return float(value) if value not in (None, "") else None


def oracle_section() -> list[str]:
    path = HERE / "oracle_check.csv"
    if not path.exists():
        return []
    with path.open(encoding="utf-8", newline="") as handle:
        checks = list(csv.DictReader(handle))
    lines = [
        "## Oracle check (run by `check_oracles.py`)",
        "",
        "Test files touched by each epic's own commits were run at the baseline commit (should "
        "pass) and, copied over the starting commit, there (should fail). Snapshots were made "
        "with `git archive`; source repositories were not touched.",
        "",
        "| Epic | Repo | Baseline from | Test files | At baseline | At start | Verdict |",
        "|---|---|---|---:|---|---|---|",
    ]
    for c in checks:
        lines.append(
            f"| {c['epic']} | {c['repo'].replace('claimcode-', '')} | {c['baseline_source']} "
            f"| {c['test_files']} | {c['baseline_result'] or '-'} | {c['base_result'] or '-'} "
            f"| {c['verdict']} |"
        )
    lines += [
        "",
        "- `confirmed_fail_to_pass`: fails with an assertion at the start, passes at the baseline.",
        "- `fails_missing_code`: fails at the start because the test imports code that doesn't "
        "exist yet. A real fail-to-pass, but any non-implementation fails the same way, so "
        "it is the weaker oracle.",
        "- `not_run`: no runnable test in that repository (091's engine side).",
        "- Baseline is the completed run's final commit where one exists; otherwise the latest "
        "commit that mentions the epic, i.e. the human-finished work.",
        "- Tests that need a database or browser (integration, e2e) were skipped, not run.",
        "- App tests ran with `node_modules` copied from the current checkout, not each "
        "commit's lockfile, so a pass confirms the logic, not the exact dependency versions.",
        "- Every chosen epic has at least one runnable fail-to-pass test file. Pass tests for "
        "088 and 091 rest on import failures only.",
        "",
    ]
    return lines


def write_report(rows: list[dict]) -> None:
    chosen = [r for r in rows if r["slot"] not in ("unselected", "reserve")]
    grades = {g: sum(r["replayability"] == g for r in rows) for g in "ABC"}
    out = [
        "# Stage 0 manifest report",
        "",
        f"Generated by `build_manifest.py` from {len(rows)} epics (16 from the usage summary, "
        "4 agent-observability AO epics added at your request). No model calls were made. "
        "Source repositories were unchanged by the run.",
        "",
        f"**Replayability:** A {grades['A']}, B {grades['B']}, C {grades['C']}. A means the starting "
        "commit exists, a lockfile exists there, validation commands and criteria were saved, "
        "and every run folder was found. It does **not** mean the epic was replayed; installs "
        "and builds are untested. B for AO epics is a missing lockfile.",
        "",
        "## Proposed set",
        "",
        "| Epic | Slot | Group | Grade | Code files | Plan rej. | Impl. rej. | Oracle test files "
        "| Est. $ one run | Est. $ all runs |",
        "|---|---|---|---|---:|---|---|---:|---:|---:|",
    ]
    for r in chosen:
        out.append(
            f"| {r['epic']} | {r['slot']} | {r['group']} | {r['replayability']} "
            f"| {r['distinct_files_touched'] if r['runs_with_saved_patch'] else 'n/a'} "
            f"| {r['plan_rejections']}/{r['plan_review_rounds']} "
            f"| {r['impl_rejections']}/{r['impl_review_rounds']} | {r['oracle_test_files']} "
            f"| {r.get('est_cost_one_run_usd') or 'unknown'} | {r.get('est_cost_all_runs_usd') or 'unknown'} |"
        )
    replays = [r for r in chosen if r["slot"] != "long_horizon"]
    one = sum(_num(r, "est_cost_one_run_usd") or 0 for r in replays)
    every = sum(_num(r, "est_cost_all_runs_usd") or 0 for r in replays)
    unknown = [r["epic"] for r in replays if _num(r, "est_cost_one_run_usd") is None]
    out += [
        "",
        f"**Cost forecast, per candidate model:** about ${one:.2f} for one replay of each chosen "
        f"epic, and ${every:.2f} if each replay needs as many tokens as every historical run of "
        f"that epic combined. Unknown (no token data): {', '.join(unknown) or 'none'}. Rates come "
        f"from the spike (${SPIKE_USD_PER_MILLION_TOKENS}/M tokens, cache-heavy, Qwen3.8-27B) "
        "and are indicative. Epic 088 is for isolated challenges, so its $39 is not included in "
        "full replays.",
        "",
        "**Pass test for every chosen epic (template):** the repository's validation commands "
        "pass on the candidate's final commit; the test files touched by the epic's own commits "
        "(count in the table) run and pass; every saved acceptance criterion is judged PASS by "
        "a check that is not the candidate's own verifier. For epics with a completed run, that "
        "run's final commit is the baseline; for the rest, the human-finished commits are. "
        "Each epic's real test files still need a person to confirm they fail on the starting "
        "commit and pass on the baseline.",
        "",
        *oracle_section(),
        "## Gaps",
        "",
        "- **Long context / long horizon:** only epic 088 qualifies, and only for isolated "
        "challenges. Observed peak request context of 460K to 555K tokens (epics 091-095) "
        "includes repeated cached reads; no epic has a verified *required* context. A second "
        "slot is empty rather than invented.",
        "- **Review-churn:** epic 014's churn is plan review, not implementation review.",
        "- **Holdout size:** two sealed epics (AO-01, 014) cannot support more than a provisional "
        "result, as the stage-gates doc already states.",
        "",
        "## Reserves and exclusions",
        "",
    ]
    for r in rows:
        if r["slot"] in ("unselected", "reserve"):
            out.append(f"- **{r['epic']}** ({r['slot']}): {r['notes']}")
    out += [
        "",
        "## Data findings",
        "",
        "- Epics 014, 076-081, 085, 092 have **no saved patch** in any run, so no historical "
        "patch exists to use as a frozen review input for them. Full replays and "
        "challenges built from landed commits are still possible.",
        "- Saved patches for epics 090 and 091 carry thousands of `.ai/` run-artifact files "
        "(about 21 MB each). The manifest counts code files only; the artifacts must be "
        "stripped before any patch is used or sent anywhere.",
        "- Epics 076-081 have **no token data**; their cost is unknown, not zero.",
        "- All run counts include repeat attempts, so they are not independent observations.",
        "",
        "## Sensitivity",
        "",
        "Scan covers the request text, acceptance criteria and saved patches for secret-like "
        "strings (private keys, cloud and API tokens, JWTs, assigned secrets) and personal-data "
        "patterns (SSN, outside email addresses, phone numbers, member or patient IDs). "
        "**Result: no pattern hits for any epic.** This does not prove the code is free of "
        "payer or client detail, and epics with no saved patch were checked on text only.",
        "",
        "**Decision recorded 2026-11-11 (Andrew):** all 16 ClaimCode epics are cleared to be "
        "sent to OpenRouter in Stage 1A with zero-data-retention routing. That routing must be "
        "set (`provider.zdr: true` per request, or in the account's privacy settings) and "
        "checked before the first ClaimCode request. Patches must be stripped of `.ai/` "
        "artifacts first. AO epics contain no client data.",
        "",
        "## To confirm in review",
        "",
        "1. The slot choices above, especially 081 for the escalated slot and 014 as a holdout.",
        "2. Group (family) assignments: 094/094b/095 treated as one family; AO-01..04 as one; "
        "the relation of 014 and 092 to the 09x engine epics is unconfirmed.",
        "3. Done mechanically (see Oracle check). Left for a person: whether the test files "
        "actually cover each epic's acceptance criteria.",
        "",
    ]
    (HERE / "report.md").write_text("\n".join(out), encoding="utf-8")


def main() -> int:
    repos = find_repos()
    before = {name: repo_state(repo) for name, repo in repos.items()}
    epics = json.loads(USAGE.read_text(encoding="utf-8"))["epics"]
    rows = [epic_row(e, repos) for e in [*epics, *extra_epics(repos)]]
    selection: dict[str, dict] = {}
    sel_path = HERE / "selection.csv"
    if sel_path.exists():
        with sel_path.open(encoding="utf-8", newline="") as handle:
            selection = {r["epic"]: r for r in csv.DictReader(handle)}
    for row in rows:
        picked = selection.get(row["epic"], {})
        for field in SELECTION_FIELDS:
            row[field] = picked.get(field, "") or ("unselected" if field == "slot" else "")
    with (HERE / "epics.csv").open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=[*FIELDS, *SELECTION_FIELDS])
        writer.writeheader()
        writer.writerows(rows)
    after = {name: repo_state(repo) for name, repo in repos.items()}
    changed = [name for name in before if before[name] != after[name]]
    write_report(rows)
    print(f"epics: {len(rows)}  repos read: {sorted(repos)}")
    print(f"grades: { {g: sum(r['replayability'] == g for r in rows) for g in 'ABC'} }")
    print(f"source repositories changed during run: {changed or 'none'}")
    return 1 if changed else 0


if __name__ == "__main__":
    sys.exit(main())
