"""Subscription-backed model work needs a per-command opt-in and a confirmed prompt."""

from datetime import UTC, datetime, timedelta

import pytest
from typer.testing import CliRunner

import dev_orchestration.cli as cli_module
from dev_orchestration.adapters.registry import OPENROUTER, RoleRegistry
from dev_orchestration.config.models import RoleConfig
from dev_orchestration.domain.enums import RunState
from dev_orchestration.workflow.scheduler import SchedulerQueue
from tests.test_cli_run import (
    ROLES,
    ScriptedAdapter,
    _dead_run,
    _use_local_worktree,
    repo,
    store,
)

ABSENT = "20260829-101500_standard_absent"
DEAD = "20260829-101500_standard_dead"

# A bogus run id is enough for resume, restart and approve: they reach the guard
# before their run lookup. retry looks the run up first, so it needs the dead-run
# fixture below.
GUARDED = {
    "run": ["run", "--path", "subscription", "add a flag", "--goal", "guarded"],
    "resume": ["resume", "--path", "subscription", ABSENT],
    "restart": ["restart", "--path", "subscription", ABSENT, "--reason", "recheck"],
    "retry": ["retry", "--path", "subscription", DEAD],
    "approve": ["approve", "--path", "subscription", ABSENT],
}


def subscription_registry(adapter):
    """A registry whose every role runs on a plan rather than a hosted endpoint."""
    return RoleRegistry(
        {role: RoleConfig(adapter="fake", model="m") for role in ROLES},
        {"fake": adapter},
        path="subscription",
    )


def hosted_registry(adapter, path):
    """A registry whose every role runs on OpenRouter, so nothing spends a plan.

    A role endpoint is only valid on the claude adapter, which is how the registry
    expands a DeepSeek role, so the fake stands in for claude here.
    """
    return RoleRegistry(
        {role: RoleConfig(adapter="claude", model="m", endpoint=OPENROUTER) for role in ROLES},
        {"claude": adapter},
        path=path,
    )


def on_subscription(adapter):
    """A default_registry stand-in that binds every role to the scripted fake."""
    return lambda *args, **kwargs: subscription_registry(adapter)


def on_hosted(adapter, path):
    """A default_registry stand-in that binds every role to a hosted endpoint."""
    return lambda *args, **kwargs: hosted_registry(adapter, path)


def run_directories(root):
    directory = root / ".ai" / "runs"
    return sorted(directory.glob("*")) if directory.is_dir() else []


@pytest.mark.parametrize("command", sorted(GUARDED))
def test_guarded_commands_refuse_subscription_work(tmp_path, monkeypatch, command):
    root = repo(tmp_path)
    adapter = ScriptedAdapter()
    monkeypatch.setattr(cli_module, "default_registry", on_subscription(adapter))
    if command == "retry":
        _dead_run(root, "worker_no_changes")
    monkeypatch.chdir(root)
    before = run_directories(root)

    result = CliRunner().invoke(cli_module.app, GUARDED[command])

    assert result.exit_code == 1, result.output
    assert "--allow-subscription" in result.output
    assert "implementation_worker" in result.output
    assert adapter.seen == []
    assert run_directories(root) == before


def test_a_confirmed_opt_in_runs_the_work(tmp_path, monkeypatch):
    root = repo(tmp_path)
    adapter = ScriptedAdapter()
    monkeypatch.setattr(cli_module, "default_registry", on_subscription(adapter))
    monkeypatch.setattr(cli_module, "_stdin_is_interactive", lambda: True)
    _use_local_worktree(monkeypatch, root)
    monkeypatch.chdir(root)

    result = CliRunner().invoke(
        cli_module.app,
        [
            "run",
            "--path",
            "subscription",
            "add a flag",
            "--goal",
            "confirmed",
            "--allow-subscription",
        ],
        input="y\n",
    )

    assert result.exit_code == 0, result.output
    assert adapter.seen


def test_an_empty_answer_is_a_refusal(tmp_path, monkeypatch):
    root = repo(tmp_path)
    adapter = ScriptedAdapter()
    monkeypatch.setattr(cli_module, "default_registry", on_subscription(adapter))
    monkeypatch.setattr(cli_module, "_stdin_is_interactive", lambda: True)
    monkeypatch.chdir(root)

    result = CliRunner().invoke(
        cli_module.app,
        [
            "run",
            "--path",
            "subscription",
            "add a flag",
            "--goal",
            "declined",
            "--allow-subscription",
        ],
        input="\n",
    )

    assert result.exit_code == 1, result.output
    assert "not confirmed" in result.output
    assert adapter.seen == []
    assert run_directories(root) == []


def test_the_flag_without_a_terminal_is_refused(tmp_path, monkeypatch):
    root = repo(tmp_path)
    adapter = ScriptedAdapter()
    monkeypatch.setattr(cli_module, "default_registry", on_subscription(adapter))
    monkeypatch.chdir(root)

    # A piped "y" is not a person at a terminal, so this still fails closed.
    result = CliRunner().invoke(
        cli_module.app,
        [
            "run",
            "--path",
            "subscription",
            "add a flag",
            "--goal",
            "no-terminal",
            "--allow-subscription",
        ],
        input="y\n",
    )

    assert result.exit_code == 1, result.output
    assert "interactive terminal" in result.output
    assert adapter.seen == []


def test_deepseek_needs_no_opt_in(tmp_path, monkeypatch):
    root = repo(tmp_path)
    adapter = ScriptedAdapter()
    monkeypatch.setenv("OPENROUTER_API_KEY", "test-key")
    monkeypatch.setattr(cli_module, "default_registry", on_hosted(adapter, "deepseek"))
    _use_local_worktree(monkeypatch, root)
    monkeypatch.chdir(root)

    result = CliRunner().invoke(
        cli_module.app,
        ["run", "--path", "deepseek", "add a flag", "--goal", "hosted"],
    )

    assert result.exit_code == 0, result.output
    assert adapter.seen


def test_a_custom_path_with_every_role_hosted_needs_no_opt_in(tmp_path, monkeypatch):
    root = repo(tmp_path)
    adapter = ScriptedAdapter()
    monkeypatch.setenv("OPENROUTER_API_KEY", "test-key")
    monkeypatch.setattr(cli_module, "default_registry", on_hosted(adapter, "custom"))
    _use_local_worktree(monkeypatch, root)
    monkeypatch.chdir(root)

    result = CliRunner().invoke(
        cli_module.app,
        ["run", "--path", "custom", "add a flag", "--goal", "mixed"],
    )

    assert result.exit_code == 0, result.output
    assert adapter.seen


def test_the_scheduler_never_resumes_subscription_work(tmp_path, monkeypatch):
    root = repo(tmp_path)
    run_id = "20260829-101500_standard_paused"
    store(root, run_id, RunState.PAUSED_USAGE)
    queue = SchedulerQueue(tmp_path / "queue.json")
    queue.register(root, run_id, datetime.now(UTC) - timedelta(seconds=1))
    resumed = []

    monkeypatch.setattr(cli_module, "SchedulerQueue", lambda: queue)
    monkeypatch.setattr(cli_module, "adopt_login_shell_path", lambda: None)
    monkeypatch.setattr(cli_module, "default_registry", on_subscription(ScriptedAdapter()))
    monkeypatch.setattr(cli_module, "resume_due", lambda *a, **k: resumed.append(a))

    result = CliRunner().invoke(cli_module.app, ["scheduler", "tick"])

    assert resumed == []
    assert result.exit_code == 0, result.output
    assert "automatic resume stopped" in result.output
    assert queue.due() == []
