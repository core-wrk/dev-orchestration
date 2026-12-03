"""A run can continue on another vendor, but only when the operator asks for it."""

import json
from datetime import UTC, datetime, timedelta

import pytest
from typer.testing import CliRunner

import dev_orchestration.cli as cli_module
from dev_orchestration.adapters.base import AgentTimeoutError
from dev_orchestration.adapters.registry import RoleRegistry
from dev_orchestration.artifacts.store import RunStore
from dev_orchestration.config.models import RoleConfig
from dev_orchestration.domain.enums import RunState
from dev_orchestration.workflow import recovery as recovery_module
from dev_orchestration.workflow import restart as restart_module
from dev_orchestration.workflow.recovery import ResumeRefused, resume_run
from dev_orchestration.workflow.scheduler import SchedulerQueue
from tests.test_cli_run import (
    ROLES,
    _failed_verification_source,
    _latest_manifest,
    _restart_cli,
)
from tests.workflow.run_helpers import execute_run
from tests.workflow.test_resume import CONFIG, CRITERIA, Scripted, repo


def on_vendor(adapter, vendor, model, path="subscription"):
    return RoleRegistry(
        {role: RoleConfig(adapter="fake", model=model) for role in ROLES},
        {"fake": adapter},
        path=path,
        vendor=vendor,
    )


def paused_on_codex(tmp_path):
    git = repo(tmp_path)
    first = execute_run(
        git,
        CONFIG,
        on_vendor(Scripted(timeout_worker=True), "codex", "m"),
        "change app",
        tmp_path / "wt",
        CRITERIA,
    )
    assert first.final_state is RunState.PAUSED_INTERRUPTED
    return git, first.run_id


def switch_events(root, run_id):
    lines = (RunStore(root, run_id).root / "events.jsonl").read_text().splitlines()
    return [item for item in map(json.loads, lines) if item["event"] == "vendor_switched"]


def test_another_vendor_is_refused_without_the_flag_and_names_it(tmp_path):
    git, run_id = paused_on_codex(tmp_path)
    adapter = Scripted()
    with pytest.raises(ResumeRefused, match="--switch-vendor"):
        resume_run(git, CONFIG, on_vendor(adapter, "claude", "n"), run_id)
    assert adapter.seen == []
    assert switch_events(git.root, run_id) == []


def test_switch_continues_on_the_new_vendor_and_records_it(tmp_path):
    git, run_id = paused_on_codex(tmp_path)
    queue = SchedulerQueue(tmp_path / "queue.json")
    queue.register(git.root, run_id, datetime.now(UTC))
    adapter = Scripted()

    outcome = resume_run(
        git,
        CONFIG,
        on_vendor(adapter, "claude", "n"),
        run_id,
        switch_vendor=True,
        scheduler_queue=queue,
    )

    assert outcome.final_state is RunState.COMPLETE_LOCAL
    assert adapter.seen == ["implementation_worker", "implementation_reviewer", "verifier"]
    store = RunStore(git.root, run_id)
    manifest = store.read_manifest()
    assert manifest.run_vendor == "claude"
    assert {binding.model_alias for binding in manifest.roles.values()} == {"n"}
    (event,) = switch_events(git.root, run_id)
    assert (event["from_vendor"], event["to_vendor"]) == ("codex", "claude")
    assert event["stage"] == "implementation_worker"
    assert event["roles"]["planner"] == {
        "from": {"adapter": "fake", "model": "m"},
        "to": {"adapter": "fake", "model": "n"},
    }
    kept = json.loads((store.root / "roles-before-switch-1.json").read_text())
    assert {item["model_alias"] for item in kept.values()} == {"m"}
    current = json.loads((store.root / "roles.json").read_text())
    assert {item["model_alias"] for item in current.values()} == {"n"}
    assert queue.due(datetime.now(UTC) + timedelta(days=1)) == []


def test_switch_never_changes_the_path(tmp_path):
    git, run_id = paused_on_codex(tmp_path)
    adapter = Scripted()
    with pytest.raises(ResumeRefused, match="different --path"):
        resume_run(
            git,
            CONFIG,
            on_vendor(adapter, "claude", "n", path="deepseek"),
            run_id,
            switch_vendor=True,
        )
    assert adapter.seen == []
    assert switch_events(git.root, run_id) == []


def test_plain_resume_after_a_switch_whose_first_stage_failed(tmp_path):
    git, run_id = paused_on_codex(tmp_path)
    queue = SchedulerQueue(tmp_path / "queue.json")
    first = resume_run(
        git,
        CONFIG,
        on_vendor(Scripted(timeout_worker=True), "claude", "n"),
        run_id,
        switch_vendor=True,
        scheduler_queue=queue,
    )
    assert first.final_state is RunState.PAUSED_INTERRUPTED

    adapter = Scripted()
    second = resume_run(
        git, CONFIG, on_vendor(adapter, "claude", "n"), run_id, scheduler_queue=queue
    )

    assert second.final_state is RunState.COMPLETE_LOCAL
    assert adapter.seen == ["implementation_worker", "implementation_reviewer", "verifier"]
    assert len(switch_events(git.root, run_id)) == 1


def test_restart_switch_gives_the_new_run_the_new_vendor(tmp_path, monkeypatch):
    root, source_id, adapter = _failed_verification_source(tmp_path, monkeypatch)
    queue = SchedulerQueue(tmp_path / "queue.json")
    monkeypatch.setattr(restart_module, "SchedulerQueue", lambda: queue)
    monkeypatch.setattr(recovery_module, "SchedulerQueue", lambda: queue)
    _restart_cli(monkeypatch, tmp_path, adapter)
    monkeypatch.setattr(
        cli_module, "default_registry", lambda *a, **k: on_vendor(adapter, "claude", "n")
    )
    monkeypatch.chdir(root)
    original_run = adapter.run
    timeout_once = True

    def interrupt_review(request):
        nonlocal timeout_once
        if timeout_once and request.role == "implementation_reviewer":
            timeout_once = False
            raise AgentTimeoutError(request.role, 1, "fake")
        return original_run(request)

    adapter.run = interrupt_review
    first = CliRunner().invoke(
        cli_module.app,
        [
            "restart",
            "--path",
            "subscription",
            "--vendor",
            "claude",
            "--switch-vendor",
            source_id,
            "--reason",
            "the other vendor ran out",
        ],
    )

    assert first.exit_code == 1, first.output
    paused = _latest_manifest(root)
    assert paused.status is RunState.PAUSED_INTERRUPTED
    assert paused.run_vendor == "claude"
    assert {binding.model_alias for binding in paused.roles.values()} == {"n"}
    store = RunStore(root, paused.run_id)
    saved = json.loads((store.root / "roles.json").read_text())
    assert {item["model_alias"] for item in saved.values()} == {"n"}
    assert (store.root / "roles-before-switch-1.json").is_file()
    (event,) = switch_events(root, paused.run_id)
    assert (event["from_vendor"], event["to_vendor"]) == ("mix", "claude")

    resumed = CliRunner().invoke(
        cli_module.app, ["resume", "--path", "subscription", "--vendor", "claude", paused.run_id]
    )

    assert resumed.exit_code == 0, resumed.output
    assert _latest_manifest(root).status is RunState.COMPLETE_LOCAL
