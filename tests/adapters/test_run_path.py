import pytest
from typer.testing import CliRunner

from dev_orchestration import cli
from dev_orchestration.adapters.registry import (
    DEFAULT_ROLES,
    OPENROUTER,
    RunPathError,
    default_registry,
    subscription_roles,
)
from dev_orchestration.config.models import GlobalConfig, ProjectConfig, RoleConfig
from dev_orchestration.domain.enums import RunState
from dev_orchestration.git.repo import GitRepo
from dev_orchestration.workflow.runner import execute_run
from tests.test_cli_run import repo
from tests.workflow.test_resume import CRITERIA, Scripted, registry

KEY = {"OPENROUTER_API_KEY": "test-key"}


def project(roles: dict) -> ProjectConfig:
    return ProjectConfig.model_validate(
        {"project": {"name": "demo", "class": "internal_utility"}, "roles": roles}
    )


def test_subscription_is_todays_defaults():
    built = default_registry(path="subscription", environ={})
    assert built.roles == DEFAULT_ROLES
    assert built.path == "subscription"


def test_deepseek_puts_all_seven_roles_on_openrouter():
    built = default_registry(path="deepseek", environ=KEY)
    assert set(built.roles) == set(DEFAULT_ROLES)
    for binding in built.roles.values():
        assert binding.adapter == "claude"
        assert binding.model == "@preset/dorch-deepseek"
        assert binding.endpoint == OPENROUTER
        assert binding.timeout_seconds == 1800


def test_deepseek_model_setting_names_the_preset():
    built = default_registry(
        global_config=GlobalConfig(deepseek_model="@preset/other"), path="deepseek", environ=KEY
    )
    assert {binding.model for binding in built.roles.values()} == {"@preset/other"}


def test_custom_mixes_claude_deepseek_and_codex():
    config = project(
        {
            "planner": {"adapter": "claude", "model": "claude-opus-5-5"},
            "implementation_worker": {"adapter": "deepseek"},
            "verifier": {"adapter": "codex", "model": "luna"},
        }
    )
    built = default_registry(config, path="custom", environ=KEY)
    assert built.roles["planner"] == RoleConfig(adapter="claude", model="claude-opus-5-5")
    assert built.roles["verifier"] == RoleConfig(adapter="codex", model="luna")
    worker = built.roles["implementation_worker"]
    assert (worker.adapter, worker.model, worker.endpoint) == (
        "claude",
        "@preset/dorch-deepseek",
        OPENROUTER,
    )
    assert built.roles["classifier"] == DEFAULT_ROLES["classifier"]


def test_custom_without_a_deepseek_role_is_refused():
    with pytest.raises(RunPathError, match="no role is assigned to DeepSeek"):
        default_registry(project({}), path="custom", environ=KEY)


def test_subscription_refuses_a_deepseek_role_and_names_it():
    config = project({"plan_reviewer": {"adapter": "deepseek"}})
    with pytest.raises(RunPathError, match="'plan_reviewer'"):
        default_registry(config, path="subscription", environ=KEY)


def test_deepseek_refuses_a_subscription_role_and_names_it():
    config = project({"verifier": {"adapter": "codex", "model": "luna"}})
    with pytest.raises(RunPathError, match="'verifier'"):
        default_registry(config, path="deepseek", environ=KEY)


def test_deepseek_without_the_key_stops_before_launch():
    with pytest.raises(RunPathError, match="OPENROUTER_API_KEY is not set"):
        default_registry(path="deepseek", environ={})


def test_deepseek_lists_no_subscription_roles():
    built = default_registry(path="deepseek", environ=KEY)
    assert subscription_roles("deepseek", built.roles) == []


def test_subscription_lists_every_role():
    built = default_registry(path="subscription", environ={})
    assert subscription_roles("subscription", built.roles) == sorted(DEFAULT_ROLES)


def test_custom_lists_only_the_roles_left_on_a_subscription():
    config = project({"implementation_worker": {"adapter": "deepseek"}})
    built = default_registry(config, path="custom", environ=KEY)
    assert subscription_roles("custom", built.roles) == sorted(
        set(DEFAULT_ROLES) - {"implementation_worker"}
    )


def test_custom_with_every_role_hosted_lists_none():
    config = project({role: {"adapter": "deepseek"} for role in DEFAULT_ROLES})
    built = default_registry(config, path="custom", environ=KEY)
    assert subscription_roles("custom", built.roles) == []


def test_resume_on_another_path_is_refused_with_the_hint(tmp_path, monkeypatch):
    root = repo(tmp_path / "repo")
    git = GitRepo(root)
    started = registry(Scripted(timeout_worker=True))
    started.path = "subscription"
    first = execute_run(
        git, cli._project_config(git), started, "change app", tmp_path / "wt", CRITERIA, goal_id="p"
    )
    assert first.final_state is RunState.PAUSED_INTERRUPTED
    assert cli.RunStore(root, first.run_id).read_manifest().run_path == "subscription"
    adapter = Scripted()

    def other_path(*_, **__):
        built = registry(adapter)
        built.path = "deepseek"
        return built

    monkeypatch.setattr(cli, "default_registry", other_path)
    monkeypatch.chdir(root)
    result = CliRunner().invoke(cli.app, ["resume", "--path", "deepseek", first.run_id])
    assert result.exit_code == 1
    assert "started on a different --path" in result.output
    assert adapter.seen == []


def test_path_option_defaults_to_deepseek():
    assert cli.PATH_OPTION.default == "deepseek"


def test_key_comes_from_keychain_when_unset(monkeypatch):
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    monkeypatch.setattr(cli, "_keychain_secret", lambda service: "kc-key")
    cli._ensure_openrouter_key("deepseek")
    assert cli.os.environ["OPENROUTER_API_KEY"] == "kc-key"


def test_environment_key_beats_keychain(monkeypatch):
    monkeypatch.setenv("OPENROUTER_API_KEY", "env-key")
    monkeypatch.setattr(cli, "_keychain_secret", lambda service: "kc-key")
    cli._ensure_openrouter_key("deepseek")
    assert cli.os.environ["OPENROUTER_API_KEY"] == "env-key"


def test_subscription_path_never_reads_keychain(monkeypatch):
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)

    def boom(service):
        raise AssertionError("keychain read on subscription path")

    monkeypatch.setattr(cli, "_keychain_secret", boom)
    cli._ensure_openrouter_key("subscription")
