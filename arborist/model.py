"""Data model for discovered worktrees and plans."""

from __future__ import annotations

from dataclasses import dataclass, field, asdict
from typing import List, Optional

# Classes that may appear in a plan. ``clean`` is the classification for a
# worktree that has no changes, is not merged, and is younger than ``--min-age``
# (so it is not yet "abandoned").
CLASSIFICATIONS = (
    "busy",
    "locked",
    "prunable-missing",
    "has-uncommitted",
    "has-untracked-or-ignored",
    "has-unpushed",
    "merged-clean",
    "abandoned-clean",
    "clean",
)

# Classes that a plan may explicitly include. busy/locked/clean can never be
# planned for removal.
INCLUDABLE_CLASSES = (
    "merged-clean",
    "abandoned-clean",
    "prunable-missing",
    "has-uncommitted",
    "has-untracked-or-ignored",
    "has-unpushed",
)

DEFAULT_INCLUDE = ("merged-clean", "abandoned-clean", "prunable-missing")

# Classes that always require an archive when planned for removal.
ARCHIVE_CLASSES = ("has-uncommitted", "has-untracked-or-ignored", "has-unpushed")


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

    @property
    def effectively_locked(self) -> bool:
        """A lock that must be treated as blocking removal."""
        return self.locked and self.lock_pid_state in ("live", "unknown")

    @property
    def force_removable_locked(self) -> bool:
        """A lock that names a PID that is no longer running (dead PID)."""
        return self.locked and self.lock_pid_state == "dead"

    def to_dict(self) -> dict:
        d = asdict(self)
        d["detached"] = self.detached
        d["busy"] = self.busy
        return d


@dataclass
class PlanEntry:
    """One worktree recorded in a plan for removal."""

    path: str
    repo: str
    repo_name: str
    branch: Optional[str]
    head: str
    classification: str
    archive: bool
    size_bytes: int
    ignored_bytes: int
    last_activity: Optional[float]
    merged: bool
    ahead: Optional[int]
    behind: Optional[int]
    busy: Optional[bool]
    locked: bool
    lock_reason: Optional[str]
    lock_pid_state: Optional[str]
    prunable: bool
    has_uncommitted: bool
    has_untracked_or_ignored: bool
    has_unpushed: bool

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_worktree(cls, wt: Worktree) -> "PlanEntry":
        return cls(
            path=wt.path,
            repo=wt.repo,
            repo_name=wt.repo_name,
            branch=wt.branch,
            head=wt.head,
            classification=wt.classification,
            archive=wt.classification in ARCHIVE_CLASSES,
            size_bytes=wt.size_bytes,
            ignored_bytes=wt.ignored_bytes,
            last_activity=wt.last_activity,
            merged=wt.merged,
            ahead=wt.ahead,
            behind=wt.behind,
            busy=wt.busy,
            locked=wt.locked,
            lock_reason=wt.lock_reason,
            lock_pid_state=wt.lock_pid_state,
            prunable=wt.prunable,
            has_uncommitted=wt.has_uncommitted,
            has_untracked_or_ignored=wt.has_untracked_or_ignored,
            has_unpushed=wt.has_unpushed,
        )
