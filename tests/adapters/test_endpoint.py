import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from dev_orchestration.adapters import endpoint as endpoint_module
from dev_orchestration.adapters.base import AgentRequest, EndpointKeyMissingError, FakeAdapter
from dev_orchestration.adapters.claude import (
    READ_ONLY_SHELL,
    READ_ONLY_TOOLS,
    ClaudeAdapter,
    shell_allowlist,
)
from dev_orchestration.adapters.endpoint import endpoint_env, reprice_usage
from dev_orchestration.adapters.registry import DEFAULT_ROLES, RoleRegistry
from dev_orchestration.config.models import EndpointConfig, RoleConfig

OPENROUTER = EndpointConfig(base_url="https://openrouter.ai/api", api_key_env="OPENROUTER_API_KEY")
MODEL = "qwen/qwen3.8-27b"
TEST_CMD = ".venv/bin/python -m pytest -q"


def _write_request(**kwargs):
    return AgentRequest(
        role="implementation_worker",
        prompt="do it",
        cwd=Path("/w"),
        write_access=True,
        validation_commands=(TEST_CMD, ".venv/bin/ruff check src"),
        **kwargs,
    )


def test_write_role_gets_edit_permission_and_only_declared_commands():
    cmd = ClaudeAdapter().build_command(_write_request())
    assert cmd[cmd.index("--permission-mode") + 1] == "acceptEdits"
    allowed = cmd[cmd.index("--allowedTools") + 1].split(",")
    assert allowed == [
        "Read",
        "Grep",
        "Glob",
        "Edit",
        "Write",
        f"Bash({TEST_CMD}:*)",
        "Bash(.venv/bin/ruff check src:*)",
        "Bash(.venv/bin/python -m pytest:*)",
        *(f"Bash({c}:*)" for c in READ_ONLY_SHELL),
    ]
    assert "--dangerously-skip-permissions" not in cmd


@pytest.mark.parametrize(
    ("command", "prefix"),
    [
        ("python3 -m unittest discover -s tests -p 'test_*.py'", "python3 -m unittest"),
        (".venv/bin/python -m pytest -p no:cacheprovider", ".venv/bin/python -m pytest"),
        ("node --test tests/", "node --test"),
        ("npm run test:run", "npm run test:run"),
        ("npx vitest run src", "npx vitest"),
    ],
)
def test_validation_commands_also_allow_their_test_runner(command, prefix):
    rules = shell_allowlist((command,))
    assert rules[0] == f"Bash({command}:*)"
    assert f"Bash({prefix}:*)" in rules


def test_shell_allowlist_keeps_other_commands_exact_and_excludes_code_runners():
    rules = shell_allowlist(
        (
            "git add -A -- migrations/gcp && node scripts/validate.mjs",
            "python3 -m pip install x",
        )
    )
    joined = " ".join(rules)
    assert "Bash(git add -A -- migrations/gcp && node scripts/validate.mjs:*)" in rules
    assert "Bash(python3 -m pip:*)" not in rules
    assert "Bash(node:*)" not in rules
    for unsafe in ("python3 -c", "node -e", "find", "sed", "tee", "sort", "rm"):
        assert f"Bash({unsafe}:*)" not in joined


def test_read_only_role_command_is_unchanged_by_write_support():
    cmd = ClaudeAdapter().build_command(
        AgentRequest(
            role="plan_reviewer",
            prompt="p",
            cwd=Path("/w"),
            allowed_tools=list(READ_ONLY_TOOLS),
        )
    )
    assert "--permission-mode" not in cmd
    assert cmd[cmd.index("--allowedTools") + 1] == "Read,Grep,Glob"
    assert "--dangerously-skip-permissions" in cmd


def test_registry_marks_only_write_roles_and_passes_validation_commands():
    registry = RoleRegistry(
        roles=DEFAULT_ROLES,
        adapters={"codex": FakeAdapter(), "claude": FakeAdapter()},
        validation_commands=(TEST_CMD,),
    )
    worker = registry.build_request("implementation_worker", "p", Path("/w"))
    assert worker.write_access is True
    assert worker.validation_commands == (TEST_CMD,)
    reviewer = registry.build_request("implementation_reviewer", "p", Path("/w"))
    assert reviewer.write_access is False
    assert reviewer.validation_commands == ()


def test_endpoint_env_routes_every_model_slot_and_blanks_the_anthropic_key():
    env = endpoint_env(
        "planner", OPENROUTER, MODEL, {"OPENROUTER_API_KEY": "sk-or-x", "PATH": "/bin"}
    )
    assert env["ANTHROPIC_BASE_URL"] == "https://openrouter.ai/api"
    assert env["ANTHROPIC_AUTH_TOKEN"] == "sk-or-x"
    assert env["ANTHROPIC_API_KEY"] == ""
    for slot in (
        "ANTHROPIC_MODEL",
        "ANTHROPIC_DEFAULT_OPUS_MODEL",
        "ANTHROPIC_DEFAULT_SONNET_MODEL",
        "ANTHROPIC_DEFAULT_HAIKU_MODEL",
        "ANTHROPIC_SMALL_FAST_MODEL",
        "CLAUDE_CODE_SUBAGENT_MODEL",
    ):
        assert env[slot] == MODEL
    assert env["PATH"] == "/bin"


@pytest.mark.parametrize("environ", [{}, {"OPENROUTER_API_KEY": "  "}])
def test_missing_key_fails_before_anything_is_launched(monkeypatch, environ):
    launched = []
    monkeypatch.setattr(
        "dev_orchestration.adapters.claude.subprocess.run",
        lambda *a, **k: launched.append(a),
    )
    monkeypatch.setattr("dev_orchestration.adapters.claude.os.environ", environ)
    request = AgentRequest(
        role="planner", prompt="p", cwd=Path("/w"), model_alias=MODEL, endpoint=OPENROUTER
    )
    with pytest.raises(EndpointKeyMissingError, match="OPENROUTER_API_KEY"):
        ClaudeAdapter().run(request)
    assert launched == []


def test_run_gives_the_subprocess_the_endpoint_environment(monkeypatch):
    seen = {}

    class Done:
        stdout = json.dumps({"result": "ok", "usage": {"output_tokens": 1}})
        returncode = 0
        stderr = ""

    def fake_run(cmd, **kwargs):
        seen.update(kwargs)
        return Done()

    monkeypatch.setattr("dev_orchestration.adapters.claude.subprocess.run", fake_run)
    monkeypatch.setattr(
        "dev_orchestration.adapters.claude.os.environ", {"OPENROUTER_API_KEY": "sk-or-x"}
    )
    monkeypatch.setattr(endpoint_module, "fetch_catalog", lambda: None)
    ClaudeAdapter().run(
        AgentRequest(
            role="planner", prompt="p", cwd=Path("/w"), model_alias=MODEL, endpoint=OPENROUTER
        )
    )
    assert seen["env"]["ANTHROPIC_BASE_URL"] == "https://openrouter.ai/api"
    assert seen["env"]["ANTHROPIC_API_KEY"] == ""


def test_endpoint_on_a_codex_role_is_rejected_when_config_loads():
    with pytest.raises(ValidationError, match="only supported on the claude adapter"):
        RoleConfig(adapter="codex", model="luna", endpoint=OPENROUTER)


def test_endpoint_requires_an_explicit_model():
    with pytest.raises(ValidationError, match="requires an explicit model"):
        RoleConfig(adapter="claude", endpoint=OPENROUTER)


def test_endpoint_url_must_be_https_and_key_must_be_a_variable_name():
    with pytest.raises(ValidationError):
        EndpointConfig(base_url="http://example.com", api_key_env="K")
    with pytest.raises(ValidationError):
        EndpointConfig(base_url="https://example.com", api_key_env="sk-or-abc123")


USAGE = {
    "input_tokens": 1000,
    "cached_input_tokens": 2000,
    "cache_creation_tokens": 0,
    "output_tokens": 100,
    "total_tokens": 3100,
    "cost_usd": 9.99,
    "by_model": {MODEL: {"input_tokens": 1000, "output_tokens": 100, "cost_usd": 9.99}},
}
PRICES = {MODEL: {"prompt": 0.000001, "completion": 0.00001, "input_cache_read": 0.0000005}}


def test_openrouter_cost_is_an_estimate_from_list_prices_not_the_claude_figure(monkeypatch):
    monkeypatch.setattr(endpoint_module, "fetch_catalog", lambda: PRICES)
    usage = reprice_usage(USAGE, MODEL, OPENROUTER)
    assert usage["cost_usd"] == pytest.approx(1000 * 1e-6 + 2000 * 5e-7 + 100 * 1e-5)
    assert usage["cost_source"] == "openrouter_list_price_estimate"
    assert usage["by_model"][MODEL]["cost_usd"] == pytest.approx(0.001 + 0.001)


def test_routing_variant_is_priced_from_its_base_model(monkeypatch):
    monkeypatch.setattr(endpoint_module, "fetch_catalog", lambda: PRICES)
    usage = reprice_usage({**USAGE, "by_model": {}}, MODEL + ":floor", OPENROUTER)
    assert usage["cost_usd"] == pytest.approx(1000 * 1e-6 + 2000 * 5e-7 + 100 * 1e-5)
    assert usage["cost_source"] == "openrouter_list_price_estimate"


def test_cost_is_unknown_when_the_catalog_is_unreachable_or_endpoint_is_not_openrouter(
    monkeypatch,
):
    monkeypatch.setattr(endpoint_module, "fetch_catalog", lambda: None)
    usage = reprice_usage(USAGE, MODEL, OPENROUTER)
    assert "cost_usd" not in usage and usage["cost_source"] == "unknown"
    other = EndpointConfig(base_url="https://llm.internal.example", api_key_env="K")
    monkeypatch.setattr(endpoint_module, "fetch_catalog", lambda: PRICES)
    usage = reprice_usage(USAGE, MODEL, other)
    assert "cost_usd" not in usage and "cost_usd" not in usage["by_model"][MODEL]
    assert usage["cost_source"] == "unknown"
