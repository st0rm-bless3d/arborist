"""The ``arborist scan`` command."""

from __future__ import annotations

import json
import time
from typing import List

from .discovery import scan_repos
from .model import Worktree
from .units import format_age, format_bytes


def _iso(epoch: Optional[float]) -> Optional[str]:
    if epoch is None:
        return None
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(epoch))


def worktree_to_dict(wt: Worktree) -> dict:
    return {
        "path": wt.path,
        "repo": wt.repo,
        "repo_name": wt.repo_name,
        "branch": wt.branch,
        "detached": wt.detached,
        "head": wt.head,
        "size_bytes": wt.size_bytes,
        "ignored_bytes": wt.ignored_bytes,
        "last_activity": _iso(wt.last_activity),
        "last_activity_epoch": wt.last_activity,
        "ahead": wt.ahead,
        "behind": wt.behind,
        "upstream": wt.upstream,
        "merged": wt.merged,
        "locked": wt.locked,
        "lock_reason": wt.lock_reason,
        "lock_pid_state": wt.lock_pid_state,
        "prunable": wt.prunable,
        "busy": wt.busy,
        "has_uncommitted": wt.has_uncommitted,
        "has_untracked_or_ignored": wt.has_untracked_or_ignored,
        "has_unpushed": wt.has_unpushed,
        "classification": wt.classification,
    }


def _table(worktrees: List[Worktree]) -> str:
    if not worktrees:
        return "no worktrees found (besides the main worktree)"

    header = (
        "CLASSIFICATION",
        "BRANCH",
        "SIZE",
        "IGNORED",
        "AGE",
        "AHEAD",
        "BEHIND",
        "BUSY",
        "LOCKED",
        "PATH",
    )
    rows = [header]
    for wt in worktrees:
        branch = wt.branch or "(detached)"
        if branch.startswith("refs/heads/"):
            branch = branch[len("refs/heads/") :]
        busy = "yes" if wt.busy else ("?" if wt.busy is None else "no")
        locked = "yes" if wt.locked else "no"
        rows.append(
            (
                wt.classification or "-",
                branch,
                format_bytes(wt.size_bytes),
                format_bytes(wt.ignored_bytes),
                format_age(wt.last_activity),
                "-" if wt.ahead is None else str(wt.ahead),
                "-" if wt.behind is None else str(wt.behind),
                busy,
                locked,
                wt.path,
            )
        )

    widths = [
        max(len(str(row[i])) for row in rows) for i in range(len(header))
    ]
    lines = []
    for row in rows:
        lines.append(
            "  ".join(
                str(cell).ljust(widths[i]) for i, cell in enumerate(row)
            ).rstrip()
        )
    return "\n".join(lines)


def run_scan(repo_paths: List[str], min_age_seconds: float, as_json: bool) -> int:
    worktrees = scan_repos(repo_paths, min_age_seconds)
    if as_json:
        print(json.dumps([worktree_to_dict(w) for w in worktrees], indent=2))
    else:
        print(_table(worktrees))
    return 0
