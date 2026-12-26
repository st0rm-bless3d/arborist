"""Discovery and fact gathering for worktrees.

Worktrees are always discovered from ``git worktree list --porcelain``, never
from a path convention. The main worktree is identified by comparing
``--git-dir`` with ``--git-common-dir`` and is excluded from results.
"""

from __future__ import annotations

import os
import re
import stat
import time
from pathlib import Path
from typing import Dict, List, Optional, Set

from .busy import detect_busy, is_linux, collect_busy_paths_linux
from .errors import ArboristError
from .git import git_bytes, git_text, git_ok, run_git
from .model import Worktree

_PID_RE = re.compile(r"\b(\d+)\b")


def _abs_git_dir(repo_path: str, option: str) -> str:
    """Resolve ``git rev-parse <option>`` to an absolute real path."""
    out = git_text(["rev-parse", option], cwd=repo_path).strip()
    if not os.path.isabs(out):
        out = os.path.join(repo_path, out)
    return os.path.realpath(out)


def _common_dir_and_repo(repo_path: str) -> (str, str, str):
    common_dir = _abs_git_dir(repo_path, "--git-common-dir")
    repo_root = os.path.dirname(common_dir)
    repo_name = os.path.basename(repo_root) or "repo"
    return common_dir, repo_root, repo_name


def worktree_records(repo_path: str) -> List[Dict[str, str]]:
    text = os.fsdecode(git_bytes(["worktree", "list", "--porcelain", "-z"], cwd=repo_path))
    records: List[Dict[str, str]] = []
    current: Dict[str, str] = {}
    for line in text.split("\0"):
        if not line:
            if current:
                records.append(current)
                current = {}
            continue
        if " " in line:
            key, value = line.split(" ", 1)
        else:
            key, value = line, ""
        current[key] = value
    if current:
        records.append(current)
    return records


def _walk_size(path: str) -> (int, Optional[float]):
    """Walk a directory returning (total_bytes, newest_mtime)."""
    total = 0
    newest: Optional[float] = None
    for root, dirs, files in os.walk(path):
        dirs[:] = [d for d in dirs if d != ".git"]
        for name in files:
            if name == ".git":
                continue
            fp = os.path.join(root, name)
            try:
                st = os.lstat(fp)
            except OSError:
                continue
            if stat.S_ISREG(st.st_mode) or stat.S_ISLNK(st.st_mode):
                total += st.st_size
                if newest is None or st.st_mtime > newest:
                    newest = st.st_mtime
    return total, newest


def _path_size(path: str) -> int:
    """Disk size of a single path (file, symlink or directory)."""
    try:
        st = os.lstat(path)
    except OSError:
        return 0
    if stat.S_ISREG(st.st_mode) or stat.S_ISLNK(st.st_mode):
        return st.st_size
    if stat.S_ISDIR(st.st_mode):
        total = 0
        for root, _dirs, files in os.walk(path):
            for name in files:
                try:
                    total += os.lstat(os.path.join(root, name)).st_size
                except OSError:
                    continue
        return total
    return 0


def status_files(wt_path: str) -> (List[str], List[str], bool):
    """Return (untracked, ignored, has_tracked_changes).

    Uses ``git status --ignored --porcelain=v1 -z --untracked-files=all`` so
    ignored and untracked files are listed individually.
    """
    proc = run_git(
        [
            "status",
            "--ignore-submodules=none",
            "--no-renames",
            "--ignored",
            "--porcelain=v1",
            "-z",
            "--untracked-files=all",
        ],
        cwd=wt_path, binary=True,
    )
    if proc.stderr:
        raise ArboristError(f"cannot verify all files in {wt_path}")
    out = os.fsdecode(proc.stdout)
    untracked: List[str] = []
    ignored: List[str] = []
    has_tracked = False
    for entry in out.split("\0"):
        if len(entry) < 4:
            continue
        code = entry[:2]
        path = entry[3:]
        if not path:
            continue
        if code == "??":
            untracked.append(path)
        elif code == "!!":
            ignored.append(path)
        else:
            has_tracked = True
    if not has_tracked:
        # Git status can omit paths marked assume-unchanged or skip-worktree.
        index = git_bytes(["ls-files", "-v", "-z"], cwd=wt_path)
        has_tracked = any(row and not row.startswith(b"H ") for row in index.split(b"\0"))
    return untracked, ignored, has_tracked


def _ref_exists(repo_path: str, ref: str) -> bool:
    return git_ok(["show-ref", "--verify", "--quiet", ref], cwd=repo_path)


def resolve_default_ref(repo_path: str) -> Optional[str]:
    """Resolve the repository's default branch to a full ref name."""
    target = None
    try:
        target = git_text(
            ["symbolic-ref", "--quiet", "refs/remotes/origin/HEAD"], cwd=repo_path
        ).strip()
    except ArboristError:
        target = None
    if target and _ref_exists(repo_path, target):
        return target
    for ref in ("refs/heads/main", "refs/heads/master"):
        if _ref_exists(repo_path, ref):
            return ref
    for ref in ("refs/remotes/origin/main", "refs/remotes/origin/master"):
        if _ref_exists(repo_path, ref):
            return ref
    try:
        current = git_text(["symbolic-ref", "--quiet", "HEAD"], cwd=repo_path).strip()
        if current and _ref_exists(repo_path, current):
            return current
    except ArboristError:
        pass
    return None


def _compute_ahead_behind(
    wt: Worktree, default_ref: Optional[str], git_cwd: str
) -> None:
    upstream = None
    if wt.branch:
        try:
            upstream = git_text(
                [
                    "rev-parse",
                    "--abbrev-ref",
                    "--symbolic-full-name",
                    f"{wt.branch}@{{upstream}}",
                ],
                cwd=git_cwd,
            ).strip()
        except ArboristError:
            upstream = None

    base = upstream or default_ref
    wt.upstream = upstream
    if not base:
        wt.ahead = None
        wt.behind = None
        return
    proc = run_git(
        ["rev-list", "--left-right", "--count", f"{wt.head}...{base}"],
        cwd=git_cwd,
        check=False,
    )
    if proc.returncode != 0:
        wt.ahead = None
        wt.behind = None
        return
    parts = proc.stdout.split()
    if len(parts) != 2:
        wt.ahead = None
        wt.behind = None
        return
    try:
        wt.ahead = int(parts[0])
        wt.behind = int(parts[1])
    except ValueError:
        wt.ahead = None
        wt.behind = None


def _compute_merged(wt: Worktree, default_ref: Optional[str], git_cwd: str) -> None:
    if not default_ref:
        wt.merged = False
        return
    wt.merged = git_ok(
        ["merge-base", "--is-ancestor", wt.head, default_ref], cwd=git_cwd
    )


def _missing_index_changed(common_dir: str, wt: Worktree) -> bool:
    """A missing checkout can still have staged changes in its private index."""
    try:
        for admin in (Path(common_dir) / "worktrees").iterdir():
            pointer = os.fsdecode((admin / "gitdir").read_bytes()).removesuffix("\n")
            if not os.path.isabs(pointer):
                pointer = os.path.abspath(admin / pointer)
            if pointer == os.path.join(wt.path, ".git"):
                return not (admin / "index").is_file() or not git_ok(
                    [f"--git-dir={admin}", f"--work-tree={wt.repo}",
                     "diff-index", "--cached", "--quiet", wt.head, "--"],
                    cwd=wt.repo,
                )
    except OSError:
        pass
    return True


def _lock_pid_state(reason: Optional[str]) -> Optional[str]:
    """Classify a lock reason as live/dead/unknown (None when not locked)."""
    if reason is None:
        return None
    pids = [int(m) for m in _PID_RE.findall(reason)]
    if not pids:
        return "unknown"
    from .busy import pid_alive

    if any(pid_alive(pid) for pid in pids):
        return "live"
    return "dead"


def _gather_worktree(
    raw: Dict[str, str],
    common_dir: str,
    repo_root: str,
    repo_name: str,
    default_ref: Optional[str],
    busy_paths: Optional[Set[str]],
) -> Worktree:
    path = raw["worktree"]
    head = raw.get("HEAD", "")
    branch = raw.get("branch")
    locked = "locked" in raw
    lock_reason = raw["locked"] if locked else None

    wt = Worktree(
        path=path,
        head=head,
        branch=branch,
        repo=repo_root,
        repo_name=repo_name,
        locked=locked,
        lock_reason=lock_reason,
        lock_pid_state=_lock_pid_state(lock_reason),
        prunable=("prunable" in raw) or (not os.path.isdir(path)),
    )

    git_cwd = repo_root
    _compute_ahead_behind(wt, default_ref, git_cwd)
    _compute_merged(wt, default_ref, git_cwd)
    # A local merge alone says nothing about whether a commit was pushed.
    proc = run_git(["branch", "-r", "--contains", wt.head], cwd=git_cwd, check=False)
    wt.has_unpushed = bool(proc.returncode or not proc.stdout.strip())
    wt.busy = detect_busy(path, busy_paths)

    if wt.prunable:
        wt.has_uncommitted = os.path.lexists(path) or _missing_index_changed(common_dir, wt)
        return wt

    # Size on disk + newest file mtime (both exclude .git).
    wt.size_bytes, newest_mtime = _walk_size(path)

    # Untracked / ignored / tracked changes.
    untracked, ignored, has_tracked = status_files(path)
    wt.untracked_files = untracked
    wt.ignored_files = ignored
    wt.has_uncommitted = has_tracked
    wt.has_untracked_or_ignored = bool(untracked or ignored)
    wt.ignored_bytes = sum(_path_size(os.path.join(path, rel)) for rel in ignored)

    # Last activity = max(newest file mtime, last commit time).
    last_commit: Optional[float] = None
    proc = run_git(
        ["show", "-s", "--format=%ct", wt.head], cwd=git_cwd, check=False
    )
    if proc.returncode == 0 and proc.stdout.strip():
        try:
            last_commit = float(proc.stdout.strip())
        except ValueError:
            last_commit = None
    candidates = [c for c in (newest_mtime, last_commit) if c is not None]
    wt.last_activity = max(candidates) if candidates else None

    return wt


def _is_main_worktree(wt_path: str, common_dir: str) -> bool:
    try:
        git_dir = _abs_git_dir(wt_path, "--git-dir")
    except ArboristError:
        return False
    return git_dir == common_dir


def classify(wt: Worktree, min_age_seconds: float) -> str:
    """Assign exactly one classification (first match wins)."""
    if wt.busy is None or wt.busy is True:
        return "busy"
    if wt.locked:
        return "locked"
    if wt.prunable:
        return "prunable-missing"
    if wt.has_uncommitted:
        return "has-uncommitted"
    if wt.has_untracked_or_ignored:
        return "has-untracked-or-ignored"
    if wt.has_unpushed:
        return "has-unpushed"
    if wt.merged:
        return "merged-clean"
    if wt.last_activity is not None and (time.time() - wt.last_activity) >= min_age_seconds:
        return "abandoned-clean"
    return "clean"


def gather_repo(
    repo_path: str, min_age_seconds: float, busy_paths: Optional[Set[str]],
    *, only_path: Optional[str] = None, prunable_only: bool = False,
) -> List[Worktree]:
    """Discover and gather every non-main worktree of one repository."""
    if not os.path.isdir(repo_path):
        raise ArboristError(f"repository path does not exist: {repo_path}")
    # Validate that this is a git repository.
    if not git_ok(["rev-parse", "--is-inside-work-tree"], cwd=repo_path):
        raise ArboristError(f"not a git worktree: {repo_path}")

    records = worktree_records(repo_path)
    common_dir, repo_root, repo_name = _common_dir_and_repo(repo_path)
    default_ref = resolve_default_ref(repo_path)

    worktrees: List[Worktree] = []
    for raw in records:
        wt_path = raw.get("worktree")
        if not wt_path or (only_path is not None and wt_path != only_path):
            continue
        if prunable_only and "prunable" not in raw:
            continue
        if _is_main_worktree(wt_path, common_dir):
            continue
        wt = _gather_worktree(
            raw, common_dir, repo_root, repo_name, default_ref, busy_paths
        )
        wt.classification = classify(wt, min_age_seconds)
        worktrees.append(wt)
    return worktrees


def scan_repos(
    repo_paths: List[str], min_age_seconds: float
) -> List[Worktree]:
    """Gather worktrees across one or more repositories, de-duplicated by path."""
    if is_linux():
        busy_paths = collect_busy_paths_linux()
    else:
        busy_paths = None  # lsof is consulted per-worktree

    results: List[Worktree] = []
    seen: Set[str] = set()
    for repo in repo_paths:
        for wt in gather_repo(repo, min_age_seconds, busy_paths):
            key = os.path.realpath(wt.path)
            if key in seen:
                continue
            seen.add(key)
            results.append(wt)
    return results
