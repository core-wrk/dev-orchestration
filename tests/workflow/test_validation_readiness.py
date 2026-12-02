"""Validation readiness: gates bound by criteria, the worktree environment, scratch space."""

import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

from dev_orchestration.artifacts.store import RunStore
from dev_orchestration.config.models import ProjectConfig, ValidationCommand
from dev_orchestration.context.assembler import ContextContractError
from dev_orchestration.domain.enums import RunState, Tier
from dev_orchestration.workflow import runner as runner_module
from dev_orchestration.workflow.contract import check_binding_evidence, check_bindings
from dev_orchestration.workflow.criteria_commands import criteria_command_evidence
from dev_orchestration.workflow.recovery import ResumeRefused, resume_run
from dev_orchestration.workflow.restart import restart_run
from dev_orchestration.workflow.validation import (
    VALIDATION_TMPDIR_ENV,
    ValidationEnvironmentError,
    ValidationOutcome,
    invoked_executables,
    run_validations,
    validation_tmpdir,
)
from tests.workflow import test_resume
from tests.workflow.run_helpers import execute_run
from tests.workflow.test_phase2 import Varying, _config, _labels, _manifest
from tests.workflow.test_runner import CONFIG, CRITERIA, VERIFY, events, registry, repo, script

CONTRACT = "planning/acceptance-contract.json"


def _verdict(verdict, criteria=CRITERIA):
    return dict(
        VERIFY,
        outcome="PASS" if verdict == "PASS" else "CHANGES_REQUIRED",
        verdicts=[
            {"criterion_id": f"AC{index}", "verdict": verdict, "evidence": "observed"}
            for index, _ in enumerate(criteria, start=1)
        ],
    )


def _with_venv(git):
    """Give the base checkout an ignored .venv holding a stand-in tool."""
    tool = git.root / ".venv" / "bin" / "tool"
    tool.parent.mkdir(parents=True)
    tool.write_text("#!/bin/sh\nexit 0\n")
    tool.chmod(0o755)
    (git.root / ".gitignore").write_text(".ai/runs/\n.venv\n")
    subprocess.run(["git", "-C", str(git.root), "commit", "-qam", "ignore venv"], check=True)
    return git


# --- gates bound by criteria --------------------------------------------------------------


def test_a_binding_must_name_a_registered_gate_that_runs_for_the_tier():
    validation = {"unit": ValidationCommand(command="true", required_for=[Tier.STANDARD])}

    assert check_bindings(["the flag exists [check:unit]"], validation, Tier.STANDARD) == [
        {"check": "unit", "criterion": "the flag exists [check:unit]"}
    ]
    with pytest.raises(ContextContractError, match="unregistered validation gate"):
        check_bindings(["the flag exists [check:absent]"], validation, Tier.STANDARD)
    with pytest.raises(ContextContractError, match="does not run for the trivial tier"):
        check_bindings(["the flag exists [check:unit]"], validation, Tier.TRIVIAL)


def test_binding_evidence_reports_the_gate_command_exit_code_and_output():
    contract = {"check_bindings": [{"check": "unit", "criterion": "it works [check:unit]"}]}
    outcomes = [
        ValidationOutcome(
            name="unit",
            command="pytest -q",
            exit_code=0,
            passed=True,
            stdout_tail="3 passed",
            stderr_tail="",
        )
    ]

    evidence = check_binding_evidence(contract, outcomes)

    assert "[check:unit] for 'it works [check:unit]': `pytest -q` exit 0 (PASS)" in evidence
    assert "stdout: 3 passed" in evidence
    assert "no result was captured" in check_binding_evidence(contract, [])
    assert check_binding_evidence(None, outcomes) == ""
    assert check_binding_evidence({}, outcomes) == ""


def test_a_criterion_naming_an_unregistered_gate_stops_before_the_worker(tmp_path):
    adapter = Varying(script())
    outcome = execute_run(
        repo(tmp_path),
        CONFIG,
        registry(adapter),
        "add a flag",
        tmp_path / "wt",
        ["the flag exists [check:absent]"],
    )

    assert outcome.final_state is RunState.ESCALATED
    assert "unregistered validation gate" in outcome.reason
    assert "implementation_worker" not in adapter.seen


def test_a_criterion_binding_a_gate_the_tier_does_not_run_stops_before_the_worker(tmp_path):
    adapter = Varying(script(tier="trivial"))
    outcome = execute_run(
        repo(tmp_path),
        _config("true"),
        registry(adapter),
        "add a flag",
        tmp_path / "wt",
        ["the flag exists [check:unit]"],
    )

    assert outcome.final_state is RunState.ESCALATED
    assert "does not run for the trivial tier" in outcome.reason
    assert "implementation_worker" not in adapter.seen


def test_a_bound_gate_reaches_the_verifier_with_its_own_result(tmp_path):
    criteria = ["the module is present [check:unit]"]
    adapter = Varying(script(verifier=_verdict("PASS", criteria)))
    outcome = execute_run(
        repo(tmp_path),
        _config("test -f src/app.py"),
        registry(adapter),
        "go",
        tmp_path / "wt",
        criteria,
    )

    assert outcome.final_state is RunState.COMPLETE_LOCAL
    contract = json.loads((outcome.store_root / "planning/acceptance-contract.json").read_text())
    assert contract["check_bindings"] == [{"check": "unit", "criterion": criteria[0]}]
    verifier = next(request for request in adapter.requests if request.role == "verifier")
    evidence = _labels(verifier, "validation_evidence")[0]
    assert "Validation gates bound by acceptance criteria:" in evidence
    assert f"[check:unit] for {criteria[0]!r}: `test -f src/app.py` exit 0 (PASS)" in evidence


def test_a_run_saved_without_bindings_still_resumes(tmp_path):
    git = test_resume.repo(tmp_path)
    first = execute_run(
        git,
        test_resume.CONFIG,
        test_resume.registry(test_resume.Scripted(timeout_worker=True)),
        "change app",
        tmp_path / "wt",
        test_resume.CRITERIA,
    )
    assert first.final_state is RunState.PAUSED_INTERRUPTED
    contract = json.loads((first.store_root / "planning/acceptance-contract.json").read_text())
    assert "check_bindings" not in contract

    class Recording(test_resume.Scripted):
        def __init__(self):
            super().__init__()
            self.requests = []

        def run(self, request):
            self.requests.append(request)
            return super().run(request)

    adapter = Recording()
    resumed = resume_run(git, test_resume.CONFIG, test_resume.registry(adapter), first.run_id)

    assert resumed.final_state is RunState.COMPLETE_LOCAL
    verifier = next(request for request in adapter.requests if request.role == "verifier")
    assert "Validation gates bound by" not in _labels(verifier, "validation_evidence")[0]


def test_a_refused_quoted_criterion_command_is_recorded_before_the_worker(tmp_path):
    note = "Not run: `sh -c 'echo hi'`: it does not extend a registered validation command."
    adapter = Varying(script())
    outcome = execute_run(
        repo(tmp_path),
        _config("true"),
        registry(adapter),
        "go",
        tmp_path / "wt",
        ["`sh -c 'echo hi'` prints hi"],
    )

    assert outcome.final_state is RunState.COMPLETE_LOCAL
    recorded = events(outcome)
    refused = [event for event in recorded if event["event"] == "criteria_commands_refused"]
    executed = next(index for index, event in enumerate(recorded) if event["event"] == "executed")
    assert len(refused) == 1
    assert refused[0]["notes"] == [note]
    assert recorded.index(refused[0]) < executed


# --- the isolated environment -------------------------------------------------------------


def test_a_missing_required_link_stops_before_the_worker(tmp_path):
    data = CONFIG.model_dump(mode="json")
    data["validation_links"] = [".venv", "node_modules"]
    data["required_validation_links"] = ["node_modules"]
    adapter = Varying(script())
    outcome = execute_run(
        repo(tmp_path),
        ProjectConfig.model_validate(data),
        registry(adapter),
        "go",
        tmp_path / "wt",
        CRITERIA,
    )

    assert outcome.final_state is RunState.FAILED
    assert _manifest(outcome).terminal_cause == "environment"
    assert "implementation_worker" not in adapter.seen


def test_a_missing_directly_invoked_interpreter_stops_before_the_worker(tmp_path):
    adapter = Varying(script())
    outcome = execute_run(
        repo(tmp_path),
        _config(".venv/bin/python -m pytest"),
        registry(adapter),
        "go",
        tmp_path / "wt",
        CRITERIA,
    )

    assert outcome.final_state is RunState.FAILED
    assert _manifest(outcome).terminal_cause == "environment"
    assert ".venv/bin/python" in outcome.reason
    assert "implementation_worker" not in adapter.seen


def test_only_programs_named_by_a_relative_path_are_checked():
    commands = [
        ValidationCommand(
            command=".venv/bin/ruff check src && node_modules/.bin/vitest run",
            required_for=[Tier.STANDARD],
        ),
        ValidationCommand(command="npm run build", required_for=[Tier.STANDARD]),
        ValidationCommand(command="/usr/bin/env python3 -m pytest", required_for=[Tier.STANDARD]),
    ]

    assert invoked_executables(commands) == [".venv/bin/ruff", "node_modules/.bin/vitest"]


def test_a_missing_interpreter_stops_the_resumed_worker_before_it_runs(tmp_path):
    git = _with_venv(test_resume.repo(tmp_path))
    config = ProjectConfig.model_validate(
        test_resume.CONFIG.model_dump(mode="json")
        | {"validation": {"unit": {"command": ".venv/bin/tool", "required_for": ["standard"]}}}
    )
    first = execute_run(
        git,
        config,
        test_resume.registry(test_resume.Scripted(timeout_worker=True)),
        "change app",
        tmp_path / "wt",
        test_resume.CRITERIA,
    )
    assert first.final_state is RunState.PAUSED_INTERRUPTED

    shutil.rmtree(git.root / ".venv")
    adapter = test_resume.Scripted()
    resumed = resume_run(git, config, test_resume.registry(adapter), first.run_id)

    assert resumed.final_state is RunState.FAILED
    assert _manifest(resumed).terminal_cause == "environment"
    assert adapter.seen == []


def test_a_gate_whose_program_is_missing_is_an_environment_failure_with_no_repair(tmp_path):
    adapter = Varying(script())
    outcome = execute_run(
        repo(tmp_path),
        _config("definitely-not-a-program --check"),
        registry(adapter),
        "go",
        tmp_path / "wt",
        CRITERIA,
    )

    assert outcome.final_state is RunState.FAILED
    manifest = _manifest(outcome)
    assert manifest.terminal_cause == "environment"
    assert manifest.validation_repairs_reserved == 0
    assert adapter.worker_calls == 1
    assert "definitely-not-a-program" in outcome.reason


def test_a_failing_assertion_still_enters_normal_repair(tmp_path):
    adapter = Varying(script())
    outcome = execute_run(
        repo(tmp_path),
        _config("test \"$(cat src/app.py)\" = 'x = 3'"),
        registry(adapter),
        "go",
        tmp_path / "wt",
        CRITERIA,
    )

    assert outcome.final_state is RunState.COMPLETE_LOCAL
    assert _manifest(outcome).validation_repairs_reserved == 1
    assert adapter.worker_calls == 2


def test_only_the_shells_own_report_of_a_missing_program_is_an_environment_failure(tmp_path):
    """A gate that ran has judged the change, whatever its output reads.

    Only the shell's own message, with the status it uses for a program it could not
    find, means no gate ran at all. A missing-module error, the bare words "command not
    found" printed by the gate, and that phrase with status 127 but no shell message are
    all ordinary failing checks that take the normal repair path.
    """

    def run(command):
        return run_validations(
            {"unit": ValidationCommand(command=command, required_for=[Tier.STANDARD])},
            Tier.STANDARD,
            tmp_path,
        )

    for command, exit_code in (
        ("echo \"Error: Cannot find module './utils'\" >&2; exit 1", 1),
        ("printf 'command not found\\n' >&2; exit 1", 1),
        ("printf 'command not found\\n' >&2; exit 127", 127),
    ):
        judged = run(command)
        assert [outcome.exit_code for outcome in judged] == [exit_code]
        assert judged[0].passed is False

    with pytest.raises(ValidationEnvironmentError, match="needs a program that is not available"):
        run("definitely-not-a-program --check")


def test_a_gate_that_prints_the_shells_phrase_and_fails_takes_normal_repair(tmp_path):
    adapter = Varying(script())
    command = 'grep -q "^x = 3" src/app.py || { printf "command not found\\n" >&2; exit 1; }'
    outcome = execute_run(
        repo(tmp_path), _config(command), registry(adapter), "go", tmp_path / "wt", CRITERIA
    )

    assert outcome.final_state is RunState.COMPLETE_LOCAL
    assert _manifest(outcome).validation_repairs_reserved == 1
    assert adapter.worker_calls == 2


def test_a_gate_that_ran_and_failed_on_an_import_takes_normal_repair(tmp_path):
    adapter = Varying(script())
    command = (
        'grep -q "^x = 3" src/app.py '
        "|| { echo \"Error: Cannot find module './utils'\" >&2; exit 1; }"
    )
    outcome = execute_run(
        repo(tmp_path), _config(command), registry(adapter), "go", tmp_path / "wt", CRITERIA
    )

    assert outcome.final_state is RunState.COMPLETE_LOCAL
    assert _manifest(outcome).validation_repairs_reserved == 1
    assert adapter.worker_calls == 2


# --- temporary storage --------------------------------------------------------------------


def test_the_scratch_directory_is_unique_removed_and_outside_the_worktree(tmp_path, monkeypatch):
    monkeypatch.delenv(VALIDATION_TMPDIR_ENV, raising=False)
    worktree = tmp_path / "wt"
    worktree.mkdir()

    with validation_tmpdir() as outer:
        assert outer.is_dir()
        assert not outer.is_relative_to(worktree)
        assert os.environ[VALIDATION_TMPDIR_ENV] == str(outer)
        with validation_tmpdir() as inner:
            assert inner != outer
            assert os.environ[VALIDATION_TMPDIR_ENV] == str(inner)

    assert not outer.exists() and not inner.exists()
    assert VALIDATION_TMPDIR_ENV not in os.environ


@pytest.mark.parametrize(
    ("command", "timeout", "passed"),
    [
        ('touch "$DEV_ORCH_VALIDATION_TMPDIR/marker"', 1800, True),
        ('touch "$DEV_ORCH_VALIDATION_TMPDIR/marker"; exit 3', 1800, False),
        ('touch "$DEV_ORCH_VALIDATION_TMPDIR/marker"; sleep 30', 1, False),
    ],
)
def test_a_validation_command_builds_into_the_scratch_directory_and_leaves_nothing(
    tmp_path, command, timeout, passed
):
    commands = {
        "unit": ValidationCommand(
            command=command, required_for=[Tier.STANDARD], timeout_seconds=timeout
        )
    }

    with validation_tmpdir() as path:
        outcomes = run_validations(commands, Tier.STANDARD, tmp_path)
        assert outcomes[0].passed is passed
        assert (path / "marker").is_file()

    assert not path.exists()


def test_a_quoted_criterion_command_also_sees_the_scratch_directory(tmp_path):
    marker = tmp_path / "recorded.txt"
    probe = tmp_path / "probe.py"
    probe.write_text(
        "import os, pathlib, sys\n"
        "value = os.environ.get('DEV_ORCH_VALIDATION_TMPDIR', 'unset')\n"
        "pathlib.Path(sys.argv[1]).write_text(value)\n"
    )
    validation = {
        "probe": ValidationCommand(command="python3 probe.py", required_for=[Tier.STANDARD])
    }

    with validation_tmpdir() as path:
        evidence = criteria_command_evidence(
            [f"`python3 probe.py {marker}` recorded the directory"], validation, tmp_path
        )
        assert "exit 0 (PASS)" in evidence
        assert marker.read_text() == str(path)


def test_a_worker_self_check_can_use_the_scratch_directory(tmp_path):
    class Seeing(Varying):
        def __init__(self, scripts):
            super().__init__(scripts)
            self.tmpdirs = []

        def run(self, request):
            if request.role == "implementation_worker":
                self.tmpdirs.append(os.environ.get(VALIDATION_TMPDIR_ENV))
            return super().run(request)

    adapter = Seeing(script())
    outcome = execute_run(
        repo(tmp_path), _config("true"), registry(adapter), "go", tmp_path / "wt", CRITERIA
    )

    assert outcome.final_state is RunState.COMPLETE_LOCAL
    assert len(adapter.tmpdirs) == 1
    assert adapter.tmpdirs[0] and not Path(adapter.tmpdirs[0]).exists()


def test_a_run_leaves_no_build_output_in_the_worktree(tmp_path):
    adapter = Varying(script())
    command = (
        'mkdir -p "$DEV_ORCH_VALIDATION_TMPDIR/build" '
        '&& touch "$DEV_ORCH_VALIDATION_TMPDIR/build/out"'
    )
    outcome = execute_run(
        repo(tmp_path), _config(command), registry(adapter), "go", tmp_path / "wt", CRITERIA
    )

    assert outcome.final_state is RunState.COMPLETE_LOCAL
    worktree = next((tmp_path / "wt").glob("*/*"))
    assert not (worktree / "build").exists()


def test_a_worker_write_outside_the_scope_fence_still_stops_the_run(tmp_path):
    class Straying(Varying):
        def run(self, request):
            if request.role == "implementation_worker":
                Path(os.environ[VALIDATION_TMPDIR_ENV], "cache").mkdir()
                (request.cwd / "vendor").mkdir()
                (request.cwd / "vendor" / "sneaky.py").write_text("x\n")
            return super().run(request)

    adapter = Straying(script())
    outcome = execute_run(
        repo(tmp_path), _config("true"), registry(adapter), "go", tmp_path / "wt", CRITERIA
    )

    assert outcome.final_state is RunState.ESCALATED
    assert _manifest(outcome).terminal_cause == "scope_violation"
    assert "vendor/sneaky.py" in outcome.reason


# --- restarted runs -----------------------------------------------------------------------


def _rejected(criteria):
    """A verifier that passes every criterion yet rejects the change, so the run fails."""
    return dict(_verdict("PASS", criteria), outcome="CHANGES_REQUIRED")


def _failed_source(tmp_path, config, criteria):
    """A failed standard-tier run holding a saved change, ready to restart."""
    git = repo(tmp_path)
    adapter = Varying(script(verifier=_rejected(criteria)))
    outcome = execute_run(git, config, registry(adapter), "add a flag", tmp_path / "wt", criteria)

    assert outcome.final_state is RunState.FAILED
    return git, outcome


def test_a_restarted_run_gives_its_verifier_the_bound_gate_result(tmp_path):
    criteria = ["the module is present [check:unit]"]
    config = _config("test -f src/app.py")
    git, source = _failed_source(tmp_path, config, criteria)

    adapter = Varying(script(verifier=_verdict("PASS", criteria)))
    restarted = restart_run(
        git,
        config,
        registry(adapter),
        source.run_id,
        tmp_path / "wt2",
        from_stage="validation",
        reason="recheck the saved change",
    )

    assert restarted.final_state is RunState.COMPLETE_LOCAL
    child = RunStore(git.root, restarted.run_id)
    assert child.read_manifest().acceptance_contract_artifact == CONTRACT
    contract = json.loads((child.root / CONTRACT).read_text())
    assert contract["check_bindings"] == [{"check": "unit", "criterion": criteria[0]}]
    verifier = next(request for request in adapter.requests if request.role == "verifier")
    evidence = _labels(verifier, "validation_evidence")[0]
    assert "Validation gates bound by acceptance criteria:" in evidence
    assert f"[check:unit] for {criteria[0]!r}: `test -f src/app.py` exit 0 (PASS)" in evidence


def test_a_restart_refuses_a_criterion_bound_to_a_gate_the_configuration_lacks(
    tmp_path, monkeypatch
):
    """A plan saved before this check existed can bind a gate that is not registered.

    The source run is written with the contract preflight bypassed, which is how such a plan
    was accepted. The restart refuses it instead of rechecking the change blindly.
    """
    criteria = ["the module is present [check:absent]"]
    monkeypatch.setattr(runner_module, "save_contract", lambda *args, **kwargs: CONTRACT)
    config = _config("true")
    git, source = _failed_source(tmp_path, config, criteria)

    adapter = Varying(script())
    with pytest.raises(ResumeRefused, match="unregistered validation gate"):
        restart_run(
            git,
            config,
            registry(adapter),
            source.run_id,
            tmp_path / "wt2",
            from_stage="validation",
            reason="recheck the saved change",
        )

    assert adapter.seen == []
