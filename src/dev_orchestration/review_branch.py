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
from dev_orchestration.git.repo import FileDeletions, GitCommandError, GitRepo
from dev_orchestration.scope import ScopeFence

# Written by the runner when a run reaches a terminal state. Named in the
# report whenever the branch cannot be read, so the operator still has a way
# to see the change.
SAVED_CHANGE_ARTIFACT = "execution/final-change.patch"

# Deleted lines are shown for every tracked Markdown file and everything under
# the repository's top-level roles/ directory: the places where a rule an agent
# follows is written down. At most this many deleted lines are printed per
# file; the count always covers all of them.
DELETED_LINES_SHOWN_PER_FILE = 20
_DELETED_LINE_WIDTH = 160


@dataclass(frozen=True)
class DeletedFromFile:
    """One document or role file that lost lines, with the first few of them."""

    path: str
    old_path: str | None
    count: int
    shown: list[str]


def in_deletion_scope(path: str) -> bool:
    """True for a Markdown file anywhere, or any file under the top-level roles/."""
    return path.lower().endswith(".md") or path.startswith("roles/")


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
    # Lines taken out of documents and role files, from the starting commit to
    # the run's final commit.
    deletions: list[DeletedFromFile] = field(default_factory=list)
    deletions_error: str | None = None
    # Set when the branch could not be read at all; the body becomes one sentence.
    unavailable: str | None = None

    @property
    def blocks(self) -> bool:
        """True when the report itself is a verdict against shipping."""
        return bool(self.out_of_scope) or self.merge_conflicted

    @property
    def incomplete_reasons(self) -> list[str]:
        """Why this report cannot be relied on as a whole. Empty means complete."""
        reasons = []
        if self.unavailable:
            reasons.append("the run's branch could not be read")
        if self.merge_error is not None:
            reasons.append("the merge check did not run")
        if self.deletions_error is not None:
            reasons.append("the deleted-line check did not run")
        return reasons

    @property
    def complete(self) -> bool:
        """True only when every check in the report ran.

        Separate from ``blocks`` on purpose: a check that could not run is not
        a clean result, and ``blocks`` leaves the command's exit code alone.
        """
        return not self.incomplete_reasons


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
    deletions, deletions_error = _deleted_from_documents(
        repo, start, manifest.git.final_commit or branch
    )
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
        deletions=deletions,
        deletions_error=deletions_error,
    )


def _deleted_from_documents(
    repo: GitRepo, start: str, tip: str
) -> tuple[list[DeletedFromFile], str | None]:
    """Collect the lines removed from documents and role files, or say why not."""
    try:
        found: list[DeletedFromFile] = []
        for entry in repo.deleted_line_counts(start, tip):
            if not (in_deletion_scope(entry.path) or _old_path_in_scope(entry)):
                continue
            paths = [entry.path] if entry.old_path is None else [entry.old_path, entry.path]
            text = repo.deleted_lines(start, tip, paths)[:DELETED_LINES_SHOWN_PER_FILE]
            found.append(
                DeletedFromFile(
                    path=entry.path, old_path=entry.old_path, count=entry.count, shown=text
                )
            )
    except (GitCommandError, ValueError, IndexError) as exc:
        # A check that could not run must not read as "nothing was deleted".
        return [], str(exc)
    return sorted(found, key=lambda item: item.path), None


def _old_path_in_scope(entry: FileDeletions) -> bool:
    return entry.old_path is not None and in_deletion_scope(entry.old_path)


def render(review: RunReview) -> str:
    """Render one review as plain-language lines."""
    lines = [_header(review)]
    if review.unavailable:
        lines.append(review.unavailable)
    else:
        lines.append(_listed("Changed by the run", review.changed))
        lines.append(_listed("Outside the scope fence", review.out_of_scope))
        lines.append(_drift(review))
        lines.append(_listed("Changed on both sides", review.both_sides))
        lines.append(_merge(review))
        lines.append(_deletions(review))
    if not review.complete:
        lines.append(f"Report incomplete: {'; '.join(review.incomplete_reasons)}.")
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


def _deletions(review: RunReview) -> str:
    title = "Lines deleted from documents and role files"
    if review.deletions_error is not None:
        return f"{title}: not checked ({review.deletions_error})"
    if not review.deletions:
        return f"{title}: none"
    total = sum(item.count for item in review.deletions)
    files = "file" if len(review.deletions) == 1 else "files"
    lines = [f"{title} ({total} in {len(review.deletions)} {files}):"]
    for item in review.deletions:
        name = item.path if item.old_path is None else f"{item.path} (was {item.old_path})"
        lines.append(f"  {name}: {item.count} deleted")
        lines.extend(f"    - {_clip(text)}" for text in item.shown)
        if item.count > len(item.shown):
            lines.append(f"    ... and {item.count - len(item.shown)} more")
    return "\n".join(lines)


def _clip(text: str) -> str:
    if len(text) <= _DELETED_LINE_WIDTH:
        return text
    return text[:_DELETED_LINE_WIDTH] + "..."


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
