"""Typer entry point. Commands register here; logic lives in modules."""

import hashlib
import json
import os
import shlex
import subprocess
import sys
from collections.abc import Mapping
from datetime import UTC, datetime
from pathlib import Path

import typer
import yaml

from dev_orchestration import doctor as doctor_module
from dev_orchestration import release
from dev_orchestration.adapters.registry import (
    ReadOnlyRoleUnsupportedError,
    RunPath,
    RunPathError,
    SubscriptionAllowanceError,
    Vendor,
    default_registry,
    provider_label,
    subscription_roles,
)
from dev_orchestration.artifacts.goals import GoalError, GoalLedger
from dev_orchestration.artifacts.store import (
    CheckpointError,
    NoApprovedPlanError,
    RunClaimError,
    RunStore,
)
from dev_orchestration.config.models import (
    DeniedCommandError,
    GlobalConfig,
    ProjectConfig,
    RoleConfig,
)
from dev_orchestration.config.resolver import ProtectedRuleViolation
from dev_orchestration.context.assembler import ContextContractError
from dev_orchestration.domain.enums import RunState, Tier
from dev_orchestration.git.repo import (
    DirtyWorktreeError,
    EmptySnapshotError,
    GitCommandError,
    discover_repo,
)
from dev_orchestration.init_repo import (
    FileExistsRefusal,
    UncommittedContractFileError,
    gsd_planning_warning,
    initialize_repo,
)
from dev_orchestration.review_branch import recorded_fence, render, review_run
from dev_orchestration.roles.loader import MissingTemplateError
from dev_orchestration.scope import ScopeFence
from dev_orchestration.workflow.bootstrap import BootstrapIntegrityError
from dev_orchestration.workflow.cloud import (
    CloudDelivery,
    link_cloud_session,
)
from dev_orchestration.workflow.engine import Engine, IllegalTransitionError
from dev_orchestration.workflow.invoke import AgentInvocationError, SchemaEscalation
from dev_orchestration.workflow.legacy import LegacyRecoveryError
from dev_orchestration.workflow.recovery import (
    ResumeRefused,
    approve_run,
    resume_blocker,
    resume_due,
    resume_run,
)
from dev_orchestration.workflow.reporting import (
    describe_status,
    list_runs,
    read_events,
    read_finding_summaries,
    render_token_usage,
    summarize_epics,
    summarize_token_usage,
)
from dev_orchestration.workflow.restart import restart_run, restart_status
from dev_orchestration.workflow.runner import cleanup_worktree_if_unproductive, execute_run
from dev_orchestration.workflow.scheduler import (
    SchedulerError,
    SchedulerQueue,
    adopt_login_shell_path,
    disable_launchd,
    enable_launchd,
)
from dev_orchestration.workflow.scope_check import ScopeViolation
from dev_orchestration.workflow.stages import RemediationExhausted
from dev_orchestration.workflow.tiers import TierDowngradeError, UnsupportedTierError

# Errors that represent a refusal or a bad input rather than a bug. The user
# needs the message, not a traceback: every one of these already explains what
# happened and what to do about it, and a stack trace only buries that.
EXPECTED_ERRORS = (
    UncommittedContractFileError,
    FileExistsRefusal,
    GitCommandError,
    DeniedCommandError,
    DirtyWorktreeError,
    EmptySnapshotError,
    UnsupportedTierError,
    TierDowngradeError,
    ProtectedRuleViolation,
    BootstrapIntegrityError,
    ScopeViolation,
    RemediationExhausted,
    SchemaEscalation,
    AgentInvocationError,
    ContextContractError,
    IllegalTransitionError,
    NoApprovedPlanError,
    MissingTemplateError,
    ReadOnlyRoleUnsupportedError,
    CheckpointError,
    RunClaimError,
    GoalError,
    ResumeRefused,
    LegacyRecoveryError,
    SchedulerError,
    RunPathError,
)

app = typer.Typer(
    no_args_is_help=True,
    add_completion=False,
    help="Local-first orchestration for AI-assisted development.",
)
scheduler_app = typer.Typer(no_args_is_help=True, help="Manage usage-window wakeups.")
app.add_typer(scheduler_app, name="scheduler")
cloud_app = typer.Typer(no_args_is_help=True, help="Link a saved run to a provider cloud session.")
app.add_typer(cloud_app, name="cloud")


def _show_version(value: bool) -> None:
    if value:
        typer.echo(release.installed_commit())
        raise typer.Exit()


@app.callback(invoke_without_command=True)
def main(
    version: bool = typer.Option(
        False,
        "--version",
        callback=_show_version,
        is_eager=True,
        help="Show the commit this dev-orch was promoted from.",
    ),
) -> None:
    """Local-first orchestration for AI-assisted development."""


@app.command()
def promote() -> None:
    """Freeze the latest commit as the dev-orch other repos and the scheduler use."""
    try:
        commit = release.promote(release.source_checkout())
    except release.PromoteError as exc:
        typer.echo(f"promote failed: {exc}", err=True)
        raise typer.Exit(1) from exc
    typer.echo(f"dev-orch now runs commit {commit}")


@app.command()
def doctor() -> None:
    """Diagnose the local environment and repository contract."""
    typer.echo(doctor_module.render(doctor_module.run_checks(Path.cwd())))


@app.command()
def init(
    config_file: Path = typer.Option(  # noqa: B008 - Typer's option-as-default idiom
        ..., "--config", help="Prepared .ai/project.yaml"
    ),
    force: bool = typer.Option(
        False,
        "--force",
        help=(
            "Overwrite existing AGENTS.md and .ai/project.yaml. "
            ".ai/context.md is never regenerated."
        ),
    ),
) -> None:
    """Write the repository contract into the current repository.

    .ai/context.md is written once and never regenerated, even with --force:
    it holds onboarding facts that cannot be recovered by reading the repo.
    """
    try:
        repo = discover_repo(Path.cwd())
        config = ProjectConfig.model_validate(yaml.safe_load(config_file.read_text()))
        written = initialize_repo(repo.root, config, force=force)
    except EXPECTED_ERRORS as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(1) from exc
    for path in written:
        typer.echo(f"wrote {path.relative_to(repo.root)}")
    warning = gsd_planning_warning(repo.root)
    if warning:
        typer.echo(f"warning: {warning}", err=True)


class NoSuchRunError(RuntimeError):
    """The requested run id is not present in this repository."""


def _project_config(repo) -> ProjectConfig:
    path = repo.root / ".ai" / "project.yaml"
    if not path.is_file():
        raise GitCommandError(f"{path} does not exist; run `dev-orch init` first")
    return ProjectConfig.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")))


GLOBAL_CONFIG_PATH = Path.home() / ".dev-orchestration" / "config.yaml"


def _global_config(path: Path | None = None) -> GlobalConfig:
    """Load machine-level configuration, or defaults when it is absent."""
    target = path or GLOBAL_CONFIG_PATH
    if not target.is_file():
        return GlobalConfig()
    return GlobalConfig.model_validate(yaml.safe_load(target.read_text(encoding="utf-8")) or {})


PATH_HELP = (
    "Where model work runs: subscription (Claude and Codex plans), deepseek (every role on "
    "hosted DeepSeek through OpenRouter), or custom (your per-role assignments, at least one "
    "on DeepSeek). Defaults to deepseek."
)
PATH_OPTION = typer.Option(RunPath.DEEPSEEK, "--path", help=PATH_HELP, case_sensitive=False)
ALLOW_SUBSCRIPTION_HELP = (
    "Opt in to spending your Claude, Codex, or Antigravity plan allowance. Needed whenever "
    "--path would run a role on a subscription, and confirmed at a yes/no prompt that "
    "defaults to no. Without a terminal the command is refused."
)
ALLOW_SUBSCRIPTION_OPTION = typer.Option(
    False, "--allow-subscription", help=ALLOW_SUBSCRIPTION_HELP
)
OPENROUTER_KEYCHAIN_SERVICE = "OPENROUTER_API_KEY"


def _keychain_secret(service: str) -> str:
    """Read a generic password from the macOS login keychain; empty when unavailable."""
    if sys.platform != "darwin":
        return ""
    try:
        done = subprocess.run(
            ["security", "find-generic-password", "-s", service, "-w"],
            capture_output=True,
            text=True,
            check=False,
        )
    except OSError:
        return ""
    return done.stdout.strip() if done.returncode == 0 else ""


def _ensure_openrouter_key(path: RunPath | str) -> None:
    """For a path that uses DeepSeek, fill OPENROUTER_API_KEY from the keychain if unset.

    The value goes only into this process's environment; it is never printed or written.
    """
    if RunPath(path) is RunPath.SUBSCRIPTION or os.environ.get("OPENROUTER_API_KEY", "").strip():
        return
    key = _keychain_secret(OPENROUTER_KEYCHAIN_SERVICE)
    if key:
        os.environ["OPENROUTER_API_KEY"] = key


VENDOR_HELP = (
    "With --path subscription: mix (Claude and Codex, the default), or every role on one "
    "subscription (claude, codex, or antigravity) when another has run out."
)
VENDOR_OPTION = typer.Option(Vendor.MIX, "--vendor", help=VENDOR_HELP, case_sensitive=False)
SWITCH_VENDOR_HELP = (
    "Allow --vendor to differ from the vendor the run started on; only the stages still to "
    "run use the new vendor, and the switch is recorded in the run's history"
)


def _stdin_is_interactive() -> bool:
    """True when a person can answer a prompt; false for pipes, scripts, and agents."""
    return sys.stdin.isatty()


def _confirmed_at_the_terminal(question: str) -> bool:
    """Ask one yes/no question and read the answer; only an explicit yes is a yes.

    Read here rather than through typer.confirm so that the default is decided in
    one place: an empty line, anything unrecognised, and end of input all refuse.
    """
    typer.echo(f"{question} [y/N] ", nl=False)
    answer = sys.stdin.readline().strip().lower()
    typer.echo()  # the typed answer is not echoed back, so close the prompt line
    return answer in {"y", "yes"}


def _require_subscription_consent(
    path: RunPath | str, roles: Mapping[str, RoleConfig], allow_subscription: bool
) -> None:
    """Refuse subscription-backed model work unless the caller opted in and confirmed.

    Called after the per-role provider table, so the operator sees exactly which
    roles would spend plan allowance. Every refusal path raises before the caller
    creates a run or calls a provider, so a refused command writes nothing.
    """
    spending = subscription_roles(path, roles)
    if not spending:
        return
    listed = ", ".join(spending)
    if not allow_subscription:
        raise SubscriptionAllowanceError(
            f"--path {RunPath(path).value} would run these roles on your subscription plans: "
            f"{listed}. Pass --allow-subscription to opt in."
        )
    typer.echo(f"--allow-subscription given; {listed} will spend plan allowance", err=True)
    if not _stdin_is_interactive():
        raise SubscriptionAllowanceError(
            "--allow-subscription needs an interactive terminal to confirm at, and stdin is "
            f"not one; refusing to run {listed} on your subscription plans."
        )
    if not _confirmed_at_the_terminal(f"Run {listed} on your subscription plans?"):
        raise SubscriptionAllowanceError("subscription work was not confirmed; nothing was run.")


def _registry(
    config: ProjectConfig,
    global_config: GlobalConfig,
    path: RunPath | str,
    vendor: Vendor | str = Vendor.MIX,
    *,
    allow_subscription: bool = False,
):
    """Build the registry for a starting or continuing run and show who does each role."""
    if Vendor(vendor) is not Vendor.MIX and RunPath(path) is not RunPath.SUBSCRIPTION:
        raise typer.BadParameter(
            f"--vendor {Vendor(vendor).value} needs --path subscription", param_hint="--vendor"
        )
    _ensure_openrouter_key(path)
    registry = default_registry(config, global_config, path=path, vendor=vendor)
    typer.echo(f"--path {registry.path} --vendor {registry.vendor}", err=True)
    for role, binding in registry.roles.items():
        typer.echo(f"  {role:24} {provider_label(binding)}", err=True)
    _require_subscription_consent(path, registry.roles, allow_subscription)
    return registry


def _saved_path(store: RunStore) -> str:
    """The path a saved run was started on; runs saved before the switch used subscription."""
    return store.read_manifest().run_path or RunPath.SUBSCRIPTION.value


def _saved_vendor(store: RunStore) -> str:
    """The vendor a saved run was started with; runs saved before --vendor used the mix."""
    return store.read_manifest().run_vendor or Vendor.MIX.value


def _report_plan_review_reuse(outcome) -> None:
    for event in read_events(outcome.store_root):
        if event.get("event") == "plan_review_reused":
            typer.echo(f"Plan review reused from {event['source_run']}.", err=True)
        elif event.get("event") == "plan_review_reuse_reason":
            typer.echo(f"Plan review will run: {event['reason']}.", err=True)


def _report_outcome(outcome) -> None:
    typer.echo(f"{outcome.run_id}: {outcome.final_state}")
    if outcome.reason:
        typer.echo(outcome.reason, err=True)
    if outcome.final_state is RunState.COMPLETE_LOCAL:
        return

    findings = read_finding_summaries(outcome.store_root)
    if findings is None:
        typer.echo("Findings: unavailable (no readable saved review summary)", err=True)
    elif findings:
        for finding_id, summary in findings:
            typer.echo(f"Finding {finding_id}: {summary}", err=True)
    else:
        typer.echo("Findings: none in the latest saved reviews", err=True)


@app.command()
def run(
    request: str = typer.Argument(..., help="What you want done"),
    goal_id: str = typer.Option(
        ..., "--goal", help="Stable task or epic ID shared by its attempts"
    ),
    plan_file: Path | None = typer.Option(  # noqa: B008
        None, "--plan", help="Import an external plan; review runs unless prior evidence matches"
    ),
    reviewed_plan_from: str | None = typer.Option(
        None, "--reviewed-plan-from", help="Run ID whose matching plan review may be reused"
    ),
    tier: str | None = typer.Option(None, "--tier", help="Override classification"),
    downgrade_reason: str | None = typer.Option(
        None,
        "--downgrade-reason",
        help="Why a --tier below the classified tier is justified; required to downgrade",
    ),
    criterion: list[str] | None = typer.Option(  # noqa: B008
        None,
        "--criterion",
        help="An acceptance criterion final verification must judge; repeat for several",
    ),
    auto_resume: bool = typer.Option(
        False, "--auto-resume", help="Resume after confirmed usage resets"
    ),
    seed_patch: Path | None = typer.Option(  # noqa: B008
        None, "--seed-patch", help="Apply a patch to the isolated worktree before implementation"
    ),
    path: RunPath = PATH_OPTION,
    vendor: Vendor = VENDOR_OPTION,
    allow_subscription: bool = ALLOW_SUBSCRIPTION_OPTION,
) -> None:
    """Execute one local run. It never pushes, merges, or deploys."""
    criteria = list(criterion or [])
    criteria_source = "explicit"
    if not criteria:
        criteria = [request]
        criteria_source = "request_fallback"
        typer.echo(
            "No --criterion given; verifying against the request text itself. "
            "Pass --criterion to state what done actually means.",
            err=True,
        )
    try:
        repo = discover_repo(Path.cwd())
        review_source = None
        if reviewed_plan_from is not None:
            if plan_file is None:
                raise ContextContractError("--reviewed-plan-from requires --plan FILE")
            review_source = RunStore(repo.root, reviewed_plan_from)
            if (
                review_source.root.resolve().parent != RunStore.runs_directory(repo.root).resolve()
                or not (review_source.root / "manifest.json").is_file()
            ):
                raise NoSuchRunError(
                    f"run {reviewed_plan_from!r} does not exist in this repository"
                )
        config = _project_config(repo)
        override = None
        if tier is not None:
            try:
                override = Tier(tier)
            except ValueError as exc:
                raise UnsupportedTierError(f"unknown or unsupported tier {tier!r}") from exc
        global_config = _global_config()
        registry = _registry(
            config, global_config, path, vendor, allow_subscription=allow_subscription
        )
        outcome = execute_run(
            repo,
            config,
            registry,
            request,
            Path(global_config.worktree_root).expanduser(),
            goal_id=goal_id,
            acceptance_criteria=criteria,
            acceptance_criteria_source=criteria_source,
            tier_override=override,
            downgrade_reason=downgrade_reason,
            external_plan=plan_file,
            reviewed_plan_from=review_source,
            auto_resume=auto_resume,
            seed_patch=seed_patch,
            manual_start=True,
        )
        _report_plan_review_reuse(outcome)
    except EXPECTED_ERRORS as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(1) from exc
    _report_outcome(outcome)
    if outcome.final_state is not RunState.COMPLETE_LOCAL:
        raise typer.Exit(1)


@app.command()
def approve(
    run_id: str = typer.Argument(..., help="Cloud run ID awaiting human approval"),
    checkout: Path | None = typer.Option(  # noqa: B008
        None, "--checkout", help="Restored cloud worktree path"
    ),
    path: RunPath = PATH_OPTION,
    vendor: Vendor = VENDOR_OPTION,
    allow_subscription: bool = ALLOW_SUBSCRIPTION_OPTION,
) -> None:
    """Approve the saved plan for a linked cloud run; resume separately in that session."""
    try:
        repo = discover_repo(Path.cwd())
        config = _project_config(repo)
        registry = _registry(
            config, _global_config(), path, vendor, allow_subscription=allow_subscription
        )
        digest = approve_run(
            repo,
            config,
            registry,
            run_id,
            restored_worktree=checkout.resolve() if checkout is not None else None,
        )
    except EXPECTED_ERRORS as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(1) from exc
    typer.echo(f"{run_id}: approved saved plan")
    checkout_arg = (
        f" --checkout {shlex.quote(str(checkout.resolve()))}" if checkout is not None else ""
    )
    # The pasted resume would be refused without the same opt-in this command needed.
    allow_arg = " --allow-subscription" if subscription_roles(path, registry.roles) else ""
    typer.echo(
        f"In the linked cloud checkout, run: dev-orch resume {run_id} --path {path.value} "
        f"--vendor {vendor.value} "
        f"--checkpoint-digest {digest}{checkout_arg}{allow_arg}"
    )


@app.command()
def resume(
    run_id: str = typer.Argument(..., help="Saved run ID"),
    adopt_worktree: bool = typer.Option(
        False, "--adopt-worktree", help="Accept inspected, in-scope partial edits after a crash"
    ),
    auto_resume: bool = typer.Option(
        False, "--auto-resume", help="Opt in to later usage-window wakeups"
    ),
    checkout: Path | None = typer.Option(  # noqa: B008
        None, "--checkout", help="Restored cloud checkout path"
    ),
    checkpoint_digest: str | None = typer.Option(
        None, "--checkpoint-digest", help="Expected SHA-256 of the saved checkpoint"
    ),
    path: RunPath = PATH_OPTION,
    vendor: Vendor = VENDOR_OPTION,
    switch_vendor: bool = typer.Option(False, "--switch-vendor", help=SWITCH_VENDOR_HELP),
    allow_subscription: bool = ALLOW_SUBSCRIPTION_OPTION,
) -> None:
    """Continue the first unfinished stage of an interrupted run."""
    try:
        repo = discover_repo(Path.cwd())
        config = _project_config(repo)
        registry = _registry(
            config, _global_config(), path, vendor, allow_subscription=allow_subscription
        )
        outcome = resume_run(
            repo,
            config,
            registry,
            run_id,
            adopt_worktree=adopt_worktree,
            auto_resume=True if auto_resume else None,
            restored_worktree=checkout.resolve() if checkout is not None else None,
            expected_checkpoint_digest=checkpoint_digest,
            switch_vendor=switch_vendor,
        )
    except EXPECTED_ERRORS as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(1) from exc
    _report_outcome(outcome)
    if outcome.final_state is not RunState.COMPLETE_LOCAL:
        raise typer.Exit(1)


@cloud_app.command("link")
def cloud_link(
    run_id: str = typer.Argument(...),
    provider: str = typer.Option(..., "--provider"),
    session_id: str = typer.Option(..., "--session-id"),
    environment_id: str = typer.Option(..., "--environment-id"),
    checkout: Path | None = typer.Option(  # noqa: B008
        None, "--checkout", help="Restored cloud worktree path"
    ),
) -> None:
    """Link an intact paused run to an existing cloud session."""
    try:
        repo = discover_repo(Path.cwd())
        saved = RunStore(repo.root, run_id)
        if (saved.root / "manifest.json").is_file() and _saved_path(saved) != "subscription":
            raise RunPathError(
                f"run {run_id} was started on --path {_saved_path(saved)}; "
                "only --path subscription runs can be linked to a cloud session"
            )
        session = link_cloud_session(
            repo,
            run_id,
            provider,
            session_id,
            environment_id,
            restored_worktree=checkout.resolve() if checkout is not None else None,
        )
    except EXPECTED_ERRORS as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(1) from exc
    typer.echo(f"{run_id}: linked {session.provider} session {session.session_id}")


@app.command()
def status(run_id: str | None = typer.Argument(None, help="Run id to inspect")) -> None:
    """Show the current stage and the next action for a run."""
    try:
        repo = discover_repo(Path.cwd())
        candidates = list_runs(repo.root)
        selected = run_id or (candidates[0][0] if candidates else None)
        if selected is None:
            raise NoSuchRunError("no runs found in this repository")
        store_root = RunStore.runs_directory(repo.root) / selected
        if not (store_root / "manifest.json").is_file():
            raise NoSuchRunError(f"run {selected!r} does not exist")

        store = RunStore(repo.root, selected)
        manifest = store.read_manifest()
        blocker = None
        if manifest.status in {RunState.PAUSED_USAGE, RunState.PAUSED_INTERRUPTED}:
            try:
                config = _project_config(repo)
                blocker = resume_blocker(
                    repo,
                    config,
                    default_registry(
                        config,
                        _global_config(),
                        path=_saved_path(store),
                        vendor=_saved_vendor(store),
                    ),
                    selected,
                )
            except EXPECTED_ERRORS as exc:
                blocker = str(exc)
        restart_info = None
        if manifest.status in {RunState.FAILED, RunState.ESCALATED}:
            try:
                config = _project_config(repo)
                restart_info = restart_status(
                    repo,
                    config,
                    default_registry(
                        config,
                        _global_config(),
                        path=_saved_path(store),
                        vendor=_saved_vendor(store),
                    ),
                    selected,
                )
            except EXPECTED_ERRORS as exc:
                restart_info = f"Restart: unavailable: {exc}"
        typer.echo(
            describe_status(
                manifest,
                read_events(store_root),
                store.latest_checkpoint(),
                blocker,
                restart_info,
                read_finding_summaries(store.root),
                store.active_provider_path.is_file(),
            )
        )
    except EXPECTED_ERRORS + (NoSuchRunError,) as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(1) from exc


@app.command("review-branch")
def review_branch(
    run_id: str = typer.Argument(..., help="Run whose change to review"),
    into: str = typer.Option("main", "--into", help="Branch the run's change would merge into"),
) -> None:
    """Show what a run changed, measured from the commit it started at.

    Read-only: it reads the run's saved starting commit and branch, calls no
    model, and moves no branch, ref, or working-tree file.
    """
    try:
        repo = discover_repo(Path.cwd())
        store_root = RunStore.runs_directory(repo.root) / run_id
        if not (store_root / "manifest.json").is_file():
            raise NoSuchRunError(f"run {run_id!r} does not exist")
        manifest = RunStore(repo.root, run_id).read_manifest()
        # The run's own record governs; the project file is read only when the
        # run predates that record.
        fence = recorded_fence(manifest) or ScopeFence.from_config(_project_config(repo).scope)
        review = review_run(repo, manifest, into=into, fence=fence)
        typer.echo(render(review))
    except EXPECTED_ERRORS + (NoSuchRunError,) as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(1) from exc
    if review.blocks:
        raise typer.Exit(1)


@app.command()
def restart(
    run_id: str = typer.Argument(..., help="Failed or escalated run to restart"),
    from_stage: str = typer.Option(
        "validation",
        "--from",
        help="Recovery stage: validation, review, verification, or remediation",
    ),
    reason: str = typer.Option(
        ...,
        "--reason",
        help=(
            "Audit note for why restart is requested; not passed as repair instructions. "
            "A remediation worker runs only after failed validation or a fresh blocking review finding."
        ),
    ),
    patch: Path | None = typer.Option(  # noqa: B008
        None, "--patch", help="Replacement patch against the saved base"
    ),
    path: RunPath = PATH_OPTION,
    vendor: Vendor = VENDOR_OPTION,
    switch_vendor: bool = typer.Option(False, "--switch-vendor", help=SWITCH_VENDOR_HELP),
    allow_subscription: bool = ALLOW_SUBSCRIPTION_OPTION,
) -> None:
    """Recheck an existing implementation in a new linked run."""
    try:
        repo = discover_repo(Path.cwd())
        config = _project_config(repo)
        global_config = _global_config()
        outcome = restart_run(
            repo,
            config,
            _registry(config, global_config, path, vendor, allow_subscription=allow_subscription),
            run_id,
            Path(global_config.worktree_root).expanduser(),
            from_stage=from_stage,
            reason=reason,
            patch_path=patch,
            switch_vendor=switch_vendor,
        )
    except EXPECTED_ERRORS + (NoSuchRunError,) as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(1) from exc
    _report_outcome(outcome)
    if outcome.final_state is not RunState.COMPLETE_LOCAL:
        raise typer.Exit(1)


_RETRYABLE_CAUSES = {
    "implementation_review_exhausted",
    "implementation_review_escalated",
    "validation_failed",
    "validation_failed_after_remediation",
    "worker_no_changes",
    "remediation_no_progress",
}


@app.command()
def retry(
    run_id: str = typer.Argument(..., help="Dead run to relaunch with its approved plan"),
    fresh: bool = typer.Option(
        False, "--fresh", help="Re-implement from scratch instead of continuing the saved change"
    ),
    review_escalation_reason: str | None = typer.Option(
        None,
        "--review-escalation-reason",
        help="Resolution explaining why the implementation review escalation can be retried",
    ),
    path: RunPath = PATH_OPTION,
    vendor: Vendor = VENDOR_OPTION,
    allow_subscription: bool = ALLOW_SUBSCRIPTION_OPTION,
) -> None:
    """Relaunch a run that died after its plan was approved, continuing its saved change."""
    try:
        repo = discover_repo(Path.cwd())
        source = RunStore(repo.root, run_id)
        if (
            source.root.resolve().parent != RunStore.runs_directory(repo.root).resolve()
            or not (source.root / "manifest.json").is_file()
        ):
            raise NoSuchRunError(f"run {run_id!r} does not exist")
        old = source.read_manifest()
        if not old.goal_id:
            raise ContextContractError(
                f"legacy run {run_id} has no goal ID; associate it with `dev-orch goal-associate` first"
            )
        if old.terminal_cause == "implementation_review_escalated":
            review_files = list((source.root / "review").glob("implementation-review-v*.json"))
            if review_files:
                latest_review = max(
                    review_files, key=lambda path: int(path.stem.rsplit("-v", 1)[1])
                )
                review = json.loads(latest_review.read_text(encoding="utf-8"))
                typer.echo("Saved implementation review findings:")
                typer.echo(json.dumps(review.get("findings", []), indent=2, sort_keys=True))
            if not review_escalation_reason or not review_escalation_reason.strip():
                raise ContextContractError(
                    "implementation review escalation requires --review-escalation-reason TEXT"
                )
        if old.terminal_cause not in _RETRYABLE_CAUSES:
            raise ContextContractError(
                f"run {run_id} ended with cause {old.terminal_cause!r}; only "
                f"{sorted(_RETRYABLE_CAUSES)} can reuse the approved plan. If the plan "
                "itself must change, a fresh `dev-orch run` is required (optionally with --plan)."
            )
        if old.retry_of is not None:
            raise ContextContractError(
                f"run {run_id} was already a retry of {old.retry_of} and failed the same "
                "way; the plan is the likelier problem. Revise it and use `dev-orch run --plan`."
            )
        plan_path = source.root / "planning" / "approved-plan.md"
        if old.status not in {
            RunState.COMPLETE_LOCAL,
            RunState.CANCELLED,
            RunState.BLOCKED,
            RunState.ESCALATED,
            RunState.FAILED,
        }:
            raise ContextContractError(f"run {run_id} is not terminal and cannot be retried")
        if not plan_path.is_file() or not old.request_text or not old.acceptance_criteria:
            raise ContextContractError(
                f"run {run_id} has no approved plan, original request, or acceptance criteria to "
                "reuse; a fresh `dev-orch run` is required"
            )
        if (
            not old.plan_sha256
            or hashlib.sha256(plan_path.read_bytes()).hexdigest() != old.plan_sha256
        ):
            raise ContextContractError(f"run {run_id} approved plan hash is missing or changed")
        head = repo.current_commit()
        if old.git.base_commit and head != old.git.base_commit:
            typer.echo(
                f"Note: the repository moved since {run_id} ({old.git.base_commit[:8]} -> "
                f"{head[:8]}); the plan will be re-reviewed against the current state.",
                err=True,
            )
        saved_patch = source.root / "execution" / "final-change.patch"
        continue_patch = saved_patch if saved_patch.is_file() and not fresh else None
        if continue_patch is None and not fresh:
            typer.echo(
                f"No saved change found for {run_id}; re-implementing from the approved plan.",
                err=True,
            )
        config = _project_config(repo)
        source_scope = old.config_layers[0].get("scope") if old.config_layers else None
        if source_scope != config.model_dump(mode="json")["scope"]:
            raise ContextContractError(
                f"run {run_id} scope is missing or changed; a fresh `dev-orch run` is required"
            )
        global_config = _global_config()
        outcome = execute_run(
            repo,
            config,
            _registry(config, global_config, path, vendor, allow_subscription=allow_subscription),
            old.request_text,
            Path(global_config.worktree_root).expanduser(),
            goal_id=old.goal_id,
            acceptance_criteria=list(old.acceptance_criteria),
            acceptance_criteria_source=old.acceptance_criteria_source,
            tier_override=old.tier_override,
            downgrade_reason=old.downgrade_reason,
            external_plan=plan_path,
            reviewed_plan_from=source,
            retry_of=run_id,
            retry_source=source,
            continue_patch=continue_patch,
            retry_resolution_reason=review_escalation_reason,
        )
        _report_plan_review_reuse(outcome)
    except EXPECTED_ERRORS + (NoSuchRunError,) as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(1) from exc
    _report_outcome(outcome)
    if outcome.final_state is not RunState.COMPLETE_LOCAL:
        raise typer.Exit(1)


@app.command()
def cancel(
    run_id: str = typer.Argument(..., help="Run id to cancel"),
    reason: str = typer.Option(
        "operator requested cancellation",
        "--reason",
        help="Why the operator is cancelling the run",
    ),
) -> None:
    """Move a non-terminal run to CANCELLED and record the operator's reason."""
    try:
        repo = discover_repo(Path.cwd())
        store = RunStore(repo.root, run_id)
        if (
            store.root.resolve().parent != RunStore.runs_directory(repo.root).resolve()
            or not (store.root / "manifest.json").is_file()
        ):
            raise NoSuchRunError(f"run {run_id!r} does not exist")
        engine = Engine(store)
        provider_stopped = store.stop_active_provider()
        with store.claim(wait_seconds=10 if provider_stopped else 0):
            outcome = engine.cancel(reason)
            schedule_error = None
            try:
                SchedulerQueue().cancel(repo.root, run_id)
            except OSError as exc:
                store.append_event({"event": "scheduler_cancel_failed", "detail": str(exc)})
                schedule_error = exc
            cleanup_worktree_if_unproductive(engine, repo)
        if schedule_error is not None:
            typer.echo(
                f"{run_id}: cancelled, but scheduled wakeup removal failed: {schedule_error}",
                err=True,
            )
            raise typer.Exit(1)
        suffix = " (active provider terminated)" if provider_stopped else ""
        typer.echo(f"{run_id}: {outcome.status}{suffix}")
    except EXPECTED_ERRORS + (NoSuchRunError,) as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(1) from exc


@app.command("goal-associate")
def goal_associate(
    run_id: str = typer.Argument(..., help="Legacy run ID"),
    goal_id: str = typer.Option(..., "--goal", help="Stable task or epic ID"),
) -> None:
    """Explicitly connect one legacy run to a goal's attempt history."""
    try:
        repo = discover_repo(Path.cwd())
        GoalLedger(repo.root).associate(run_id, goal_id)
    except EXPECTED_ERRORS as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(1) from exc
    typer.echo(f"{run_id}: associated with goal {goal_id}")


@app.command("goal-reopen")
def goal_reopen(
    goal_id: str = typer.Argument(..., help="Completed or exhausted goal ID"),
    reason: str = typer.Option(
        ..., "--reason", help="Human decision authorizing another attempt budget"
    ),
) -> None:
    """Record a human decision that reopens an exhausted goal's attempt budget."""
    try:
        repo = discover_repo(Path.cwd())
        generation = GoalLedger(repo.root).reopen(goal_id, reason)
    except EXPECTED_ERRORS as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(1) from exc
    typer.echo(f"{goal_id}: reopened as attempt generation {generation}")


@app.command("cleanup-run")
def cleanup_run(
    run_id: str = typer.Argument(..., help="Failed, escalated, or cancelled run ID"),
) -> None:
    """Finish an interrupted cleanup from its saved run and ownership records."""
    try:
        repo = discover_repo(Path.cwd())
        store = RunStore(repo.root, run_id)
        if (
            store.root.resolve().parent != RunStore.runs_directory(repo.root).resolve()
            or not (store.root / "manifest.json").is_file()
        ):
            raise NoSuchRunError(f"run {run_id!r} does not exist")
        engine = Engine(store)
        if engine.state not in {RunState.FAILED, RunState.ESCALATED, RunState.CANCELLED}:
            raise ContextContractError(f"run {run_id} is {engine.state}; cleanup is terminal-only")
        cleanup_worktree_if_unproductive(engine, repo)
        if not any(
            event.get("event") == "run_cleanup_complete" for event in read_events(store.root)
        ):
            raise ContextContractError(
                f"run {run_id} cleanup remains blocked; inspect its cleanup events and worktree"
            )
    except EXPECTED_ERRORS + (NoSuchRunError,) as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(1) from exc
    typer.echo(f"{run_id}: worktree and branch removed after archive verification")


@app.command()
def runs() -> None:
    """List local runs, newest first."""
    try:
        repo = discover_repo(Path.cwd())
        listed = list_runs(repo.root)
        if not listed:
            raise NoSuchRunError("no runs found in this repository")
        for run_id, state in listed:
            typer.echo(f"{run_id}: {state}")
    except EXPECTED_ERRORS + (NoSuchRunError,) as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(1) from exc


@scheduler_app.command("enable")
def scheduler_enable() -> None:
    """Install the current user's once-per-minute launchd wakeup."""
    try:
        path = enable_launchd()
    except SchedulerError as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(1) from exc
    typer.echo(f"scheduler enabled: {path}")


@scheduler_app.command("disable")
def scheduler_disable() -> None:
    """Stop future wakeups while retaining saved runs and due times."""
    disable_launchd()
    typer.echo("scheduler disabled")


@scheduler_app.command("tick", hidden=True)
def scheduler_tick() -> None:
    """Process due entries through the same claimed resume path as a hosted driver."""
    queue = SchedulerQueue()
    due = queue.due()
    if due:
        adopt_login_shell_path()
    for entry in due:
        repo_root = Path(entry["repository"])
        run_id = entry["run_id"]
        try:
            repo = discover_repo(repo_root)
            config = _project_config(repo)
            registry = default_registry(
                config,
                _global_config(),
                path=_saved_path(RunStore(repo.root, run_id)),
                vendor=_saved_vendor(RunStore(repo.root, run_id)),
            )
            # Unattended: nobody is here to confirm, so subscription work fails closed.
            spending = subscription_roles(registry.path, registry.roles)
            if spending:
                raise SubscriptionAllowanceError(
                    "no terminal, so subscription-backed work cannot be confirmed "
                    f"({', '.join(spending)}); resume this run by hand with "
                    "`dev-orch resume --allow-subscription`"
                )
            outcome = resume_due(repo, config, registry, run_id, scheduler_queue=queue)
            if isinstance(outcome, CloudDelivery):
                typer.echo(
                    f"{run_id}: cloud delivery {'queued' if outcome.accepted else 'rejected'}"
                )
            else:
                typer.echo(f"{run_id}: {outcome.final_state}")
                if outcome.final_state is not RunState.PAUSED_USAGE:
                    queue.cancel(repo.root, run_id)
        except RunClaimError:
            typer.echo(f"{run_id}: another wakeup owns this run")
        except EXPECTED_ERRORS as exc:
            typer.echo(f"{run_id}: automatic resume stopped: {exc}", err=True)
            store = RunStore(repo_root, run_id)
            if (store.root / "manifest.json").is_file():
                try:
                    with store.claim():
                        manifest = store.read_manifest()
                        if (
                            manifest.status is RunState.PAUSED_USAGE
                            and manifest.auto_resume
                            and manifest.pause is not None
                            and manifest.pause.next_attempt_at is not None
                            and manifest.pause.next_attempt_at > datetime.now(UTC)
                        ):
                            queue.register(repo_root, run_id, manifest.pause.next_attempt_at)
                            continue
                        if manifest.status is RunState.PAUSED_USAGE:
                            store.update_manifest(auto_resume=False)
                            store.append_event({"event": "auto_resume_stopped", "detail": str(exc)})
                        queue.cancel(repo_root, run_id)
                except RunClaimError:
                    typer.echo(f"{run_id}: another wakeup owns this run")
            else:
                queue.cancel(repo_root, run_id)


@app.command()
def record_edit(run_id: str = typer.Argument(..., help="Run with an operator-made edit")) -> None:
    """Record an out-of-band edit without storing its contents."""
    try:
        repo = discover_repo(Path.cwd())
        store = RunStore(repo.root, run_id)
        if (
            store.root.resolve().parent != RunStore.runs_directory(repo.root).resolve()
            or not (store.root / "manifest.json").is_file()
        ):
            raise NoSuchRunError(f"run {run_id!r} does not exist")
        with store.claim():
            if store.read_manifest().epic_id is None:
                raise ContextContractError("this run predates epic instrumentation")
            store.record_human_action("edit")
    except EXPECTED_ERRORS + (NoSuchRunError,) as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(1) from exc
    typer.echo("Recorded a human edit.")


@app.command()
def epic_report(as_json: bool = typer.Option(False, "--json", help="Emit counts as JSON")) -> None:
    """Count epics that completed without human intervention in this repository."""
    try:
        counts = summarize_epics(discover_repo(Path.cwd()).root)
    except EXPECTED_ERRORS + (OSError, ValueError) as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(1) from exc
    if as_json:
        typer.echo(json.dumps(counts, indent=2))
    else:
        for key, count in counts.items():
            typer.echo(f"{key.replace('_', ' ').capitalize()}  {count}")


@app.command()
def usage(
    run_id: str | None = typer.Argument(None, help="Run id; defaults to the newest run"),
    all_runs: bool = typer.Option(False, "--all", help="Aggregate every run in this repository"),
    as_json: bool = typer.Option(False, "--json", help="Emit machine-readable rows"),
) -> None:
    """Show token usage per role and model, biggest cost sink first."""
    try:
        repo = discover_repo(Path.cwd())
        candidates = [run for run, _ in list_runs(repo.root)]
        if all_runs:
            selected = candidates
        else:
            chosen = run_id or (candidates[0] if candidates else None)
            if chosen is None:
                raise NoSuchRunError("no runs found in this repository")
            if not (RunStore.runs_directory(repo.root) / chosen / "manifest.json").is_file():
                raise NoSuchRunError(f"run {chosen!r} does not exist")
            selected = [chosen]
        events = [
            event
            for run in selected
            for event in read_events(RunStore.runs_directory(repo.root) / run)
        ]
        rows = summarize_token_usage(events)
    except EXPECTED_ERRORS + (NoSuchRunError,) as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(1) from exc
    typer.echo(json.dumps(rows, indent=2) if as_json else render_token_usage(rows))
