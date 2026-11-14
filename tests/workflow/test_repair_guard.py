from pathlib import Path

import pytest

from dev_orchestration.workflow import repair_guard
from dev_orchestration.workflow.repair_guard import guard_repair
from dev_orchestration.workflow.scope_check import ScopeViolation

SCOPE = {
    "gate": "implementation_review",
    "restricted": True,
    "files": ["src/app.py"],
}


def tree(root: Path) -> None:
    (root / "src").mkdir()
    (root / "src" / "app.py").write_text("old\n")
    (root / "tests").mkdir()
    (root / "tests" / "test_app.py").write_text("keep\n")


def everything(root: Path):
    return lambda: sorted(str(p.relative_to(root)) for p in root.rglob("*") if p.is_file())


def guard(root: Path, scope, first, correction, calls):
    def run(call):
        calls.append(call.__name__)
        return call()

    return guard_repair(
        scope,
        first,
        worktree=root,
        inventory=everything(root),
        all_files=everything(root),
        run=run,
        correct=lambda stray: correction(stray),
    )


def test_a_repair_inside_its_files_runs_once(tmp_path):
    tree(tmp_path)
    calls = []

    def first():
        (tmp_path / "src" / "app.py").write_text("new\n")
        return "done"

    def correction(stray):
        raise AssertionError("no correction expected")

    assert guard(tmp_path, SCOPE, first, correction, calls) == "done"
    assert (tmp_path / "src" / "app.py").read_text() == "new\n"


def test_stray_edits_are_reverted_and_the_worker_gets_one_corrective_call(tmp_path):
    tree(tmp_path)
    calls = []
    corrected = []

    def first():
        (tmp_path / "src" / "app.py").write_text("fixed\n")  # allowed
        (tmp_path / "tests" / "test_app.py").write_text("edited\n")  # stray edit
        (tmp_path / "tests" / "test_new.py").write_text("new\n")  # stray new file
        return "first"

    def correction(stray):
        corrected.append(stray)

        def second():
            return "second"

        return second

    result = guard(tmp_path, SCOPE, first, correction, calls)

    assert result == "second"
    assert corrected == [["tests/test_app.py", "tests/test_new.py"]]
    assert (tmp_path / "src" / "app.py").read_text() == "fixed\n"  # allowed edit kept
    assert (tmp_path / "tests" / "test_app.py").read_text() == "keep\n"  # restored
    assert not (tmp_path / "tests" / "test_new.py").exists()  # removed


def test_a_second_violation_stops_the_run(tmp_path):
    tree(tmp_path)

    def first():
        (tmp_path / "tests" / "test_app.py").write_text("edited\n")

    def correction(stray):
        def second():
            (tmp_path / "tests" / "test_other.py").write_text("again\n")

        return second

    with pytest.raises(ScopeViolation, match=r"after one corrective retry.*test_other\.py"):
        guard(tmp_path, SCOPE, first, correction, [])


def test_an_unrestricted_repair_is_not_inspected(tmp_path):
    tree(tmp_path)

    def first():
        (tmp_path / "tests" / "test_app.py").write_text("edited\n")
        return "done"

    def correction(stray):
        raise AssertionError("no correction expected")

    scope = {**SCOPE, "restricted": False, "files": None}
    assert guard(tmp_path, scope, first, correction, []) == "done"
    assert guard(tmp_path, None, first, correction, []) == "done"


def test_a_tree_too_large_to_snapshot_stops_at_the_first_violation(tmp_path, monkeypatch):
    tree(tmp_path)
    monkeypatch.setattr(repair_guard, "SNAPSHOT_LIMIT_BYTES", 1)

    def first():
        (tmp_path / "tests" / "test_app.py").write_text("edited\n")

    def correction(stray):
        raise AssertionError("no retry expected")

    with pytest.raises(ScopeViolation, match="not allowed to change"):
        guard(tmp_path, SCOPE, first, correction, [])
