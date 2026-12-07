"""What a finished run changed, measured from the commit it started at.

Measuring from ``main`` makes a branch that is merely behind look like a
branch that deleted things. Measuring from the run's recorded starting commit
shows the run's own change, and reports separately how far the target branch
has moved, which files both sides touched, and whether a merge would conflict.

Read-only. This module imports no adapter, registry, or role code, so no model
can be called from it, and it moves no branch, ref, or working-tree file.
"""

from dataclasses import dataclass, field

from dev_orchestration.config.models import Scope
from dev_orchestration.domain.run import RunManifest
from dev_orchestration.git.repo import GitCommandError, GitRepo
from dev_orchestration.scope import ScopeFence

# Written by the runner when a run reaches a terminal state. Named in the
# report whenever the branch cannot be read, so the operator still has a way
# to see the change.
SAVED_CHANGE_ARTIFACT = "execution/final-change.patch"


@dataclass(frozen=True)
class RunReview:
    """One run's change, and how it stands against the branch it would merge into."""

    run_id: str
    branch: str | None
    start: str | None
    into: str
    changed: list[str] = field(default_factory=list)
    out_of_scope: list[str] = field(default_factory=list)
    drift: int = 0
    both_sides: list[str] = field(default_factory=list)
    # Files a merge would leave conflicted. Empty can mean either a clean merge
    # or a conflict git could not name file by file; merge_conflicted tells
    # the two apart.
    conflicts: list[str] = field(default_factory=list)
    merge_conflicted: bool = False
    merge_error: str | None = None
    # Set when the branch could not be read at all; the body becomes one sentence.
    unavailable: str | None = None

    @property
    def blocks(self) -> bool:
        """True when the report itself is a verdict against shipping."""
        return bool(self.out_of_scope) or self.merge_conflicted


def recorded_fence(manifest: RunManifest) -> ScopeFence | None:
    """Return the fence the run recorded, or None when it recorded none.

    The current project file is the wrong source when it has changed since the
    run: a fence tightened since then would list files the run was allowed to
    change as violations, and a loosened one would hide a real violation.
    """
    if not manifest.config_layers:
        return None
    recorded = manifest.config_layers[0].get("scope")
    if recorded is None:
        return None
    return ScopeFence.from_config(Scope.model_validate(recorded))


def review_run(
    repo: GitRepo,
    manifest: RunManifest,
    into: str,
    fence: ScopeFence,
) -> RunReview:
    """Measure a run's change from its recorded starting commit."""
    start = manifest.git.base_commit
    branch = manifest.git.branch
    missing_branch = branch is None or not repo.branch_exists(branch)
    if start is None or missing_branch:
        return RunReview(
            run_id=manifest.run_id,
            branch=branch,
            start=start,
            into=into,
            unavailable=_unavailable_reason(branch, missing_branch),
        )
    changed = repo.changed_paths_between(start, branch)
    into_changed = repo.changed_paths_between(start, into)
    try:
        conflicted: list[str] | None = repo.merge_conflict_paths(branch, into)
        merge_error = None
    except GitCommandError as exc:
        # A merge check that could not run must not read as a clean merge, and
        # must not stop the rest of the report from printing.
        conflicted = None
        merge_error = str(exc)
    return RunReview(
        run_id=manifest.run_id,
        branch=branch,
        start=start,
        into=into,
        changed=changed,
        out_of_scope=fence.violations(changed),
        drift=repo.commits_between(start, into),
        both_sides=sorted(set(changed) & set(into_changed)),
        conflicts=conflicted or [],
        merge_conflicted=conflicted is not None,
        merge_error=merge_error,
    )


def render(review: RunReview) -> str:
    """Render one review as plain-language lines."""
    lines = [_header(review)]
    if review.unavailable:
        lines.append(review.unavailable)
        return "\n".join(lines)
    lines.append(_listed("Changed by the run", review.changed))
    lines.append(_listed("Outside the scope fence", review.out_of_scope))
    lines.append(_drift(review))
    lines.append(_listed("Changed on both sides", review.both_sides))
    lines.append(_merge(review))
    return "\n".join(lines)


def _header(review: RunReview) -> str:
    header = f"Run {review.run_id}"
    if review.branch:
        header += f" on branch {review.branch}"
    if review.start:
        header += f" from {review.start}"
    return header


def _listed(title: str, paths: list[str]) -> str:
    if not paths:
        return f"{title}: none"
    return f"{title} ({len(paths)}):\n" + "\n".join(f"  {path}" for path in paths)


def _drift(review: RunReview) -> str:
    if review.drift == 0:
        return f"{review.into} has not moved since the starting commit"
    commits = "commit" if review.drift == 1 else "commits"
    return f"{review.into} is {review.drift} {commits} ahead of the starting commit"


def _merge(review: RunReview) -> str:
    if review.merge_error is not None:
        return f"Merge with {review.into}: not checked ({review.merge_error})"
    if not review.merge_conflicted:
        return f"Merge with {review.into}: clean"
    if review.conflicts:
        return f"Merge with {review.into}: CONFLICT in {', '.join(review.conflicts)}"
    return f"Merge with {review.into}: CONFLICT"


def _unavailable_reason(branch: str | None, missing_branch: bool) -> str:
    if branch is None:
        reason = "The run recorded no branch, so its change cannot be read."
    elif missing_branch:
        reason = f"The run branch {branch} no longer exists, so its change cannot be read."
    else:
        reason = "The run recorded no starting commit, so its change cannot be measured."
    return f"{reason} The run's saved change is {SAVED_CHANGE_ARTIFACT}."
