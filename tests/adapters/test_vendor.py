import json
from pathlib import Path

import pytest
from typer.testing import CliRunner

from dev_orchestration import cli
from dev_orchestration.adapters.antigravity import (
    AntigravityAdapter,
    antigravity_usage,
    command_rules,
    decode_output,
)
from dev_orchestration.adapters.base import AgentRequest
from dev_orchestration.adapters.registry import (
    DEFAULT_ROLES,
    RunPathError,
    default_registry,
)
from dev_orchestration.domain.enums import RunState
from dev_orchestration.git.repo import GitRepo
from dev_orchestration.workflow.runner import execute_run
from tests.adapters.test_run_path import KEY, project
from tests.test_cli_run import repo
from tests.workflow.test_resume import CRITERIA, Scripted, registry


def test_mix_is_todays_defaults():
    built = default_registry(path="subscription", vendor="mix", environ={})
    assert built.roles == DEFAULT_ROLES
    assert built.vendor == "mix"


@pytest.mark.parametrize(
    ("vendor", "planner", "worker"),
    [
        ("claude", "claude-opus-5-5", "claude-sonnet-5-5"),
        ("codex", "sol", "luna"),
        ("antigravity", "gemini-4-neon-high", "gemini-4-neon-high"),
    ],
)
def test_one_vendor_puts_every_role_on_that_vendor(vendor, planner, worker):
    built = default_registry(path="subscription", vendor=vendor, environ={})
    assert set(built.roles) == set(DEFAULT_ROLES)
    assert {binding.adapter for binding in built.roles.values()} == {vendor}
    assert built.roles["planner"].model == planner
    assert built.roles["implementation_worker"].model == worker
    assert built.roles["implementation_worker"].timeout_seconds == 1800
    assert built.vendor == vendor


def test_antigravity_vendor_uses_gemini_4_role_defaults():
    built = default_registry(path="subscription", vendor="antigravity", environ={})
    assert {role: binding.model for role, binding in built.roles.items()} == {
        "classifier": "gemini-4-hydrogen-low",
        "planner": "gemini-4-neon-high",
        "plan_reviewer": "gemini-4-carbon-high",
        "plan_reconciler": "gemini-4-hydrogen-high",
        "implementation_worker": "gemini-4-neon-high",
        "implementation_reviewer": "gemini-4-carbon-high",
        "verifier": "gemini-4-hydrogen-high",
    }
    assert all(binding.reasoning is None for binding in built.roles.values())


def test_one_vendor_refuses_a_role_on_another_vendor_and_names_it():
    config = project({"verifier": {"adapter": "claude", "model": "claude-sonnet-5-5"}})
    with pytest.raises(RunPathError, match="'verifier'"):
        default_registry(config, path="subscription", vendor="codex", environ={})


def test_one_vendor_keeps_a_same_vendor_setting():
    config = project({"verifier": {"adapter": "codex", "model": "sol"}})
    built = default_registry(config, path="subscription", vendor="codex", environ={})
    assert built.roles["verifier"].model == "sol"


def test_custom_accepts_an_antigravity_role_beside_deepseek():
    config = project(
        {
            "planner": {"adapter": "antigravity", "model": "gemini-4-neon-high"},
            "implementation_worker": {"adapter": "deepseek"},
        }
    )
    built = default_registry(config, path="custom", environ=KEY)
    assert built.roles["planner"].adapter == "antigravity"
    assert built.adapter_for("planner").name == "antigravity"


def test_vendor_needs_the_subscription_path():
    result = CliRunner().invoke(
        cli.app, ["run", "x", "--goal", "g", "--path", "deepseek", "--vendor", "codex"]
    )
    assert result.exit_code == 2
    assert "--vendor codex needs --path subscription" in result.output


def test_resume_with_another_vendor_is_refused(tmp_path, monkeypatch):
    root = repo(tmp_path / "repo")
    git = GitRepo(root)
    started = registry(Scripted(timeout_worker=True))
    started.path, started.vendor = "subscription", "codex"
    first = execute_run(
        git, cli._project_config(git), started, "change app", tmp_path / "wt", CRITERIA, goal_id="v"
    )
    assert first.final_state is RunState.PAUSED_INTERRUPTED
    assert cli.RunStore(root, first.run_id).read_manifest().run_vendor == "codex"
    adapter = Scripted()

    def other_vendor(*_, **__):
        built = registry(adapter)
        built.path, built.vendor = "subscription", "claude"
        return built

    monkeypatch.setattr(cli, "default_registry", other_vendor)
    monkeypatch.chdir(root)
    result = CliRunner().invoke(
        cli.app, ["resume", "--path", "subscription", "--vendor", "claude", first.run_id]
    )
    assert result.exit_code == 1
    assert "started on a different --vendor" in result.output
    assert "--switch-vendor" in result.output
    assert adapter.seen == []


def _request(tmp_path: Path, **kwargs) -> AgentRequest:
    return AgentRequest(role="r", prompt="p", cwd=tmp_path, model_alias="m", **kwargs)


def test_reviewers_run_in_plan_mode(tmp_path):
    cmd = AntigravityAdapter(binary="agy").build_command(_request(tmp_path, allowed_tools=["Read"]))
    assert cmd[cmd.index("--mode") + 1] == "plan"
    assert "accept-edits" not in cmd


def test_worker_may_edit_and_run_only_validation_commands(tmp_path):
    cmd = AntigravityAdapter(binary="agy").build_command(
        _request(tmp_path, write_access=True, validation_commands=("make check",))
    )
    assert cmd[cmd.index("--mode") + 1] == "accept-edits"
    allowed = json.loads(cmd[cmd.index("--settings") + 1])["permissions"]["allow"]
    assert "command(make check)" in allowed
    assert "command(git status)" in allowed
    assert not any("push" in rule for rule in allowed)
    assert cmd[-2:] == ["--print", cmd[-1]]


def test_command_rules_translate_the_claude_allowlist():
    assert command_rules(("pytest -q",))[0] == "command(pytest -q)"


def test_structured_reply_wins_over_text():
    envelope = {"status": "SUCCESS", "response": "chatter", "structured_output": {"v": 1}}
    assert decode_output(envelope, "") == {"v": 1}
    assert decode_output({"response": '{"a": 2}'}, "") == {"a": 2}
    assert decode_output({"response": "plain"}, "") == "plain"


def test_usage_is_normalised():
    usage = antigravity_usage(
        {
            "num_turns": 2,
            "usage": {
                "input_tokens": 100,
                "output_tokens": 10,
                "thinking_tokens": 5,
                "cache_read_tokens": 400,
            },
        }
    )
    assert usage["input_tokens"] == 100
    assert usage["cached_input_tokens"] == 400
    assert usage["output_tokens"] == 15
    assert usage["reasoning_tokens"] == 5
    assert usage["total_tokens"] == 515


def test_a_refused_command_that_ends_the_turn_is_an_error(tmp_path, monkeypatch):
    envelope = {
        "status": "SUCCESS",
        "response": "",
        "denied_actions": [{"action": "command", "display_name": "Bash"}],
        "usage": {"input_tokens": 1, "output_tokens": 1},
    }
    monkeypatch.setattr(
        "dev_orchestration.adapters.antigravity.run_provider_command",
        lambda *_, **__: (json.dumps(envelope), "no output produced", 0),
    )
    result = AntigravityAdapter(binary="agy").run(_request(tmp_path, write_access=True))
    assert result.exit_code == 1
    assert result.diagnostic["denied_actions"] == envelope["denied_actions"]


def test_prompt_names_the_allowed_commands(tmp_path):
    cmd = AntigravityAdapter(binary="agy").build_command(_request(tmp_path, allowed_tools=["Read"]))
    assert "`git diff`" in cmd[-1]
    assert "ends your turn" in cmd[-1]


def test_reads_are_allowed_under_home_only(tmp_path):
    cmd = AntigravityAdapter(binary="agy").build_command(_request(tmp_path, allowed_tools=["Read"]))
    allowed = json.loads(cmd[cmd.index("--settings") + 1])["permissions"]["allow"]
    assert f"read_file({Path.home()})" in allowed
    assert "read_file(/)" not in allowed


def test_quota_error_becomes_a_usage_pause_with_its_reset_time(tmp_path, monkeypatch):
    from dev_orchestration.adapters.usage import rejection

    stderr = (
        "error: Individual quota reached. Please upgrade your subscription to increase your "
        'limits. Resets in 2h30m0s.\nAGY_ERROR: {"status":"RESOURCE_EXHAUSTED"}'
    )
    monkeypatch.setattr(
        "dev_orchestration.adapters.antigravity.run_provider_command",
        lambda *_, **__: ("", stderr, 3),
    )
    result = AntigravityAdapter(binary="agy").run(_request(tmp_path))
    observation = rejection(result)
    assert observation is not None
    assert observation.state == "exhausted"
    waited = observation.reset_at - result.completed_at
    assert 2 * 3600 + 29 * 60 < waited.total_seconds() < 2 * 3600 + 31 * 60


def test_other_failures_are_not_a_usage_pause(tmp_path, monkeypatch):
    from dev_orchestration.adapters.usage import rejection

    monkeypatch.setattr(
        "dev_orchestration.adapters.antigravity.run_provider_command",
        lambda *_, **__: ("", "error: something broke", 1),
    )
    assert rejection(AntigravityAdapter(binary="agy").run(_request(tmp_path))) is None
