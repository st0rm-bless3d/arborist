"""Fail-closed "is a worktree in use" detection.

On Linux we read ``/proc/*/cwd`` and ``/proc/*/fd`` symlinks. On other
platforms we fall back to ``lsof +D`` when available. If process detection
cannot run at all, ``busy`` is reported as ``None`` (unknown) and is treated
as busy everywhere (fail closed).
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from typing import Optional, Set

_DELETED = " (deleted)"


def pid_alive(pid: int) -> bool:
    """Return True if the given PID is currently running."""
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return False
    return True


def _readlink(path: str) -> Optional[str]:
    try:
        return os.readlink(path)
    except OSError:
        return None


def is_linux() -> bool:
    return sys.platform.startswith("linux")


def collect_busy_paths_linux() -> Optional[Set[str]]:
    """Collect every absolute path that is a process cwd or open fd.

    Returns ``None`` when ``/proc`` cannot be read (fail closed).
    """
    proc_dir = "/proc"
    if not os.path.isdir(proc_dir):
        return None
    try:
        pids = [int(name) for name in os.listdir(proc_dir) if name.isdigit()]
    except OSError:
        return None

    paths: Set[str] = set()
    for pid in pids:
        cwd = _readlink(f"/proc/{pid}/cwd")
        if cwd:
            paths.add(cwd)
        fd_dir = f"/proc/{pid}/fd"
        try:
            fds = os.listdir(fd_dir)
        except OSError:
            continue
        for fd in fds:
            target = _readlink(f"{fd_dir}/{fd}")
            if not target:
                continue
            if target.endswith(_DELETED):
                target = target[: -len(_DELETED)]
            if os.path.isabs(target):
                paths.add(target)
    return paths


def is_path_inside(path: str, base: str, exclude: Optional[str] = None) -> bool:
    """True when *path* equals or is under *base* (but not under *exclude*)."""
    real_base = os.path.realpath(base)
    real_path = os.path.realpath(path)
    if real_path == real_base or real_path.startswith(real_base + os.sep):
        if exclude:
            real_exclude = os.path.realpath(exclude)
            if real_path == real_exclude or real_path.startswith(real_exclude + os.sep):
                return False
        return True
    return False


def is_busy_linux(worktree_path: str, busy_paths: Optional[Set[str]]) -> Optional[bool]:
    if busy_paths is None:
        return None
    wt_real = os.path.realpath(worktree_path)
    git_pointer = os.path.join(wt_real, ".git")
    for path in busy_paths:
        if is_path_inside(path, wt_real, exclude=git_pointer):
            return True
    return False


def is_busy_lsof(worktree_path: str) -> Optional[bool]:
    """Use ``lsof +D`` to detect open files under a worktree."""
    if shutil.which("lsof") is None:
        return None
    try:
        proc = subprocess.run(
            ["lsof", "+D", worktree_path],
            capture_output=True,
            text=True,
            errors="replace",
        )
    except OSError:
        return None
    if proc.returncode == 0:
        return True
    if proc.returncode == 1:
        return False
    return None


def detect_busy(worktree_path: str, busy_paths: Optional[Set[str]]) -> Optional[bool]:
    """Return True/False/None(unknown) for a single worktree path."""
    if is_linux():
        return is_busy_linux(worktree_path, busy_paths)
    return is_busy_lsof(worktree_path)
