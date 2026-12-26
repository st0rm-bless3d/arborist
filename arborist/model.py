"""Data model for discovered worktrees and plans."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import List, Optional

DEFAULT_INCLUDE = ("merged-clean", "abandoned-clean", "prunable-missing")
ARCHIVE_CLASSES = ("has-uncommitted", "has-untracked-or-ignored", "has-unpushed")
INCLUDABLE_CLASSES = DEFAULT_INCLUDE + ARCHIVE_CLASSES


@dataclass
class Worktree:
    """A single git worktree (never the main worktree)."""

    path: str
    head: str
    branch: Optional[str]  # full ref such as refs/heads/feat, None if detached
    repo: str  # absolute path to the common repository root
    repo_name: str  # basename of the common repository root
    locked: bool
    lock_reason: Optional[str]  # empty string = locked without a reason
    lock_pid_state: Optional[str]  # "live" | "dead" | "unknown" | None
    prunable: bool

    # Gathered facts (filled in by discovery).
    size_bytes: int = 0
    ignored_bytes: int = 0
    last_activity: Optional[float] = None  # epoch seconds
    ahead: Optional[int] = None
    behind: Optional[int] = None
    upstream: Optional[str] = None
    merged: bool = False
    has_uncommitted: bool = False
    has_untracked_or_ignored: bool = False
    has_unpushed: bool = False
    untracked_files: List[str] = field(default_factory=list)
    ignored_files: List[str] = field(default_factory=list)
    busy: Optional[bool] = None  # True / False / None (None = unknown -> busy)
    classification: Optional[str] = None

    @property
    def detached(self) -> bool:
        return self.branch is None

    def plan_entry(self) -> dict:
        """Keep file lists out of plans and preserve the v1 fields."""
        fields = (
            "path", "repo", "repo_name", "branch", "head", "classification",
            "size_bytes", "ignored_bytes", "last_activity", "merged", "ahead",
            "behind", "busy", "locked", "lock_reason", "lock_pid_state",
            "prunable", "has_uncommitted", "has_untracked_or_ignored", "has_unpushed",
        )
        entry = {name: getattr(self, name) for name in fields}
        entry["archive"] = self.classification in ARCHIVE_CLASSES
        return entry
