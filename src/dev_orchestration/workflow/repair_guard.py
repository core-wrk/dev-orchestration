"""Hold a repair to the files its findings name, with one corrective retry.

A repair that edits a file it was not allowed to change used to stop the run at once. Now the
stray edits are reverted, the worker is told which files it may change, and it gets one more
call. A second violation stops the run as before. The retry keeps the scope boundary: nothing
outside the allowed files survives, and it never widens what a repair may touch.
"""

from __future__ import annotations

import os
import stat
from collections.abc import Callable
from pathlib import Path

from dev_orchestration.workflow.contract import file_digests, repair_edit_violations
from dev_orchestration.workflow.scope_check import ScopeViolation

# Above this the snapshot is skipped and a violation stops the run, as it did before the retry.
SNAPSHOT_LIMIT_BYTES = 200 * 1024 * 1024


def snapshot_files(root: Path, paths: list[str]) -> dict[str, tuple[bytes, int]] | None:
    """Content and mode of every listed regular file, or None when the total is too large."""
    snapshot: dict[str, tuple[bytes, int]] = {}
    total = 0
    for path in paths:
        target = root / path
        if target.is_symlink() or not target.is_file():
            continue
        data = target.read_bytes()
        total += len(data)
        if total > SNAPSHOT_LIMIT_BYTES:
            return None
        snapshot[path] = (data, stat.S_IMODE(target.stat().st_mode))
    return snapshot


def restore_files(root: Path, snapshot: dict[str, tuple[bytes, int]], paths: list[str]) -> None:
    """Put each path back as it was in the snapshot, or remove it if it did not exist."""
    for path in paths:
        target = root / path
        if path in snapshot:
            data, mode = snapshot[path]
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
            os.chmod(target, mode)
        elif target.is_symlink() or target.is_file():
            target.unlink()


def guard_repair(
    scope: dict | None,
    call: Callable[[], object],
    *,
    worktree: Path,
    inventory: Callable[[], list[str]],
    all_files: Callable[[], list[str]],
    run: Callable[[Callable[[], object]], object],
    correct: Callable[[list[str]], Callable[[], object]],
) -> object:
    """Run a repair worker; revert and retry once if it edits files beyond its allowance."""
    if scope is None or not scope["restricted"]:
        return run(call)
    snapshot = snapshot_files(worktree, all_files())
    before = file_digests(worktree, inventory())
    result = run(call)
    stray = repair_edit_violations(worktree, before, inventory(), scope)
    if not stray:
        return result
    if snapshot is None:
        raise ScopeViolation(
            f"{scope['gate']} repair changed files it was not allowed to change: {stray}"
        )
    restore_files(worktree, snapshot, stray)
    before = file_digests(worktree, inventory())
    result = run(correct(stray))
    stray_again = repair_edit_violations(worktree, before, inventory(), scope)
    if stray_again:
        raise ScopeViolation(
            f"{scope['gate']} repair changed files it was not allowed to change, "
            f"even after one corrective retry: {stray_again}"
        )
    return result
