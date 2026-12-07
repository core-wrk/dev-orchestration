"""`dev-orch review-branch` against throwaway git repositories.

Every repository is built from scratch in ``tmp_path``; nothing here calls a
model or touches a real checkout.
"""

import subprocess

from typer.testing import CliRunner

from dev_orchestration.artifacts.store import RunStore
from dev_orchestration.cli import app
from dev_orchestration.domain.enums import ProjectClass, Tier
from dev_orchestration.domain.run import GitBlock, RunManifest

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


def _record_run(tmp_path, base, branch, config_layers=None):
    RunStore(tmp_path, RUN_ID).initialize(
        RunManifest(
            run_id=RUN_ID,
            repository="demo",
            workflow="standard",
            tier=Tier.STANDARD,
            project_class=ProjectClass.INTERNAL_UTILITY,
            git=GitBlock(base_commit=base, branch=branch),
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
