"""`dev-orch review-branch` against throwaway git repositories.

Every repository is built from scratch in ``tmp_path``; nothing here calls a
model or touches a real checkout.
"""

import subprocess

from typer.testing import CliRunner

from dev_orchestration.artifacts.store import RunStore
from dev_orchestration.cli import app
from dev_orchestration.config.models import Scope
from dev_orchestration.domain.enums import ProjectClass, Tier
from dev_orchestration.domain.run import GitBlock, RunManifest
from dev_orchestration.git.repo import GitCommandError, GitRepo
from dev_orchestration.review_branch import render, review_run
from dev_orchestration.scope import ScopeFence

RUN_ID = "20260101-000000_standard_review"

PROJECT_YAML = """\
schema_version: "1.0"
project:
  name: demo
  class: internal_utility
scope:
  include:
    - "src/**"
    - "tests/**"
    - "docs/**"
    - "README.md"
  exclude:
    - ".ai/**"
"""


def _git(root, *args):
    done = subprocess.run(
        ["git", "-C", str(root), *args], check=True, capture_output=True, text=True
    )
    return done.stdout.strip()


def _write(root, relative, text):
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def _commit(root, message):
    _git(root, "add", "-A")
    _git(root, "commit", "-q", "-m", message)
    return _git(root, "rev-parse", "HEAD")


# The starting README has to be long enough that two edits far apart in it
# merge cleanly. A three-line file cannot show that: git treats edits on
# adjacent lines as a conflict, which is the case the conflict test uses.
README_LINES = [f"line {number}" for number in range(1, 11)]


def _readme(changes=None):
    """The starting README, with the given 1-based line numbers replaced."""
    lines = dict(enumerate(README_LINES, start=1))
    lines.update(changes or {})
    return "".join(f"{lines[number]}\n" for number in sorted(lines))


def _base_repo(tmp_path):
    """A repository on `main` with the contract committed. Returns its commit."""
    subprocess.run(["git", "init", "-q", "-b", "main", str(tmp_path)], check=True)
    _git(tmp_path, "config", "user.email", "t@t.t")
    _git(tmp_path, "config", "user.name", "T")
    _write(tmp_path, ".ai/project.yaml", PROJECT_YAML)
    _write(tmp_path, "README.md", _readme())
    _write(tmp_path, "src/app.py", "print('a')\n")
    return _commit(tmp_path, "contract")


def _run_branch(tmp_path, branch, files):
    """Commit `files` on a new run branch, then return the checkout to `main`."""
    _git(tmp_path, "checkout", "-q", "-b", branch)
    for relative, text in files.items():
        _write(tmp_path, relative, text)
    _commit(tmp_path, "run change")
    _git(tmp_path, "checkout", "-q", "main")


def _record_run(tmp_path, base, branch, config_layers=None, final_commit=None):
    RunStore(tmp_path, RUN_ID).initialize(
        RunManifest(
            run_id=RUN_ID,
            repository="demo",
            workflow="standard",
            tier=Tier.STANDARD,
            project_class=ProjectClass.INTERNAL_UTILITY,
            git=GitBlock(base_commit=base, branch=branch, final_commit=final_commit),
            config_layers=config_layers or [],
        )
    )


def test_a_clean_run_reports_only_the_runs_files(tmp_path, monkeypatch):
    # No config layer is recorded, so the fence falls back to the committed
    # project file.
    base = _base_repo(tmp_path)
    branch = f"ai/{RUN_ID}"
    _run_branch(
        tmp_path,
        branch,
        {"src/app.py": "print('b')\n", "tests/test_app.py": "def test_app():\n    pass\n"},
    )
    _record_run(tmp_path, base, branch)
    monkeypatch.chdir(tmp_path)

    result = CliRunner().invoke(app, ["review-branch", RUN_ID])

    assert result.exit_code == 0, result.output
    assert "Changed by the run (2):" in result.stdout
    assert "  src/app.py" in result.stdout
    assert "  tests/test_app.py" in result.stdout
    assert "Outside the scope fence: none" in result.stdout
    assert "main has not moved since the starting commit" in result.stdout
    assert "Merge with main: clean" in result.stdout


def test_main_moving_on_is_reported_as_drift_not_as_a_run_change(tmp_path, monkeypatch):
    base = _base_repo(tmp_path)
    branch = f"ai/{RUN_ID}"
    _run_branch(tmp_path, branch, {"src/app.py": "print('b')\n"})
    _write(tmp_path, "note.py", "drift\n")
    _commit(tmp_path, "main work")
    _record_run(tmp_path, base, branch)
    monkeypatch.chdir(tmp_path)

    result = CliRunner().invoke(app, ["review-branch", RUN_ID])

    assert result.exit_code == 0, result.output
    assert "Changed by the run (1):" in result.stdout
    assert "main is 1 commit ahead of the starting commit" in result.stdout
    assert "note.py" not in result.stdout


def test_a_file_changed_on_both_sides_is_named(tmp_path, monkeypatch):
    base = _base_repo(tmp_path)
    branch = f"ai/{RUN_ID}"
    # The two edits are far apart, so the merge is clean: this test is about
    # naming the shared file, not about the merge verdict.
    _run_branch(tmp_path, branch, {"README.md": _readme({2: "RUN"})})
    _write(tmp_path, "README.md", _readme({9: "MAIN"}))
    _commit(tmp_path, "main work")
    _record_run(tmp_path, base, branch)
    monkeypatch.chdir(tmp_path)

    result = CliRunner().invoke(app, ["review-branch", RUN_ID])

    assert result.exit_code == 0, result.output
    assert "Changed on both sides (1):" in result.stdout
    assert "  README.md" in result.stdout
    assert "Merge with main: clean" in result.stdout


def test_a_merge_conflict_is_named_and_exits_one(tmp_path, monkeypatch):
    base = _base_repo(tmp_path)
    branch = f"ai/{RUN_ID}"
    # Both sides change the same line, to different text.
    _run_branch(tmp_path, branch, {"README.md": _readme({5: "RUN"})})
    _write(tmp_path, "README.md", _readme({5: "MAIN"}))
    _commit(tmp_path, "main work")
    _record_run(tmp_path, base, branch)
    monkeypatch.chdir(tmp_path)

    result = CliRunner().invoke(app, ["review-branch", RUN_ID])

    assert result.exit_code == 1, result.output
    assert "Merge with main: CONFLICT in README.md" in result.stdout


def test_a_file_outside_the_recorded_fence_is_named_and_exits_one(tmp_path, monkeypatch):
    # The committed project file allows docs/**, so this only fails if the
    # fence comes from the run's own record.
    base = _base_repo(tmp_path)
    branch = f"ai/{RUN_ID}"
    _run_branch(tmp_path, branch, {"src/app.py": "print('b')\n", "docs/other.md": "notes\n"})
    _record_run(
        tmp_path,
        base,
        branch,
        config_layers=[{"scope": {"include": ["src/**"], "exclude": []}}],
    )
    monkeypatch.chdir(tmp_path)

    result = CliRunner().invoke(app, ["review-branch", RUN_ID])

    assert result.exit_code == 1, result.output
    assert "Outside the scope fence (1):" in result.stdout
    assert "  docs/other.md" in result.stdout


def test_a_deleted_run_branch_points_at_the_saved_change(tmp_path, monkeypatch):
    base = _base_repo(tmp_path)
    branch = f"ai/{RUN_ID}"
    _run_branch(tmp_path, branch, {"src/app.py": "print('b')\n"})
    _git(tmp_path, "branch", "-D", branch)
    _record_run(tmp_path, base, branch)
    monkeypatch.chdir(tmp_path)

    result = CliRunner().invoke(app, ["review-branch", RUN_ID])

    assert result.exit_code == 0, result.output
    assert "execution/final-change.patch" in result.stdout
    assert f"The run branch {branch} no longer exists" in result.stdout


# --- Lines deleted from documents and role files ---------------------------

# The default fence has no roles/ entry, so a run that touches roles/ would
# also be reported as outside the fence. These tests are about deletions, so
# they record a fence wide enough that nothing is a violation.
WIDE_FENCE = [{"scope": {"include": ["**"], "exclude": []}}]


def _review(tmp_path, monkeypatch, base, branch, **record):
    _record_run(tmp_path, base, branch, config_layers=WIDE_FENCE, **record)
    monkeypatch.chdir(tmp_path)
    return CliRunner().invoke(app, ["review-branch", RUN_ID])


def test_deleted_readme_lines_are_counted_and_quoted_without_changing_the_exit_code(
    tmp_path, monkeypatch
):
    base = _base_repo(tmp_path)
    branch = f"ai/{RUN_ID}"
    # Lines 3 and 4 go; the rest of the root README stays.
    kept = {n: README_LINES[n - 1] for n in (1, 2, 5, 6, 7, 8, 9, 10)}
    _run_branch(tmp_path, branch, {"README.md": "".join(f"{kept[n]}\n" for n in sorted(kept))})

    result = _review(tmp_path, monkeypatch, base, branch)

    assert result.exit_code == 0, result.output
    assert "Lines deleted from documents and role files (2 in 1 file):" in result.stdout
    assert "  README.md: 2 deleted" in result.stdout
    assert "    - line 3" in result.stdout
    assert "    - line 4" in result.stdout
    assert "Report incomplete" not in result.stdout


def test_a_deleted_roles_file_is_listed_even_though_it_is_not_markdown(tmp_path, monkeypatch):
    # The starting commit carries a role file; the run deletes it.
    subprocess.run(["git", "init", "-q", "-b", "main", str(tmp_path)], check=True)
    _git(tmp_path, "config", "user.email", "t@t.t")
    _git(tmp_path, "config", "user.name", "T")
    _write(tmp_path, ".ai/project.yaml", PROJECT_YAML)
    _write(tmp_path, "roles/writer.txt", "Without this file, stop.\nSecond rule.\n")
    _write(tmp_path, "src/app.py", "print('a')\n")
    base = _commit(tmp_path, "contract")
    branch = f"ai/{RUN_ID}"
    _git(tmp_path, "checkout", "-q", "-b", branch)
    (tmp_path / "roles" / "writer.txt").unlink()
    _commit(tmp_path, "run change")
    _git(tmp_path, "checkout", "-q", "main")

    result = _review(tmp_path, monkeypatch, base, branch)

    assert "  roles/writer.txt: 2 deleted" in result.stdout
    assert "    - Without this file, stop." in result.stdout


def test_a_rename_with_edits_counts_only_the_lines_that_went(tmp_path, monkeypatch):
    _base_repo(tmp_path)
    branch = f"ai/{RUN_ID}"
    body = "".join(f"rule {n}\n" for n in range(1, 21))
    _git(tmp_path, "checkout", "-q", "-b", "setup")
    _write(tmp_path, "docs/old.md", body)
    base = _commit(tmp_path, "docs")
    _git(tmp_path, "checkout", "-q", "main")
    _git(tmp_path, "merge", "-q", "setup")
    _git(tmp_path, "checkout", "-q", "-b", branch)
    _git(tmp_path, "mv", "docs/old.md", "docs/new.md")
    # Rule 7 is dropped during the move.
    _write(tmp_path, "docs/new.md", body.replace("rule 7\n", ""))
    _commit(tmp_path, "rename and edit")
    _git(tmp_path, "checkout", "-q", "main")

    result = _review(tmp_path, monkeypatch, base, branch)

    assert "  docs/new.md (was docs/old.md): 1 deleted" in result.stdout
    assert "    - rule 7" in result.stdout
    assert "rule 8" not in result.stdout


def test_lines_main_deleted_after_the_run_started_are_not_the_runs(tmp_path, monkeypatch):
    base = _base_repo(tmp_path)
    branch = f"ai/{RUN_ID}"
    _run_branch(tmp_path, branch, {"src/app.py": "print('b')\n"})
    # main drops most of the README after the run began.
    _write(tmp_path, "README.md", "line 1\n")
    _commit(tmp_path, "main work")

    result = _review(tmp_path, monkeypatch, base, branch)

    assert "Lines deleted from documents and role files: none" in result.stdout


def test_code_and_non_roles_files_are_not_in_the_deletion_report(tmp_path, monkeypatch):
    base = _base_repo(tmp_path)
    branch = f"ai/{RUN_ID}"
    _run_branch(tmp_path, branch, {"src/app.py": ""})

    result = _review(tmp_path, monkeypatch, base, branch)

    assert "Lines deleted from documents and role files: none" in result.stdout


def test_only_the_first_deleted_lines_are_printed_but_the_count_is_whole(tmp_path, monkeypatch):
    _base_repo(tmp_path)
    branch = f"ai/{RUN_ID}"
    _git(tmp_path, "checkout", "-q", "-b", "setup")
    _write(tmp_path, "docs/long.md", "".join(f"rule {n}\n" for n in range(1, 31)))
    base = _commit(tmp_path, "docs")
    _git(tmp_path, "checkout", "-q", "main")
    _git(tmp_path, "merge", "-q", "setup")
    _git(tmp_path, "checkout", "-q", "-b", branch)
    (tmp_path / "docs" / "long.md").unlink()
    _commit(tmp_path, "run change")
    _git(tmp_path, "checkout", "-q", "main")

    result = _review(tmp_path, monkeypatch, base, branch)

    assert "  docs/long.md: 30 deleted" in result.stdout
    assert "    - rule 20" in result.stdout
    assert "    - rule 21" not in result.stdout
    assert "    ... and 10 more" in result.stdout


def test_deletions_are_measured_to_the_recorded_final_commit(tmp_path, monkeypatch):
    base = _base_repo(tmp_path)
    branch = f"ai/{RUN_ID}"
    _run_branch(tmp_path, branch, {"src/app.py": "print('b')\n"})
    final = _git(tmp_path, "rev-parse", branch)
    # A commit added to the branch after the run finished.
    _git(tmp_path, "checkout", "-q", branch)
    _write(tmp_path, "README.md", "line 1\n")
    _commit(tmp_path, "after the run")
    _git(tmp_path, "checkout", "-q", "main")

    result = _review(tmp_path, monkeypatch, base, branch, final_commit=final)

    assert "Lines deleted from documents and role files: none" in result.stdout


def _repo_and_manifest(tmp_path, base, branch):
    manifest = RunManifest(
        run_id=RUN_ID,
        repository="demo",
        workflow="standard",
        tier=Tier.STANDARD,
        project_class=ProjectClass.INTERNAL_UTILITY,
        git=GitBlock(base_commit=base, branch=branch),
    )
    return GitRepo(tmp_path), manifest


def test_a_report_is_complete_when_every_check_ran(tmp_path):
    base = _base_repo(tmp_path)
    branch = f"ai/{RUN_ID}"
    _run_branch(tmp_path, branch, {"src/app.py": "print('b')\n"})
    repo, manifest = _repo_and_manifest(tmp_path, base, branch)

    review = review_run(repo, manifest, "main", _fence())

    assert review.complete
    assert review.incomplete_reasons == []


def _fence():
    return ScopeFence.from_config(Scope(include=["**"], exclude=[]))


def test_a_merge_check_that_could_not_run_makes_the_report_incomplete(tmp_path, monkeypatch):
    base = _base_repo(tmp_path)
    branch = f"ai/{RUN_ID}"
    _run_branch(tmp_path, branch, {"src/app.py": "print('b')\n"})
    repo, manifest = _repo_and_manifest(tmp_path, base, branch)

    def broken(self, left, right):
        raise GitCommandError("git merge-tree failed (129): unknown option")

    monkeypatch.setattr(GitRepo, "merge_conflict_paths", broken)

    review = review_run(repo, manifest, "main", _fence())

    assert not review.blocks  # the command's exit code is unchanged
    assert not review.complete
    assert "Report incomplete: the merge check did not run." in render(review)


def test_a_deleted_line_check_that_could_not_run_is_not_read_as_none(tmp_path, monkeypatch):
    base = _base_repo(tmp_path)
    branch = f"ai/{RUN_ID}"
    _run_branch(tmp_path, branch, {"README.md": "line 1\n"})
    repo, manifest = _repo_and_manifest(tmp_path, base, branch)

    def broken(self, base, tip):
        raise GitCommandError("git diff failed (128): bad object")

    monkeypatch.setattr(GitRepo, "deleted_line_counts", broken)

    review = review_run(repo, manifest, "main", _fence())
    text = render(review)

    assert not review.complete
    assert "Lines deleted from documents and role files: not checked" in text
    assert "documents and role files: none" not in text


def test_a_missing_branch_makes_the_report_incomplete(tmp_path):
    base = _base_repo(tmp_path)
    branch = f"ai/{RUN_ID}"
    repo, manifest = _repo_and_manifest(tmp_path, base, branch)

    review = review_run(repo, manifest, "main", _fence())

    assert not review.complete
    assert "Report incomplete: the run's branch could not be read." in render(review)
