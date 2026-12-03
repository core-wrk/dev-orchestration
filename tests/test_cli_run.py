import hashlib
import json
import subprocess
from datetime import UTC, datetime
from pathlib import Path

import pytest
from typer.testing import CliRunner

import dev_orchestration.cli as cli_module
from dev_orchestration.adapters.base import AdapterStatus, AgentResult
from dev_orchestration.adapters.registry import RoleRegistry
from dev_orchestration.artifacts.store import PlanOverwriteError, RunStore
from dev_orchestration.cli import app
from dev_orchestration.config.models import RoleConfig
from dev_orchestration.context.assembler import Category
from dev_orchestration.domain.enums import ProjectClass, RunState, Tier
from dev_orchestration.domain.run import RunManifest
from dev_orchestration.workflow.reporting import describe_status, list_runs
from dev_orchestration.workflow.runner import RunOutcome
from dev_orchestration.workflow.runner import execute_run as runner_execute_run

PLAN = "# external plan\n"
PASS = {"outcome": "PASS", "findings": []}
ROLES = (
    "classifier",
    "planner",
    "plan_reviewer",
    "plan_reconciler",
    "implementation_worker",
    "implementation_reviewer",
    "verifier",
)


class ScriptedAdapter:
    def __init__(self, tier="standard", profiles=None):
        self.seen = []
        self.requests = []
        self.tier = tier
        self.profiles = profiles or []
        self.fail_verification = False
        self.dependency_conflict = False

    def healthcheck(self):
        return AdapterStatus(name="fake", available=True)

    def supports(self, capability):
        return capability in {"exec", "read_only_review"}

    def run(self, request):
        self.seen.append(request.role)
        self.requests.append(request)
        if request.role == "dependency_analyst":
            findings = []
            if self.dependency_conflict:
                findings.append(
                    {
                        "relationship": "conflict",
                        "source": "docs/epic.md",
                        "excerpt": "Changed epic evidence.",
                        "current_behavior": "The declared epic has changed.",
                        "future_work": "The requested change conflicts with the epic.",
                        "approval_status": "approved",
                        "effect_on_task": "The conflict must be resolved before completion.",
                    }
                )
            now = datetime.now(UTC)
            return AgentResult(
                "fake",
                None,
                0,
                {
                    "findings": findings,
                    "searched_sources": [],
                    "inaccessible_sources": [],
                    "incomplete_searches": [],
                    "budget_exhausted": False,
                },
                now,
                now,
            )
        if request.role == "implementation_worker":
            (request.cwd / "src" / "app.py").write_text("x = 2\n")
        if request.role == "verifier":
            criteria = _criteria_from(request)
            payload = {
                "outcome": "CHANGES_REQUIRED" if self.fail_verification else "PASS",
                "verdicts": [
                    {
                        "criterion_id": item.split(":", 1)[0],
                        "verdict": "FAIL" if self.fail_verification else "PASS",
                        "evidence": "seen",
                    }
                    for item in criteria
                ],
            }
        else:
            payload = {
                "classifier": {
                    "tier": self.tier,
                    "rationale": "test",
                    "profiles": self.profiles,
                },
                "planner": PLAN,
                "plan_reviewer": PASS,
                "plan_reconciler": PLAN,
                "implementation_worker": "done",
                "implementation_reviewer": PASS,
            }[request.role]
        now = datetime.now(UTC)
        return AgentResult("fake", None, 0, payload, now, now)


def _criteria_from(request):
    """Read the numbered acceptance criteria (``AC1: text``) out of the verifier packet."""
    for item in request.context.items:
        if item.label == "acceptance_criteria":
            return [line for line in item.content.splitlines() if line]
    return []


def registry(adapter, *, dependency_discovery=False):
    roles = (*ROLES, *(("dependency_analyst",) if dependency_discovery else ()))
    return RoleRegistry(
        roles={role: RoleConfig(adapter="fake", model="m") for role in roles},
        adapters={"fake": adapter},
    )


def repo(tmp_path):
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    subprocess.run(["git", "-C", str(tmp_path), "config", "user.email", "t@t.t"], check=True)
    subprocess.run(["git", "-C", str(tmp_path), "config", "user.name", "T"], check=True)
    (tmp_path / ".ai").mkdir()
    (tmp_path / ".ai" / "project.yaml").write_text(
        'schema_version: "1.0"\nproject:\n  name: demo\n  class: internal_utility\nscope:\n  include: ["src/"]\n  exclude: []\n'
    )
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "app.py").write_text("x = 1\n")
    subprocess.run(["git", "-C", str(tmp_path), "add", "-A"], check=True)
    subprocess.run(["git", "-C", str(tmp_path), "commit", "-qm", "init"], check=True)
    return tmp_path


def store(root, run_id, status):
    result = RunStore(root, run_id)
    result.initialize(
        RunManifest(
            run_id=run_id,
            repository=str(root),
            workflow="standard",
            tier=Tier.STANDARD,
            project_class=ProjectClass.INTERNAL_UTILITY,
            status=status,
        )
    )
    return result


def test_status_shows_stage_and_next_action(tmp_path, monkeypatch):
    root = repo(tmp_path)
    store(root, "20260829-101500_standard_demo", RunState.IMPLEMENTATION_REVIEW)
    monkeypatch.chdir(root)
    result = CliRunner().invoke(app, ["status"])
    assert result.exit_code == 0, result.output
    assert "IMPLEMENTATION_REVIEW" in result.output and "Next:" in result.output


def test_status_never_prints_raw_json(tmp_path, monkeypatch):
    root = repo(tmp_path)
    store(root, "20260829-101500_standard_demo", RunState.VALIDATING)
    monkeypatch.chdir(root)
    result = CliRunner().invoke(app, ["status"])
    assert '{"' not in result.output and "schema_version" not in result.output


def test_status_shows_failure_class_and_reason(tmp_path, monkeypatch):
    root = repo(tmp_path)
    run = store(root, "20260829-101500_standard_failed", RunState.FAILED)
    run.update_manifest(
        failure_class="environment",
        failure_reason="validation dependency is missing",
        terminal_reason="validation dependency is missing",
    )
    monkeypatch.chdir(root)
    result = CliRunner().invoke(app, ["status", run.run_id])
    assert result.exit_code == 0
    assert "Failure class: environment" in result.output
    assert "Failure reason: validation dependency is missing" in result.output


def test_status_shows_repeated_validation_evidence_paths(tmp_path, monkeypatch):
    root = repo(tmp_path)
    run = store(root, "20260829-101500_standard_retry", RunState.FAILED)
    run.append_event(
        {
            "event": "validation_failure_repeated",
            "name": "unit",
            "source_artifacts": ["execution/validation-v1.json"],
            "child_artifact": "execution/validation-v2.json",
        }
    )
    monkeypatch.chdir(root)
    result = CliRunner().invoke(app, ["status", run.run_id])
    assert result.exit_code == 0
    assert "Notice: validation failure repeated" in result.output
    assert "execution/validation-v1.json" in result.output
    assert "execution/validation-v2.json" in result.output


def test_status_shows_policy_excluded_retry_history(tmp_path, monkeypatch):
    root = repo(tmp_path)
    run = store(root, "20260829-101500_standard_retry", RunState.FAILED)
    run.update_manifest(retry_of="20260829-100000_standard_source")
    run.append_event(
        {"event": "prior_failures_excluded", "source_run": "20260829-100000_standard_source"}
    )
    monkeypatch.chdir(root)
    result = CliRunner().invoke(app, ["status", run.run_id])
    assert result.exit_code == 0
    assert "prompt history excluded by policy" in result.output
    assert "20260829-100000_standard_source" in result.output


def test_status_shows_unavailable_legacy_retry_evidence(tmp_path, monkeypatch):
    root = repo(tmp_path)
    run = store(root, "20260829-101500_standard_retry", RunState.FAILED)
    run.update_manifest(retry_of="20260829-100000_standard_source")
    run.append_event(
        {"event": "prior_failures_unavailable", "source_run": "20260829-100000_standard_source"}
    )
    monkeypatch.chdir(root)
    result = CliRunner().invoke(app, ["status", run.run_id])
    assert result.exit_code == 0
    assert "source evidence unavailable" in result.output
    assert "20260829-100000_standard_source" in result.output


def test_every_run_state_has_next_action():
    for state in RunState:
        manifest = RunManifest(
            run_id="r",
            repository="x",
            workflow="w",
            tier=Tier.STANDARD,
            project_class=ProjectClass.INTERNAL_UTILITY,
            status=state,
        )
        assert "Next:" in describe_status(manifest, [])


def test_created_status_marks_missing_process_record_as_unknown_and_recommends_inspection():
    manifest = RunManifest(
        run_id="20260829-101500_standard_created",
        repository="x",
        workflow="standard",
        tier=Tier.STANDARD,
        project_class=ProjectClass.INTERNAL_UTILITY,
        status=RunState.CREATED,
    )

    rendered = describe_status(manifest, [], active_provider_recorded=False)

    assert "Process liveness: unknown" in rendered
    assert "inspect events and checkpoints" in rendered
    assert "Next:   start the run" not in rendered


def test_status_includes_saved_finding_summaries_from_the_selected_run(tmp_path, monkeypatch):
    root = repo(tmp_path)
    first = store(root, "20260829-101500_standard_first", RunState.ESCALATED)
    second = store(root, "20260829-101600_standard_second", RunState.ESCALATED)
    first.write_json_artifact(
        "review/plan-review-v1.json",
        {"outcome": "CHANGES_REQUIRED", "findings": [{"id": "F008", "summary": "bad path"}]},
    )
    second.write_json_artifact(
        "review/plan-review-v1.json",
        {
            "outcome": "CHANGES_REQUIRED",
            "findings": [{"id": "F008", "summary": "missing test"}],
        },
    )
    monkeypatch.chdir(root)

    first_status = CliRunner().invoke(app, ["status", first.run_id])
    second_status = CliRunner().invoke(app, ["status", second.run_id])

    assert first_status.exit_code == second_status.exit_code == 0
    assert first.run_id in first_status.output and "F008: bad path" in first_status.output
    assert second.run_id in second_status.output and "F008: missing test" in second_status.output
    assert "F008: missing test" not in first_status.output
    assert "F008: bad path" not in second_status.output


def test_blocked_status_includes_saved_finding_summaries(tmp_path, monkeypatch):
    root = repo(tmp_path)
    blocked = store(root, "20260829-101700_standard_blocked", RunState.BLOCKED)
    blocked.write_json_artifact(
        "review/plan-review-v1.json",
        {"outcome": "CHANGES_REQUIRED", "findings": [{"id": "F012", "summary": "missing owner"}]},
    )
    monkeypatch.chdir(root)

    result = CliRunner().invoke(app, ["status", blocked.run_id])

    assert result.exit_code == 0
    assert "Finding F012: missing owner" in result.output
    assert "Failure class:" not in result.output


@pytest.mark.parametrize("command", ["run", "resume", "restart", "retry"])
def test_unsuccessful_commands_report_run_scoped_findings(tmp_path, monkeypatch, command):
    if command == "retry":
        root, _ = _retry_fixture(tmp_path, monkeypatch, None)
    else:
        root = repo(tmp_path)
        monkeypatch.chdir(root)

    diagnostic = store(root, "20261014-101500_standard_diagnostic", RunState.FAILED)
    diagnostic.write_json_artifact(
        "review/implementation-review-v1.json",
        {"outcome": "BLOCK", "findings": [{"id": "F090", "summary": "acceptance mismatch"}]},
    )
    outcome = RunOutcome(
        run_id=diagnostic.run_id,
        final_state=RunState.FAILED,
        store_root=diagnostic.root,
        reason="verification failed",
    )
    monkeypatch.setattr(
        cli_module, "default_registry", lambda *args, **kwargs: RoleRegistry(roles={}, adapters={})
    )

    if command == "run":
        monkeypatch.setattr(cli_module, "execute_run", lambda *args, **kwargs: outcome)
        args = ["run", "--path", "subscription", "complete the task", "--goal", "diagnostic-test"]
    elif command == "resume":
        monkeypatch.setattr(cli_module, "resume_run", lambda *args, **kwargs: outcome)
        args = ["resume", "--path", "subscription", diagnostic.run_id]
    elif command == "restart":
        monkeypatch.setattr(cli_module, "restart_run", lambda *args, **kwargs: outcome)
        args = [
            "restart",
            "--path",
            "subscription",
            diagnostic.run_id,
            "--reason",
            "show saved findings",
        ]
    else:
        monkeypatch.setattr(cli_module, "execute_run", lambda *args, **kwargs: outcome)
        args = ["retry", "--path", "subscription", "20260829-101500_standard_dead"]

    result = CliRunner().invoke(app, args)

    assert result.exit_code == 1, result.output
    assert diagnostic.run_id in result.output
    assert "Finding F090: acceptance mismatch" in result.output
    assert "verification failed" in result.output


@pytest.mark.parametrize("saved_review", [None, "not valid JSON"])
def test_status_marks_missing_or_unreadable_saved_finding_summaries_unavailable(
    tmp_path, monkeypatch, saved_review
):
    root = repo(tmp_path)
    failed = store(root, "20260829-101700_standard_missing_review", RunState.ESCALATED)
    if saved_review is not None:
        review = failed.root / "review/plan-review-v1.json"
        review.parent.mkdir(parents=True, exist_ok=True)
        review.write_text(saved_review)
    monkeypatch.chdir(root)

    result = CliRunner().invoke(app, ["status", failed.run_id])

    assert result.exit_code == 0
    assert "Findings: unavailable" in result.output


def test_runs_lists_newest_first(tmp_path):
    root = repo(tmp_path)
    store(root, "20260829-090000_standard_a", RunState.COMPLETE_LOCAL)
    store(root, "20260829-100000_standard_b", RunState.ESCALATED)
    assert [run_id for run_id, _ in list_runs(root)] == [
        "20260829-100000_standard_b",
        "20260829-090000_standard_a",
    ]


def test_status_unknown_run_fails_cleanly(tmp_path, monkeypatch):
    root = repo(tmp_path)
    monkeypatch.chdir(root)
    result = CliRunner().invoke(app, ["status", "no-such-run"])
    assert (
        result.exit_code == 1
        and "no-such-run" in result.output
        and "Traceback" not in result.output
    )


def test_run_refuses_unsupported_tier_without_traceback(tmp_path, monkeypatch):
    root = repo(tmp_path)
    monkeypatch.chdir(root)
    result = CliRunner().invoke(
        app,
        [
            "run",
            "--path",
            "subscription",
            "rewrite auth",
            "--goal",
            "auth-rewrite",
            "--tier",
            "high_risk",
        ],
    )
    assert (
        result.exit_code == 1 and "high_risk" in result.output and "Traceback" not in result.output
    )


def test_run_requires_an_explicit_goal_id(tmp_path, monkeypatch):
    root = repo(tmp_path)
    monkeypatch.chdir(root)
    result = CliRunner().invoke(app, ["run", "--path", "subscription", "add a flag"])
    assert result.exit_code != 0
    assert "--goal" in result.output


def test_reviewed_plan_source_requires_an_external_plan(tmp_path, monkeypatch):
    root = repo(tmp_path)
    monkeypatch.chdir(root)
    result = CliRunner().invoke(
        app,
        [
            "run",
            "--path",
            "subscription",
            "add a flag",
            "--goal",
            "flag",
            "--reviewed-plan-from",
            "source",
        ],
    )
    assert result.exit_code == 1
    assert "requires --plan FILE" in result.output


def test_run_refuses_dirty_repository_and_names_file(tmp_path, monkeypatch):
    root = repo(tmp_path)
    (root / "scratch.txt").write_text("dirty\n")
    monkeypatch.chdir(root)
    result = CliRunner().invoke(
        app, ["run", "--path", "subscription", "add a flag", "--goal", "flag"]
    )
    assert (
        result.exit_code == 1
        and "scratch.txt" in result.output
        and "Traceback" not in result.output
    )


def _use_local_worktree(monkeypatch, tmp_path):
    def execute_in_tmp(repo, config, registry_value, request, _worktree_root, **kwargs):
        return runner_execute_run(
            repo,
            config,
            registry_value,
            request,
            tmp_path / "worktrees",
            **kwargs,
        )

    monkeypatch.setattr(cli_module, "execute_run", execute_in_tmp)


def _latest_manifest(root):
    manifests = sorted(
        path
        for path in (root / ".ai" / "runs").glob("*/manifest.json")
        if path.parent.name != ".goals"
    )
    return RunManifest.model_validate_json(manifests[-1].read_text(encoding="utf-8"))


def test_tier_override_is_effective_persisted_and_cannot_beat_minimum(tmp_path, monkeypatch):
    accepted_root = tmp_path / "accepted"
    accepted_root.mkdir()
    repo(accepted_root)
    accepted_adapter = ScriptedAdapter(tier="standard")
    monkeypatch.setattr(cli_module, "default_registry", lambda *a, **k: registry(accepted_adapter))
    _use_local_worktree(monkeypatch, accepted_root)
    monkeypatch.chdir(accepted_root)
    accepted = CliRunner().invoke(
        app,
        ["run", "--path", "subscription", "fix", "--goal", "accepted-fix", "--tier", "standard"],
    )
    assert accepted.exit_code == 0, accepted.output
    accepted_manifest = _latest_manifest(accepted_root)
    assert accepted_manifest.tier is Tier.STANDARD
    assert accepted_manifest.tier_override is Tier.STANDARD

    rejected_root = tmp_path / "rejected"
    rejected_root.mkdir()
    repo(rejected_root)
    rejected_adapter = ScriptedAdapter(tier="standard")
    monkeypatch.setattr(cli_module, "default_registry", lambda *a, **k: registry(rejected_adapter))
    _use_local_worktree(monkeypatch, rejected_root)
    monkeypatch.chdir(rejected_root)
    rejected = CliRunner().invoke(
        app,
        [
            "run",
            "--path",
            "subscription",
            "rewrite auth",
            "--goal",
            "rejected-auth",
            "--tier",
            "trivial",
        ],
    )
    assert rejected.exit_code == 1
    assert "Traceback" not in rejected.output
    assert _latest_manifest(rejected_root).status is RunState.ESCALATED

    minimum_root = tmp_path / "minimum"
    minimum_root.mkdir()
    repo(minimum_root)
    (minimum_root / ".ai" / "project.yaml").write_text(
        """schema_version: \"1.0\"
project:
  name: demo
  class: internal_utility
profiles:
  available: [auth]
  definitions:
    auth:
      minimum_tier: standard
      controls:
        security_review: required
scope:
  include: [\"src/\"]
  exclude: []
"""
    )
    subprocess.run(["git", "-C", str(minimum_root), "add", ".ai/project.yaml"], check=True)
    subprocess.run(["git", "-C", str(minimum_root), "commit", "-qm", "add profile"], check=True)
    minimum_adapter = ScriptedAdapter(tier="trivial", profiles=["auth"])
    monkeypatch.setattr(cli_module, "default_registry", lambda *a, **k: registry(minimum_adapter))
    _use_local_worktree(monkeypatch, minimum_root)
    monkeypatch.chdir(minimum_root)
    minimum = CliRunner().invoke(
        app, ["run", "--path", "subscription", "fix", "--goal", "minimum-fix", "--tier", "trivial"]
    )
    assert minimum.exit_code == 0, minimum.output
    minimum_manifest = _latest_manifest(minimum_root)
    assert minimum_manifest.tier is Tier.STANDARD
    assert minimum_manifest.minimum_tier is Tier.STANDARD
    assert minimum_manifest.active_profiles == ["auth"]


def test_external_plan_is_imported_hashed_reviewed_and_not_regenerated(tmp_path, monkeypatch):
    root = tmp_path / "external"
    root.mkdir()
    repo(root)
    source = tmp_path / "plan.md"
    source.write_text(PLAN)
    adapter = ScriptedAdapter(tier="standard")
    monkeypatch.setattr(cli_module, "default_registry", lambda *a, **k: registry(adapter))
    _use_local_worktree(monkeypatch, root)
    monkeypatch.chdir(root)
    result = CliRunner().invoke(
        app,
        [
            "run",
            "--path",
            "subscription",
            "add a flag",
            "--goal",
            "external-plan",
            "--plan",
            str(source),
        ],
    )
    assert result.exit_code == 0, result.output
    manifest = _latest_manifest(root)
    assert manifest.plan_origin == "external"
    assert manifest.plan_sha256 == hashlib.sha256(source.read_bytes()).hexdigest()
    assert manifest.approved_plan_version == "plan-v1.md"
    assert "planner" not in adapter.seen
    assert "plan_reviewer" in adapter.seen
    assert (
        root / ".ai" / "runs" / manifest.run_id / "planning" / "approved-plan.md"
    ).read_text() == PLAN
    run_store = RunStore(root, manifest.run_id)
    approved = run_store.root / "planning" / "approved-plan.md"
    with pytest.raises(PlanOverwriteError):
        run_store.approve_plan(run_store.root / "planning" / "plan-v1.md")
    assert approved.read_text() == PLAN


def test_global_config_supplies_the_worktree_root_and_role_bindings(tmp_path, monkeypatch):
    global_path = tmp_path / "config.yaml"
    global_path.write_text(
        "worktree_root: "
        + str(tmp_path / "elsewhere")
        + "\nroles:\n  planner:\n    adapter: claude\n    model: opus\n"
    )
    monkeypatch.setattr(cli_module, "GLOBAL_CONFIG_PATH", global_path)
    loaded = cli_module._global_config()
    assert loaded.worktree_root == str(tmp_path / "elsewhere")
    assert loaded.roles["planner"].adapter == "claude"


def test_missing_global_config_falls_back_to_defaults(tmp_path, monkeypatch):
    monkeypatch.setattr(cli_module, "GLOBAL_CONFIG_PATH", tmp_path / "absent.yaml")
    assert cli_module._global_config().worktree_root == "~/.dev-orchestration/worktrees"


def test_criteria_are_taken_from_the_command_line_when_supplied(tmp_path, monkeypatch):
    root = tmp_path / "criteria"
    root.mkdir()
    repo(root)
    monkeypatch.setattr(cli_module, "default_registry", lambda *a, **k: registry(ScriptedAdapter()))
    _use_local_worktree(monkeypatch, root)
    monkeypatch.chdir(root)
    result = CliRunner().invoke(
        app,
        [
            "run",
            "--path",
            "subscription",
            "add a flag",
            "--goal",
            "cli-criteria",
            "--criterion",
            "the flag exists",
            "--criterion",
            "tests cover it",
        ],
    )
    assert result.exit_code == 0, result.output
    assert _latest_manifest(root).acceptance_criteria == ["the flag exists", "tests cover it"]
    assert _latest_manifest(root).acceptance_criteria_source == "explicit"


def test_criteria_fall_back_to_the_request_and_say_so(tmp_path, monkeypatch):
    root = tmp_path / "fallback"
    root.mkdir()
    repo(root)
    monkeypatch.setattr(cli_module, "default_registry", lambda *a, **k: registry(ScriptedAdapter()))
    _use_local_worktree(monkeypatch, root)
    monkeypatch.chdir(root)
    result = CliRunner().invoke(
        app, ["run", "--path", "subscription", "add a flag", "--goal", "fallback-criteria"]
    )
    assert result.exit_code == 0, result.output
    manifest = _latest_manifest(root)
    assert manifest.acceptance_criteria == ["add a flag"]
    assert manifest.acceptance_criteria_source == "request_fallback"
    assert "--criterion" in result.output


def _dead_run(root, cause, retry_of=None, with_plan=True):
    dead = store(root, "20260829-101500_standard_dead", RunState.ESCALATED)
    dead.update_manifest(
        terminal_cause=cause,
        retry_of=retry_of,
        goal_id="test-retry-goal",
        goal_attempt=1,
        request_text="add a flag",
        acceptance_criteria=["flag exists"],
        config_layers=[{"scope": {"include": ["src/"], "exclude": []}}],
    )
    dead.append_event({"event": "run_cleanup_complete", "branch": None})
    if with_plan:
        (dead.root / "planning").mkdir(exist_ok=True)
        plan = dead.root / "planning" / "approved-plan.md"
        plan.write_text(PLAN)
        dead.update_manifest(plan_sha256=hashlib.sha256(plan.read_bytes()).hexdigest())
    return dead


def test_retry_reuses_the_approved_plan_of_an_implementation_stage_death(tmp_path, monkeypatch):
    root = tmp_path / "retry"
    root.mkdir()
    repo(root)
    _dead_run(root, "implementation_review_exhausted")
    subprocess.run(["git", "-C", str(root), "add", "-A"], check=True)
    subprocess.run(["git", "-C", str(root), "commit", "-qm", "audit trail"], check=True)
    adapter = ScriptedAdapter(tier="standard")
    monkeypatch.setattr(cli_module, "default_registry", lambda *a, **k: registry(adapter))
    _use_local_worktree(monkeypatch, root)
    monkeypatch.chdir(root)
    result = CliRunner().invoke(
        app, ["retry", "--path", "subscription", "20260829-101500_standard_dead"]
    )
    assert result.exit_code == 0, result.output
    manifest = _latest_manifest(root)
    assert manifest.retry_of == "20260829-101500_standard_dead"
    assert manifest.goal_id == "test-retry-goal"
    assert manifest.goal_attempt == 2
    assert manifest.plan_origin == "external"
    assert manifest.acceptance_criteria == ["flag exists"]
    assert "planner" not in adapter.seen and "plan_reviewer" in adapter.seen


def test_retry_reimplements_after_worker_no_changes(tmp_path, monkeypatch):
    root, adapter = _retry_fixture(tmp_path, monkeypatch, None, cause="worker_no_changes")

    result = CliRunner().invoke(
        app, ["retry", "--path", "subscription", "20260829-101500_standard_dead"]
    )

    assert result.exit_code == 0, result.output
    manifest = _latest_manifest(root)
    assert manifest.retry_of == "20260829-101500_standard_dead"
    assert manifest.goal_attempt == 2
    assert "implementation_worker" in adapter.seen
    events = (root / ".ai" / "runs" / manifest.run_id / "events.jsonl").read_text()
    assert "change_continued" not in events


def test_retry_continues_saved_patch_after_remediation_no_progress(tmp_path, monkeypatch):
    source_root = tmp_path / "patch-source"
    source_root.mkdir()
    repo(source_root)
    patch = _saved_change(source_root)
    import shutil

    shutil.rmtree(source_root)
    root, adapter = _retry_fixture(tmp_path, monkeypatch, patch, cause="remediation_no_progress")

    result = CliRunner().invoke(
        app, ["retry", "--path", "subscription", "20260829-101500_standard_dead"]
    )

    assert result.exit_code == 0, result.output
    manifest = _latest_manifest(root)
    assert manifest.retry_of == "20260829-101500_standard_dead"
    assert manifest.goal_attempt == 2
    assert "implementation_worker" not in adapter.seen
    events = (root / ".ai" / "runs" / manifest.run_id / "events.jsonl").read_text()
    assert "change_continued" in events
    assert (Path(manifest.git.worktree) / "src" / "app.py").read_text() == "x = 3\n"


@pytest.mark.parametrize(
    "cause,retry_of,fragment",
    [
        ("plan_review_exhausted", None, "plan itself must change"),
        ("other", None, "plan itself must change"),
        ("implementation_review_exhausted", "earlier", "already a retry"),
    ],
)
def test_retry_refuses_when_the_plan_is_suspect(tmp_path, monkeypatch, cause, retry_of, fragment):
    root = repo(tmp_path)
    _dead_run(root, cause, retry_of)
    monkeypatch.chdir(root)
    result = CliRunner().invoke(
        app, ["retry", "--path", "subscription", "20260829-101500_standard_dead"]
    )
    assert result.exit_code == 1
    assert fragment in result.output


def test_retry_refuses_trivial_validation_failure_with_fresh_run_guidance(tmp_path, monkeypatch):
    root = tmp_path / "trivial"
    root.mkdir()
    repo(root)
    _dead_run(root, "validation_failed", with_plan=False)
    subprocess.run(["git", "-C", str(root), "add", "-A"], check=True)
    subprocess.run(["git", "-C", str(root), "commit", "-qm", "audit trail"], check=True)
    adapter = ScriptedAdapter()
    monkeypatch.setattr(cli_module, "default_registry", lambda *a, **k: registry(adapter))
    _use_local_worktree(monkeypatch, root)
    monkeypatch.chdir(root)

    result = CliRunner().invoke(
        app, ["retry", "--path", "subscription", "20260829-101500_standard_dead"]
    )

    assert result.exit_code == 1
    assert "fresh `dev-orch run` is required" in result.output
    assert adapter.seen == []


def _saved_change(root, content="x = 3\n"):
    """Make a real patch of a change to src/app.py, then revert the checkout."""
    from dev_orchestration.git.repo import GitRepo

    target = root / "src" / "app.py"
    target.write_text(content)
    (root / "src" / "new.py").write_text("y = 1\n")
    patch = GitRepo(root).change_patch("HEAD")
    subprocess.run(["git", "-C", str(root), "checkout", "--", "src/app.py"], check=True)
    (root / "src" / "new.py").unlink()
    return patch


def _retry_fixture(tmp_path, monkeypatch, patch_text, cause="implementation_review_exhausted"):
    root = tmp_path / "continue"
    root.mkdir()
    repo(root)
    dead = _dead_run(root, cause)
    if patch_text is not None:
        if isinstance(patch_text, bytes):
            dead.write_bytes_artifact("execution/final-change.patch", patch_text)
        else:
            dead.write_text_artifact("execution/final-change.patch", patch_text)
    subprocess.run(["git", "-C", str(root), "add", "-A"], check=True)
    subprocess.run(["git", "-C", str(root), "commit", "-qm", "audit trail"], check=True)
    adapter = ScriptedAdapter(tier="standard")
    monkeypatch.setattr(cli_module, "default_registry", lambda *a, **k: registry(adapter))
    _use_local_worktree(monkeypatch, root)
    monkeypatch.chdir(root)
    return root, adapter


def test_retry_review_escalation_requires_and_records_resolution_reason(tmp_path, monkeypatch):
    root, adapter = _retry_fixture(
        tmp_path, monkeypatch, None, cause="implementation_review_escalated"
    )
    command = CliRunner()
    refused = command.invoke(
        app, ["retry", "--path", "subscription", "20260829-101500_standard_dead"]
    )
    assert refused.exit_code == 1
    assert "--review-escalation-reason" in refused.output
    accepted = command.invoke(
        app,
        [
            "retry",
            "--path",
            "subscription",
            "20260829-101500_standard_dead",
            "--review-escalation-reason",
            "reviewer concern was resolved",
        ],
    )
    assert accepted.exit_code == 0, accepted.output
    manifest = _latest_manifest(root)
    events = (root / ".ai" / "runs" / manifest.run_id / "events.jsonl").read_text()
    assert "reviewer concern was resolved" in events
    assert "implementation_worker" in adapter.seen


def test_retry_refuses_tampered_approved_plan_before_provider_call(tmp_path, monkeypatch):
    root, adapter = _retry_fixture(tmp_path, monkeypatch, None)
    plan = root / ".ai/runs/20260829-101500_standard_dead/planning/approved-plan.md"
    plan.write_text("tampered plan")
    result = CliRunner().invoke(
        app, ["retry", "--path", "subscription", "20260829-101500_standard_dead"]
    )
    assert result.exit_code == 1
    assert "approved plan hash is missing or changed" in result.output
    assert adapter.seen == []


def test_retry_refuses_changed_scope_before_provider_call(tmp_path, monkeypatch):
    root, adapter = _retry_fixture(tmp_path, monkeypatch, None)
    config_path = root / ".ai/project.yaml"
    config_path.write_text(
        'schema_version: "1.0"\nproject:\n  name: demo\n  class: internal_utility\n'
        'scope:\n  include: ["src/", "docs/"]\n  exclude: []\n'
    )
    result = CliRunner().invoke(
        app, ["retry", "--path", "subscription", "20260829-101500_standard_dead"]
    )
    assert result.exit_code == 1
    assert "scope is missing or changed" in result.output
    assert adapter.seen == []


def test_retry_continues_the_saved_change_without_reimplementing(tmp_path, monkeypatch):
    root = tmp_path / "src_repo"
    root.mkdir()
    repo(root)
    patch = _saved_change(root)
    import shutil

    shutil.rmtree(root)
    root, adapter = _retry_fixture(tmp_path, monkeypatch, patch)
    result = CliRunner().invoke(
        app, ["retry", "--path", "subscription", "20260829-101500_standard_dead"]
    )
    assert result.exit_code == 0, result.output
    manifest = _latest_manifest(root)
    assert "implementation_worker" not in adapter.seen
    events = (root / ".ai" / "runs" / manifest.run_id / "events.jsonl").read_text()
    assert "change_continued" in events
    worktree = Path(manifest.git.worktree)
    assert (worktree / "src" / "app.py").read_text() == "x = 3\n"
    assert (worktree / "src" / "new.py").read_text() == "y = 1\n"


def test_retry_continues_binary_and_executable_changes_from_the_archive(tmp_path, monkeypatch):
    from dev_orchestration.git.repo import GitRepo

    source_root = tmp_path / "binary-source"
    source_root.mkdir()
    repo(source_root)
    (source_root / "src" / "payload.bin").write_bytes(b"\x00\x01\xff")
    executable = source_root / "src" / "tool.sh"
    executable.write_text("#!/bin/sh\nexit 0\n")
    executable.chmod(0o755)
    patch = GitRepo(source_root).change_patch_bytes("HEAD")
    import shutil

    shutil.rmtree(source_root)
    root, adapter = _retry_fixture(tmp_path, monkeypatch, patch)

    result = CliRunner().invoke(
        app, ["retry", "--path", "subscription", "20260829-101500_standard_dead"]
    )

    assert result.exit_code == 0, result.output
    manifest = _latest_manifest(root)
    worktree = Path(manifest.git.worktree)
    assert (worktree / "src" / "payload.bin").read_bytes() == b"\x00\x01\xff"
    assert (worktree / "src" / "tool.sh").stat().st_mode & 0o111
    assert "implementation_worker" not in adapter.seen


def test_retry_fresh_reimplements_even_when_a_change_was_saved(tmp_path, monkeypatch):
    root = tmp_path / "src_repo"
    root.mkdir()
    repo(root)
    patch = _saved_change(root)
    import shutil

    shutil.rmtree(root)
    root, adapter = _retry_fixture(tmp_path, monkeypatch, patch)
    result = CliRunner().invoke(
        app, ["retry", "--path", "subscription", "20260829-101500_standard_dead", "--fresh"]
    )
    assert result.exit_code == 0, result.output
    assert "implementation_worker" in adapter.seen
    worker_request = next(item for item in adapter.requests if item.role == "implementation_worker")
    assert "Historical evidence from source run" in worker_request.context.render()
    assert "Evidence unavailable" in worker_request.context.render()


def test_retry_escalates_when_the_saved_change_no_longer_applies(tmp_path, monkeypatch):
    bad = (
        "diff --git a/src/app.py b/src/app.py\n--- a/src/app.py\n+++ b/src/app.py\n"
        "@@ -1 +1 @@\n-not the current line\n+x = 3\n"
    )
    root, adapter = _retry_fixture(tmp_path, monkeypatch, bad)
    source_patch = root / ".ai/runs/20260829-101500_standard_dead/execution/final-change.patch"
    source_bytes = source_patch.read_bytes()
    result = CliRunner().invoke(
        app, ["retry", "--path", "subscription", "20260829-101500_standard_dead"]
    )
    assert result.exit_code == 1
    assert "no longer applies" in result.output
    assert "retry --fresh" in result.output
    assert "implementation_worker" not in adapter.seen
    assert source_patch.read_bytes() == source_bytes


def test_unproductive_death_saves_the_change_as_a_patch(tmp_path):
    from dev_orchestration.domain.run import GitBlock
    from dev_orchestration.workflow.engine import Engine
    from dev_orchestration.workflow.runner import CHANGE_PATCH_ARTIFACT, _save_change_patch

    root = repo(tmp_path)
    base = subprocess.run(
        ["git", "-C", str(root), "rev-parse", "HEAD"], capture_output=True, text=True, check=True
    ).stdout.strip()
    (root / "src" / "app.py").write_text("x = 9\n")
    (root / "src" / "added.py").write_text("z = 1\n")
    runs = tmp_path / "runs"
    runs.mkdir()
    run_store = store(runs, "20260829-101500_standard_dead", RunState.ESCALATED)
    run_store.update_manifest(
        terminal_cause="implementation_review_exhausted", git=GitBlock(base_commit=base)
    )
    _save_change_patch(Engine(run_store), root)
    saved = (run_store.root / CHANGE_PATCH_ARTIFACT).read_text()
    assert "+x = 9" in saved and "added.py" in saved


def _failed_verification_source(
    tmp_path,
    monkeypatch,
    *,
    seed_patch=None,
    criteria=None,
    validation_command=None,
    validation_file=None,
    dependency_discovery=False,
):
    from dev_orchestration.domain.enums import Outcome
    from dev_orchestration.git.repo import GitRepo
    from dev_orchestration.workflow import runner as runner_module

    root = tmp_path / "restart-source"
    root.mkdir()
    repo(root)
    if dependency_discovery:
        (root / "docs").mkdir()
        (root / "docs" / "epic.md").write_text("Initial epic evidence.\n")
        config_path = root / ".ai" / "project.yaml"
        config_path.write_text(
            config_path.read_text()
            + "context:\n  dependency_discovery: true\n  persistent: []\n"
            + "  on_demand:\n    specifications: docs/epic.md\n"
        )
        subprocess.run(["git", "-C", str(root), "add", ".ai/project.yaml"], check=True)
        subprocess.run(
            ["git", "-C", str(root), "commit", "-qm", "enable dependency discovery"], check=True
        )
    if validation_command is not None:
        config_path = root / ".ai" / "project.yaml"
        config_path.write_text(
            config_path.read_text()
            + f'validation:\n  unit:\n    command: "{validation_command}"\n    required_for: [standard]\n'
        )
        subprocess.run(["git", "-C", str(root), "add", ".ai/project.yaml"], check=True)
        subprocess.run(["git", "-C", str(root), "commit", "-qm", "add validation"], check=True)
    if validation_file is not None:
        config_path = root / ".ai" / "project.yaml"
        config_path.write_text(
            config_path.read_text() + f'validation_files: ["{validation_file}"]\n'
        )
        (root / validation_file).parent.mkdir(parents=True, exist_ok=True)
        (root / validation_file).write_bytes(b"recorded validation input")
        subprocess.run(["git", "-C", str(root), "add", ".ai/project.yaml"], check=True)
        subprocess.run(
            ["git", "-C", str(root), "commit", "-qm", "declare validation input"], check=True
        )
    ignored = ".ai/runs/\n"
    if dependency_discovery:
        ignored += "docs/epic.md\n"
    ignored += f"{validation_file}\n" if validation_file else ""
    (root / ".gitignore").write_text(ignored)
    subprocess.run(["git", "-C", str(root), "add", ".gitignore"], check=True)
    subprocess.run(["git", "-C", str(root), "commit", "-qm", "ignore run artifacts"], check=True)
    adapter = ScriptedAdapter(tier="standard")
    config = cli_module._project_config(GitRepo(root))
    original_verify = runner_module.verify
    calls = 0

    def fail_first_verification(*args, **kwargs):
        nonlocal calls
        result = original_verify(*args, **kwargs)
        calls += 1
        if calls == 1:
            return result.model_copy(update={"outcome": Outcome.CHANGES_REQUIRED})
        return result

    monkeypatch.setattr(runner_module, "verify", fail_first_verification)
    outcome = runner_execute_run(
        GitRepo(root),
        config,
        registry(adapter, dependency_discovery=dependency_discovery),
        "add a flag",
        tmp_path / "worktrees",
        criteria or ["flag exists"],
        goal_id="test-restart-goal",
        seed_patch=seed_patch,
    )
    assert outcome.final_state is RunState.FAILED
    return root, outcome.run_id, adapter


def _restart_cli(monkeypatch, tmp_path, adapter, *, dependency_discovery=False):
    from dev_orchestration.config.models import GlobalConfig

    monkeypatch.setattr(
        cli_module,
        "default_registry",
        lambda *a, **k: registry(adapter, dependency_discovery=dependency_discovery),
    )
    monkeypatch.setattr(
        cli_module,
        "_global_config",
        lambda *a, **k: GlobalConfig(worktree_root=str(tmp_path / "worktrees")),
    )


def _commit_file(root, relative, content, message):
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content)
    subprocess.run(["git", "-C", str(root), "add", relative], check=True)
    subprocess.run(["git", "-C", str(root), "commit", "-qm", message], check=True)


def test_restart_cause_other_rechecks_saved_code_without_replanning(tmp_path, monkeypatch):
    root, source_id, adapter = _failed_verification_source(tmp_path, monkeypatch)
    source_manifest = RunStore(root, source_id).read_manifest()
    archived_patch = (RunStore(root, source_id).root / "execution/final-change.patch").read_bytes()
    assert not Path(source_manifest.git.worktree).exists()
    adapter.seen.clear()
    _restart_cli(monkeypatch, tmp_path, adapter)
    monkeypatch.chdir(root)

    result = CliRunner().invoke(
        app,
        [
            "restart",
            "--path",
            "subscription",
            source_id,
            "--reason",
            "the diff is ready for certification",
        ],
    )

    assert result.exit_code == 0, result.output
    child = _latest_manifest(root)
    assert child.linked_source_run == source_id
    assert child.goal_id == source_manifest.goal_id
    assert child.goal_attempt == 2
    assert child.restart_mode == "check_only"
    assert child.restart_from == "validation"
    assert "planner" not in adapter.seen and "implementation_worker" not in adapter.seen
    assert adapter.seen == ["implementation_reviewer", "verifier"]
    assert (
        RunStore(root, source_id).root / "execution/final-change.patch"
    ).read_bytes() == archived_patch
    assert RunStore(root, source_id).read_manifest().status is RunState.FAILED


def test_restart_patch_accepts_a_checklist_file_asserted_absent(tmp_path, monkeypatch):
    criteria = ["`test ! -e src/connector-job-execution.test.ts` passes"]
    root, source_id, adapter = _failed_verification_source(tmp_path, monkeypatch, criteria=criteria)
    patch_file = tmp_path / "replacement.patch"
    patch_file.write_bytes(
        (RunStore(root, source_id).root / "execution/final-change.patch").read_bytes()
    )
    _restart_cli(monkeypatch, tmp_path, adapter)
    monkeypatch.chdir(root)
    adapter.seen.clear()

    result = CliRunner().invoke(
        app,
        [
            "restart",
            "--path",
            "subscription",
            source_id,
            "--patch",
            str(patch_file),
            "--reason",
            "recheck the replacement patch",
        ],
    )

    assert result.exit_code == 0, result.output
    child = _latest_manifest(root)
    assert child.status is RunState.COMPLETE_LOCAL
    assert child.validation_repairs_reserved == 0
    assert adapter.seen == ["implementation_reviewer", "verifier"]
    contract = json.loads(
        (RunStore(root, child.run_id).root / "planning/acceptance-contract.json").read_text()
    )
    assert contract["checklist"] == criteria


def test_restart_rebases_patch_after_unrelated_docs_commit_and_records_bases(tmp_path, monkeypatch):
    root, source_id, adapter = _failed_verification_source(tmp_path, monkeypatch)
    source_base = RunStore(root, source_id).read_manifest().git.base_commit
    _commit_file(root, "docs/notes.md", "unrelated note\n", "docs: add unrelated note")
    destination_base = subprocess.run(
        ["git", "-C", str(root), "rev-parse", "HEAD"], check=True, capture_output=True, text=True
    ).stdout.strip()
    _restart_cli(monkeypatch, tmp_path, adapter)
    monkeypatch.chdir(root)
    adapter.seen.clear()

    result = CliRunner().invoke(
        app, ["restart", "--path", "subscription", source_id, "--reason", "validate on new base"]
    )

    assert result.exit_code == 0, result.output
    child = _latest_manifest(root)
    assert child.git.base_commit == destination_base
    assert child.restart_source_base_commit == source_base
    assert child.restart_destination_base_commit == destination_base
    assert child.restart_from == "validation"
    assert adapter.seen == ["implementation_reviewer", "verifier"]
    events = (RunStore(root, child.run_id).root / "events.jsonl").read_text()
    assert f'"source_base_commit": "{source_base}"' in events
    assert f'"destination_base_commit": "{destination_base}"' in events


def test_restart_refuses_base_overlap_and_changed_base_shortcuts(tmp_path, monkeypatch):
    root, source_id, adapter = _failed_verification_source(tmp_path, monkeypatch)
    _commit_file(root, "src/app.py", "x = 9\n", "change implementation path")
    _restart_cli(monkeypatch, tmp_path, adapter)
    monkeypatch.chdir(root)

    result = CliRunner().invoke(
        app, ["restart", "--path", "subscription", source_id, "--reason", "try overlap"]
    )

    assert result.exit_code == 1
    assert "paths touched by the saved patch" in result.output
    assert len(list((root / ".ai" / "runs").glob("*/manifest.json"))) == 1


def test_restart_refuses_patch_conflict_with_destination_file_directory_change(
    tmp_path, monkeypatch
):
    from dev_orchestration.git.repo import GitRepo

    root, source_id, adapter = _failed_verification_source(tmp_path, monkeypatch)
    source_base = RunStore(root, source_id).read_manifest().git.base_commit
    patch_tree = tmp_path / "patch-tree"
    git = GitRepo(root)
    git.run_git("worktree", "add", "--quiet", "--detach", str(patch_tree), source_base)
    (patch_tree / "src" / "newdir").mkdir()
    (patch_tree / "src" / "newdir" / "module.py").write_text("VALUE = 1\n")
    patch_file = tmp_path / "directory.patch"
    patch_file.write_bytes(GitRepo(patch_tree).change_patch_bytes(source_base))
    git.run_git("worktree", "remove", "--force", str(patch_tree))
    _commit_file(root, "src/newdir", "this path is a file\n", "add blocking path")
    _restart_cli(monkeypatch, tmp_path, adapter)
    monkeypatch.chdir(root)

    result = CliRunner().invoke(
        app,
        [
            "restart",
            "--path",
            "subscription",
            source_id,
            "--patch",
            str(patch_file),
            "--reason",
            "test destination patch conflict",
        ],
    )

    assert result.exit_code == 1
    assert "does not apply cleanly to the current base" in result.output
    assert len(list((root / ".ai" / "runs").glob("*/manifest.json"))) == 1


def test_restart_detects_overlap_with_new_side_of_base_rename(tmp_path, monkeypatch):
    from dev_orchestration.git.repo import GitRepo

    root, source_id, adapter = _failed_verification_source(tmp_path, monkeypatch)
    source_base = RunStore(root, source_id).read_manifest().git.base_commit
    patch_tree = tmp_path / "patch-tree"
    git = GitRepo(root)
    git.run_git("worktree", "add", "--quiet", "--detach", str(patch_tree), source_base)
    (patch_tree / "src" / "renamed.py").write_text("VALUE = 1\n")
    patch_file = tmp_path / "renamed-path.patch"
    patch_file.write_bytes(GitRepo(patch_tree).change_patch_bytes(source_base))
    git.run_git("worktree", "remove", "--force", str(patch_tree))
    (root / "src" / "app.py").rename(root / "src" / "renamed.py")
    subprocess.run(["git", "-C", str(root), "add", "-A"], check=True)
    subprocess.run(
        ["git", "-C", str(root), "commit", "-qm", "rename implementation path"], check=True
    )
    _restart_cli(monkeypatch, tmp_path, adapter)
    monkeypatch.chdir(root)

    result = CliRunner().invoke(
        app,
        [
            "restart",
            "--path",
            "subscription",
            source_id,
            "--patch",
            str(patch_file),
            "--reason",
            "test renamed path overlap",
        ],
    )

    assert result.exit_code == 1
    assert "paths touched by the saved patch" in result.output
    assert "src/renamed.py" in result.output
    assert len(list((root / ".ai" / "runs").glob("*/manifest.json"))) == 1


@pytest.mark.parametrize("shortcut", ["review", "verification"])
def test_changed_base_refuses_review_and_verification_shortcuts(tmp_path, monkeypatch, shortcut):
    root, source_id, adapter = _failed_verification_source(tmp_path, monkeypatch)
    _commit_file(root, "docs/notes.md", "unrelated note\n", "docs: add unrelated note")
    _restart_cli(monkeypatch, tmp_path, adapter)
    monkeypatch.chdir(root)
    adapter.seen.clear()

    result = CliRunner().invoke(
        app,
        [
            "restart",
            "--path",
            "subscription",
            source_id,
            "--from",
            shortcut,
            "--reason",
            "try old evidence",
        ],
    )

    assert result.exit_code == 1
    assert "base changed" in result.output
    assert adapter.seen == []
    assert len(list((root / ".ai" / "runs").glob("*/manifest.json"))) == 1


def test_restart_refuses_a_diverged_base(tmp_path, monkeypatch):
    root, source_id, adapter = _failed_verification_source(tmp_path, monkeypatch)
    source_base = RunStore(root, source_id).read_manifest().git.base_commit
    parent = subprocess.run(
        ["git", "-C", str(root), "rev-parse", f"{source_base}^"],
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()
    subprocess.run(["git", "-C", str(root), "checkout", "-q", "--detach", parent], check=True)
    _commit_file(root, "docs/other.md", "separate history\n", "docs: diverged history")
    _restart_cli(monkeypatch, tmp_path, adapter)
    monkeypatch.chdir(root)

    result = CliRunner().invoke(
        app, ["restart", "--path", "subscription", source_id, "--reason", "try divergence"]
    )

    assert result.exit_code == 1
    assert "base diverged" in result.output
    assert len(list((root / ".ai" / "runs").glob("*/manifest.json"))) == 1


def test_changed_base_requires_fresh_validation_even_when_old_validation_passed(
    tmp_path, monkeypatch
):
    root, source_id, adapter = _failed_verification_source(tmp_path, monkeypatch)
    _commit_file(root, "src/library.py", "VALUE = (\n", "library: add syntax error")
    _fail_restart_validation(monkeypatch)
    _restart_cli(monkeypatch, tmp_path, adapter)
    monkeypatch.chdir(root)
    adapter.seen.clear()

    result = CliRunner().invoke(
        app, ["restart", "--path", "subscription", source_id, "--reason", "validate changed base"]
    )

    assert result.exit_code == 1
    child = _latest_manifest(root)
    assert child.terminal_cause == "restart_validation_failed"
    assert not list(
        (RunStore(root, child.run_id).root / "review").glob("implementation-review-*.json")
    )
    assert adapter.seen == []


@pytest.mark.parametrize("relative", [".ai/project.yaml", ".ai/context.md"])
def test_restart_refuses_changed_policy_or_context(tmp_path, monkeypatch, relative):
    root, source_id, adapter = _failed_verification_source(tmp_path, monkeypatch)
    if relative == ".ai/project.yaml":
        content = (root / relative).read_text() + "\n# changed policy input\n"
    else:
        content = "new persistent context\n"
    _commit_file(root, relative, content, "change restart input")
    _restart_cli(monkeypatch, tmp_path, adapter)
    monkeypatch.chdir(root)

    result = CliRunner().invoke(
        app, ["restart", "--path", "subscription", source_id, "--reason", "try changed inputs"]
    )

    assert result.exit_code == 1
    assert any(
        message in result.output
        for message in ("configuration changed", "declared context changed", "saved request")
    )
    assert len(list((root / ".ai" / "runs").glob("*/manifest.json"))) == 1


def test_restart_verification_shortcut_requires_and_reuses_exact_evidence(tmp_path, monkeypatch):
    root, source_id, adapter = _failed_verification_source(tmp_path, monkeypatch)
    _restart_cli(monkeypatch, tmp_path, adapter)
    monkeypatch.chdir(root)
    adapter.seen.clear()

    result = CliRunner().invoke(
        app,
        [
            "restart",
            "--path",
            "subscription",
            source_id,
            "--from",
            "verification",
            "--reason",
            "recheck acceptance",
        ],
    )

    assert result.exit_code == 0, result.output
    assert adapter.seen == ["verifier"]
    child = _latest_manifest(root)
    assert child.restart_from == "verification"


def test_dependency_restart_reuses_review_only_when_fresh_evidence_matches(tmp_path, monkeypatch):
    root, source_id, adapter = _failed_verification_source(
        tmp_path, monkeypatch, dependency_discovery=True
    )
    _restart_cli(monkeypatch, tmp_path, adapter, dependency_discovery=True)
    monkeypatch.chdir(root)
    adapter.seen.clear()

    result = CliRunner().invoke(
        app,
        [
            "restart",
            "--path",
            "subscription",
            source_id,
            "--from",
            "verification",
            "--reason",
            "recheck acceptance",
        ],
    )

    assert result.exit_code == 0, result.output
    assert adapter.seen == ["dependency_analyst", "verifier"]


def test_changed_ignored_dependency_evidence_requires_fresh_review(tmp_path, monkeypatch):
    root, source_id, adapter = _failed_verification_source(
        tmp_path, monkeypatch, dependency_discovery=True
    )
    (root / "docs" / "epic.md").write_text("Changed epic evidence.\n")
    adapter.fail_verification = True
    adapter.dependency_conflict = True
    _restart_cli(monkeypatch, tmp_path, adapter, dependency_discovery=True)
    monkeypatch.chdir(root)
    adapter.seen.clear()

    result = CliRunner().invoke(
        app,
        [
            "restart",
            "--path",
            "subscription",
            source_id,
            "--from",
            "verification",
            "--reason",
            "recheck acceptance",
        ],
    )

    assert result.exit_code == 1, result.output
    assert adapter.seen == ["dependency_analyst", "implementation_reviewer", "verifier"]
    child = _latest_manifest(root)
    assert child.status is RunState.FAILED
    events = (RunStore(root, child.run_id).root / "events.jsonl").read_text()
    assert '"event": "restart_review_required"' in events
    assert '"event": "restart_evidence_reused"' in events


def test_restart_review_shortcut_runs_only_review_and_verification(tmp_path, monkeypatch):
    root, source_id, adapter = _failed_verification_source(tmp_path, monkeypatch)
    _restart_cli(monkeypatch, tmp_path, adapter)
    monkeypatch.chdir(root)
    adapter.seen.clear()

    result = CliRunner().invoke(
        app,
        [
            "restart",
            "--path",
            "subscription",
            source_id,
            "--from",
            "review",
            "--reason",
            "review this diff",
        ],
    )

    assert result.exit_code == 0, result.output
    assert adapter.seen == ["implementation_reviewer", "verifier"]
    assert (
        "restart_evidence_reused"
        in (root / ".ai" / "runs" / _latest_manifest(root).run_id / "events.jsonl").read_text()
    )


def test_restart_imports_an_explicit_patch_against_the_saved_base(tmp_path, monkeypatch):
    root, source_id, adapter = _failed_verification_source(tmp_path, monkeypatch)
    patch_file = tmp_path / "replacement.patch"
    patch_file.write_bytes(
        (RunStore(root, source_id).root / "execution/final-change.patch").read_bytes()
    )
    _restart_cli(monkeypatch, tmp_path, adapter)
    monkeypatch.chdir(root)
    adapter.seen.clear()

    result = CliRunner().invoke(
        app,
        [
            "restart",
            "--path",
            "subscription",
            source_id,
            "--patch",
            str(patch_file),
            "--reason",
            "use the reviewed patch",
        ],
    )

    assert result.exit_code == 0, result.output
    child = _latest_manifest(root)
    assert (Path(child.git.worktree) / "src" / "app.py").read_text() == "x = 2\n"
    assert "planner" not in adapter.seen and "implementation_worker" not in adapter.seen


def test_status_reports_restart_stages_and_shortcut_blockers(tmp_path, monkeypatch):
    root, source_id, adapter = _failed_verification_source(tmp_path, monkeypatch)
    _restart_cli(monkeypatch, tmp_path, adapter)
    monkeypatch.chdir(root)

    result = CliRunner().invoke(app, ["status", source_id])

    assert result.exit_code == 0, result.output
    assert "Restart: eligible --from validation|review|verification|remediation" in result.output


def test_restart_help_explains_reason_is_audit_text():
    result = CliRunner().invoke(app, ["restart", "--path", "subscription", "--help"])

    assert result.exit_code == 0
    assert "audit" in result.output.lower()
    assert "repair" in result.output.lower()


@pytest.mark.parametrize("use_replacement_patch", [False, True])
def test_remediation_restart_with_clean_review_and_failed_verifier_does_not_run_worker(
    tmp_path, monkeypatch, use_replacement_patch
):
    root, source_id, adapter = _failed_verification_source(tmp_path, monkeypatch)
    source = RunStore(root, source_id)
    patch_file = source.root / "execution/final-change.patch"
    if use_replacement_patch:
        replacement = tmp_path / "replacement.patch"
        replacement.write_bytes(patch_file.read_bytes())
    _restart_cli(monkeypatch, tmp_path, adapter)
    monkeypatch.chdir(root)
    original_run = adapter.run

    def reject_verifier(request):
        result = original_run(request)
        if request.role == "verifier":
            result.output["outcome"] = "CHANGES_REQUIRED"
            result.output["verdicts"][0]["verdict"] = "FAIL"
        return result

    adapter.run = reject_verifier
    adapter.seen.clear()
    args = [
        "restart",
        "--path",
        "subscription",
        source_id,
        "--from",
        "remediation",
        "--reason",
        "repair is conditional",
    ]
    if use_replacement_patch:
        args.extend(["--patch", str(replacement)])

    result = CliRunner().invoke(app, args)

    assert result.exit_code == 1
    assert adapter.seen == ["implementation_reviewer", "verifier"]
    assert _latest_manifest(root).terminal_cause == "restart_verification_failed"


def test_interrupted_restart_resumes_with_check_only_mode(tmp_path, monkeypatch):
    from dev_orchestration.adapters.base import AgentTimeoutError

    root, source_id, adapter = _failed_verification_source(tmp_path, monkeypatch)
    _restart_cli(monkeypatch, tmp_path, adapter)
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
    adapter.seen.clear()
    first = CliRunner().invoke(
        app,
        [
            "restart",
            "--path",
            "subscription",
            source_id,
            "--reason",
            "resume this review if interrupted",
        ],
    )
    assert first.exit_code == 1, first.output
    paused = _latest_manifest(root)
    assert paused.status is RunState.PAUSED_INTERRUPTED
    assert paused.restart_mode == "check_only"
    adapter.seen.clear()

    resumed = CliRunner().invoke(app, ["resume", "--path", "subscription", paused.run_id])

    assert resumed.exit_code == 0, resumed.output
    complete = _latest_manifest(root)
    assert complete.status is RunState.COMPLETE_LOCAL
    assert complete.restart_mode == "check_only"
    assert adapter.seen == ["implementation_reviewer", "verifier"]


def test_remediation_restart_uses_fresh_review_and_bounded_worker_path(tmp_path, monkeypatch):
    root, source_id, adapter = _failed_verification_source(tmp_path, monkeypatch)
    _restart_cli(monkeypatch, tmp_path, adapter)
    monkeypatch.chdir(root)
    original_run = adapter.run
    findings_pending = True

    def find_once(request):
        nonlocal findings_pending
        if (
            request.role == "implementation_worker"
            and Category.BLOCKING_FINDINGS in request.context.labels()
        ):
            adapter.seen.append(request.role)
            (request.cwd / "src" / "app.py").write_text("x = 3\n")
            now = datetime.now(UTC)
            return AgentResult("fake", None, 0, "fixed the reviewed issue", now, now)
        if request.role == "implementation_reviewer" and findings_pending:
            findings_pending = False
            adapter.seen.append(request.role)
            now = datetime.now(UTC)
            return AgentResult(
                "fake",
                None,
                0,
                {
                    "outcome": "CHANGES_REQUIRED",
                    "findings": [
                        {
                            "id": "F901",
                            "severity": "blocking",
                            "summary": "restart remediation fixture finding",
                            "evidence_required": "fresh reviewer pass",
                        }
                    ],
                },
                now,
                now,
            )
        return original_run(request)

    adapter.run = find_once
    adapter.seen.clear()

    result = CliRunner().invoke(
        app,
        [
            "restart",
            "--path",
            "subscription",
            source_id,
            "--from",
            "remediation",
            "--reason",
            "address fresh findings",
        ],
    )

    assert result.exit_code == 0, result.output
    child = _latest_manifest(root)
    assert child.restart_mode == "remediate"
    assert child.restart_from == "remediation"
    assert adapter.seen == [
        "implementation_reviewer",
        "implementation_worker",
        "implementation_reviewer",
        "verifier",
    ]


def _fail_restart_validation(monkeypatch, *, passes_after_repair=False):
    from dev_orchestration.workflow import recovery as recovery_module
    from dev_orchestration.workflow.validation import ValidationOutcome

    calls = 0

    def validate(_commands, _tier, cwd):
        nonlocal calls
        calls += 1
        passed = passes_after_repair and calls > 1
        return [
            ValidationOutcome(
                name="unit",
                command="check app",
                exit_code=0 if passed else 1,
                passed=passed,
                stdout_tail="",
                stderr_tail="",
            )
        ]

    monkeypatch.setattr(recovery_module, "run_validations", validate)


def _restart_with_validation_failure(root, source_id, adapter, monkeypatch, tmp_path):
    from dev_orchestration.adapters.base import AgentResult

    _restart_cli(monkeypatch, tmp_path, adapter)
    monkeypatch.chdir(root)
    original_run = adapter.run
    worker_calls = 0

    def restart_worker(request):
        nonlocal worker_calls
        if request.role == "implementation_worker":
            worker_calls += 1
            adapter.seen.append(request.role)
            (request.cwd / "src" / "app.py").write_text("x = 3\n")
            if getattr(adapter, "interrupt_repair", False) and worker_calls == 1:
                from dev_orchestration.adapters.base import AgentTimeoutError

                raise AgentTimeoutError(request.role, 1, "fake")
            now = datetime.now(UTC)
            return AgentResult("fake", None, 0, "done", now, now)
        return original_run(request)

    adapter.run = restart_worker
    adapter.seen.clear()
    result = CliRunner().invoke(
        app,
        [
            "restart",
            "--path",
            "subscription",
            source_id,
            "--from",
            "remediation",
            "--reason",
            "repair validation",
        ],
    )
    return result, worker_calls


def test_validation_restart_allows_only_existing_gate_command_changes(tmp_path, monkeypatch):
    root, source_id, adapter = _failed_verification_source(
        tmp_path, monkeypatch, validation_command="true"
    )
    config_path = root / ".ai" / "project.yaml"

    config_path.write_text(
        config_path.read_text().replace('command: "true"', 'command: "true && true"')
    )
    subprocess.run(["git", "-C", str(root), "add", ".ai/project.yaml"], check=True)
    subprocess.run(
        ["git", "-C", str(root), "commit", "-qm", "adjust validation command"], check=True
    )
    _restart_cli(monkeypatch, tmp_path, adapter)
    monkeypatch.chdir(root)
    review_restart = CliRunner().invoke(
        app,
        [
            "restart",
            "--path",
            "subscription",
            source_id,
            "--from",
            "review",
            "--reason",
            "review this diff",
        ],
    )
    assert review_restart.exit_code != 0
    assert "project configuration changed" in review_restart.output

    status = CliRunner().invoke(app, ["status", source_id])
    assert status.exit_code == 0, status.output
    assert "Restart: eligible --from validation;" in status.output
    assert "validation|review" not in status.output

    result = CliRunner().invoke(
        app,
        [
            "restart",
            "--path",
            "subscription",
            source_id,
            "--from",
            "validation",
            "--reason",
            "rerun gate",
        ],
    )
    assert result.exit_code == 0, result.output
    child = _latest_manifest(root)
    assert child.status is RunState.COMPLETE_LOCAL
    events = (root / ".ai" / "runs" / child.run_id / "events.jsonl").read_text()
    assert '"event": "validation_commands_changed"' in events


@pytest.mark.parametrize("missing", [False, True])
def test_reliability_restart_inputs_refuse_changed_declared_file_before_child(
    tmp_path, monkeypatch, missing
):
    root, source_id, adapter = _failed_verification_source(
        tmp_path, monkeypatch, validation_file="ops/template.bin"
    )
    if missing:
        (root / "ops" / "template.bin").unlink()
    else:
        (root / "ops" / "template.bin").write_bytes(b"changed validation input")
    _restart_cli(monkeypatch, tmp_path, adapter)
    monkeypatch.chdir(root)

    result = CliRunner().invoke(
        app, ["restart", "--path", "subscription", source_id, "--reason", "recheck inputs"]
    )

    assert result.exit_code == 1
    assert "restore the recorded bytes for recovery" in result.output
    assert "start a fresh run" in result.output
    assert len(list((root / ".ai" / "runs").glob("*/manifest.json"))) == 1


def test_reliability_restart_inputs_allow_command_change_with_same_file(tmp_path, monkeypatch):
    root, source_id, adapter = _failed_verification_source(
        tmp_path,
        monkeypatch,
        validation_command="true",
        validation_file="ops/template.bin",
    )
    config_path = root / ".ai" / "project.yaml"
    config_path.write_text(
        config_path.read_text().replace('command: "true"', 'command: "true && true"')
    )
    subprocess.run(["git", "-C", str(root), "add", ".ai/project.yaml"], check=True)
    subprocess.run(
        ["git", "-C", str(root), "commit", "-qm", "adjust validation command"], check=True
    )
    _restart_cli(monkeypatch, tmp_path, adapter)
    monkeypatch.chdir(root)

    result = CliRunner().invoke(
        app, ["restart", "--path", "subscription", source_id, "--reason", "rerun changed gate"]
    )

    assert result.exit_code == 0, result.output
    child = _latest_manifest(root)
    assert child.status is RunState.COMPLETE_LOCAL
    assert (
        child.validation_input_hashes
        == RunStore(root, source_id).read_manifest().validation_input_hashes
    )
    evidence = RunStore(root, child.run_id).root / "execution/validation-v1.json"
    assert evidence.is_file()


def test_restart_status_refuses_legacy_run_without_saved_configuration(tmp_path, monkeypatch):
    root, source_id, adapter = _failed_verification_source(tmp_path, monkeypatch)
    RunStore(root, source_id).update_manifest(config_layers=[])
    _restart_cli(monkeypatch, tmp_path, adapter)
    monkeypatch.chdir(root)

    result = CliRunner().invoke(app, ["status", source_id])

    assert result.exit_code == 0, result.output
    assert "Restart: unavailable: source run has no saved project configuration" in result.output


def test_validation_restart_command_change_validator_rejects_other_config_edits():
    from dev_orchestration.config.models import ProjectConfig
    from dev_orchestration.workflow.restart import _validation_command_changes

    original = ProjectConfig.model_validate(
        {
            "project": {"name": "demo", "class": "internal_utility"},
            "validation": {"unit": {"command": "true", "required_for": ["standard"]}},
        }
    )
    changed_command = original.model_copy(
        update={
            "validation": {
                "unit": original.validation["unit"].model_copy(update={"command": "true && true"})
            }
        }
    )
    assert _validation_command_changes(original.model_dump(mode="json"), changed_command) == {
        "unit": {"from": "true", "to": "true && true"}
    }
    changed_tier = original.model_copy(
        update={
            "validation": {
                "unit": original.validation["unit"].model_copy(
                    update={"required_for": [Tier.TRIVIAL]}
                )
            }
        }
    )
    assert _validation_command_changes(original.model_dump(mode="json"), changed_tier) is None
    changed_file = original.model_copy(update={"validation_files": ["fixture.bin"]})
    assert _validation_command_changes(original.model_dump(mode="json"), changed_file) is None
    changed_scope = original.model_copy(
        update={"scope": original.scope.model_copy(update={"include": ["docs/"]})}
    )
    assert _validation_command_changes(original.model_dump(mode="json"), changed_scope) is None


def test_reliability_saved_inputs_restart_accepts_omitted_empty_default(tmp_path, monkeypatch):
    root, source_id, adapter = _failed_verification_source(tmp_path, monkeypatch)
    config_path = root / ".ai" / "project.yaml"
    config_path.write_text(config_path.read_text() + "validation_files: []\n")
    _commit_file(
        root,
        ".ai/project.yaml",
        config_path.read_text(),
        "record empty validation files default",
    )
    _restart_cli(monkeypatch, tmp_path, adapter)
    monkeypatch.chdir(root)

    result = CliRunner().invoke(
        app,
        [
            "restart",
            "--path",
            "subscription",
            source_id,
            "--from",
            "validation",
            "--reason",
            "rerun validation",
        ],
    )

    assert result.exit_code == 0, result.output
    assert _latest_manifest(root).status is RunState.COMPLETE_LOCAL


def test_remediation_restart_repairs_failed_validation_before_fresh_review(tmp_path, monkeypatch):
    root, source_id, adapter = _failed_verification_source(tmp_path, monkeypatch)
    _fail_restart_validation(monkeypatch, passes_after_repair=True)

    result, worker_calls = _restart_with_validation_failure(
        root, source_id, adapter, monkeypatch, tmp_path
    )

    assert result.exit_code == 0, result.output
    child = _latest_manifest(root)
    assert child.status is RunState.COMPLETE_LOCAL
    assert child.validation_repairs_reserved == 1
    assert worker_calls == 1
    assert adapter.seen == [
        "implementation_worker",
        "implementation_reviewer",
        "verifier",
    ]


def test_check_only_restart_does_not_repair_failed_validation(tmp_path, monkeypatch):
    root, source_id, adapter = _failed_verification_source(tmp_path, monkeypatch)
    _fail_restart_validation(monkeypatch)
    _restart_cli(monkeypatch, tmp_path, adapter)
    monkeypatch.chdir(root)
    adapter.seen.clear()

    result = CliRunner().invoke(
        app, ["restart", "--path", "subscription", source_id, "--reason", "check saved code"]
    )

    assert result.exit_code == 1
    child = _latest_manifest(root)
    assert child.restart_mode == "check_only"
    assert child.terminal_cause == "restart_validation_failed"
    assert child.validation_repairs_reserved == 0
    assert adapter.seen == []


def test_remediation_restart_stops_after_ineffective_validation_repair(tmp_path, monkeypatch):
    root, source_id, adapter = _failed_verification_source(tmp_path, monkeypatch)
    _fail_restart_validation(monkeypatch)

    result, worker_calls = _restart_with_validation_failure(
        root, source_id, adapter, monkeypatch, tmp_path
    )

    assert result.exit_code == 1
    child = _latest_manifest(root)
    assert child.status is RunState.FAILED
    assert child.terminal_cause == "validation_failed"
    assert child.validation_repairs_reserved == 1
    assert worker_calls == 1
    assert adapter.seen == ["implementation_worker"]


def test_restart_stops_before_validation_when_a_gate_program_is_missing(tmp_path, monkeypatch):
    root, source_id, adapter = _failed_verification_source(
        tmp_path, monkeypatch, validation_command="true"
    )
    config_path = root / ".ai" / "project.yaml"
    config_path.write_text(
        config_path.read_text().replace('command: "true"', 'command: ".venv/bin/tool"')
    )
    subprocess.run(["git", "-C", str(root), "add", ".ai/project.yaml"], check=True)
    subprocess.run(
        ["git", "-C", str(root), "commit", "-qm", "point the gate at a missing tool"], check=True
    )
    _restart_cli(monkeypatch, tmp_path, adapter)
    monkeypatch.chdir(root)
    adapter.seen.clear()

    result = CliRunner().invoke(
        app,
        [
            "restart",
            "--path",
            "subscription",
            source_id,
            "--from",
            "validation",
            "--reason",
            "rerun the gate",
        ],
    )

    assert result.exit_code == 1
    child = _latest_manifest(root)
    assert child.status is RunState.FAILED
    assert child.terminal_cause == "environment"
    assert adapter.seen == []


def test_interrupted_remediation_validation_repair_resumes_reserved_attempt(tmp_path, monkeypatch):
    root, source_id, adapter = _failed_verification_source(tmp_path, monkeypatch)
    _fail_restart_validation(monkeypatch, passes_after_repair=True)
    adapter.interrupt_repair = True

    first, first_worker_calls = _restart_with_validation_failure(
        root, source_id, adapter, monkeypatch, tmp_path
    )

    assert first.exit_code == 1
    paused = _latest_manifest(root)
    assert paused.status is RunState.PAUSED_INTERRUPTED
    assert paused.validation_repairs_reserved == 1
    assert first_worker_calls == 1
    adapter.interrupt_repair = False
    adapter.seen.clear()

    resumed = CliRunner().invoke(app, ["resume", "--path", "subscription", paused.run_id])

    assert resumed.exit_code == 0, resumed.output
    complete = _latest_manifest(root)
    assert complete.status is RunState.COMPLETE_LOCAL
    assert complete.validation_repairs_reserved == 1
    assert adapter.seen == ["implementation_worker", "implementation_reviewer", "verifier"]
    assert (RunStore(root, complete.run_id).root / "execution/validation-repair-v1.json").is_file()


def test_restart_rejects_a_review_shortcut_after_the_diff_changes(tmp_path, monkeypatch):
    root, source_id, adapter = _failed_verification_source(tmp_path, monkeypatch)
    source_store = RunStore(root, source_id)
    changed_patch = tmp_path / "changed.patch"
    changed_patch.write_bytes(
        (source_store.root / "execution/final-change.patch")
        .read_bytes()
        .replace(b"+x = 2", b"+x = 3")
    )
    _restart_cli(monkeypatch, tmp_path, adapter)
    monkeypatch.chdir(root)
    adapter.seen.clear()

    result = CliRunner().invoke(
        app,
        [
            "restart",
            "--path",
            "subscription",
            source_id,
            "--from",
            "verification",
            "--patch",
            str(changed_patch),
            "--reason",
            "recheck changed code",
        ],
    )

    assert result.exit_code == 1
    assert "use --from validation" in result.output
    assert adapter.seen == []
    assert len(list((root / ".ai" / "runs").glob("*/manifest.json"))) == 1

    rechecked = CliRunner().invoke(
        app,
        [
            "restart",
            "--path",
            "subscription",
            source_id,
            "--from",
            "validation",
            "--patch",
            str(changed_patch),
            "--reason",
            "validate the corrected diff",
        ],
    )

    assert rechecked.exit_code == 0, rechecked.output
    child = _latest_manifest(root)
    assert (Path(child.git.worktree) / "src" / "app.py").read_text() == "x = 3\n"
    assert "planner" not in adapter.seen and "implementation_worker" not in adapter.seen


def test_restart_import_preserves_binary_and_executable_changes(tmp_path, monkeypatch):
    from dev_orchestration.git.repo import GitRepo

    root, source_id, adapter = _failed_verification_source(tmp_path, monkeypatch)
    source_manifest = RunStore(root, source_id).read_manifest()
    patch_source = tmp_path / "patch-source"
    git = GitRepo(root)
    git.run_git(
        "worktree", "add", "--quiet", "--detach", str(patch_source), source_manifest.git.base_commit
    )
    source_tree = GitRepo(patch_source)
    source_tree.apply_patch_bytes(
        (RunStore(root, source_id).root / "execution/final-change.patch").read_bytes()
    )
    binary = patch_source / "src" / "payload.bin"
    binary.write_bytes(b"\x00\x01\xff")
    executable = patch_source / "src" / "tool.sh"
    executable.write_text("#!/bin/sh\nexit 0\n")
    executable.chmod(0o755)
    patch_file = tmp_path / "binary-and-mode.patch"
    patch_file.write_bytes(source_tree.change_patch_bytes(source_manifest.git.base_commit))
    git.run_git("worktree", "remove", "--force", str(patch_source))
    _restart_cli(monkeypatch, tmp_path, adapter)
    monkeypatch.chdir(root)

    result = CliRunner().invoke(
        app,
        [
            "restart",
            "--path",
            "subscription",
            source_id,
            "--patch",
            str(patch_file),
            "--reason",
            "certify corrected implementation",
        ],
    )

    assert result.exit_code == 0, result.output
    child = _latest_manifest(root)
    restarted = Path(child.git.worktree)
    assert (restarted / "src" / "payload.bin").read_bytes() == b"\x00\x01\xff"
    assert (restarted / "src" / "tool.sh").stat().st_mode & 0o111


def test_restart_preserves_seed_patch_artifacts(tmp_path, monkeypatch):
    seed_patch = tmp_path / "seed.patch"
    seed_patch.write_bytes(
        b"diff --git a/src/app.py b/src/app.py\n"
        b"--- a/src/app.py\n+++ b/src/app.py\n@@ -1 +1 @@\n"
        b"-x = 1\n+x = 7\n"
    )
    root, source_id, adapter = _failed_verification_source(
        tmp_path, monkeypatch, seed_patch=seed_patch
    )
    source_store = RunStore(root, source_id)
    source_manifest = source_store.read_manifest()
    source_patch = (source_store.root / source_manifest.seed_patch_artifact).read_bytes()
    source_receipt = (source_store.root / "execution/seed-patch-receipt.json").read_bytes()
    adapter.seen.clear()
    _restart_cli(monkeypatch, tmp_path, adapter)
    monkeypatch.chdir(root)

    result = CliRunner().invoke(
        app,
        [
            "restart",
            "--path",
            "subscription",
            source_id,
            "--reason",
            "verify saved seed patch receipt",
        ],
    )

    assert result.exit_code == 0, result.output
    child = _latest_manifest(root)
    child_store = RunStore(root, child.run_id)
    assert child.seed_patch_artifact == source_manifest.seed_patch_artifact
    assert child.seed_patch_sha256 == source_manifest.seed_patch_sha256
    assert (child_store.root / child.seed_patch_artifact).read_bytes() == source_patch
    assert (child_store.root / "execution/seed-patch-receipt.json").read_bytes() == source_receipt
