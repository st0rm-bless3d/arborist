"""Thin, safe wrapper around the ``git`` executable.

All git invocations go through :func:`run_git`, which always uses an
argument list (``shell=False``). Nothing else in Arborist may shell out to
git directly.
"""

from __future__ import annotations

import os
import subprocess
from typing import List, Optional, Sequence

from .errors import ArboristError


class GitError(ArboristError):
    """A git command failed."""

    def __init__(self, message: str, returncode: Optional[int] = None, stderr: str = ""):
        super().__init__(message)
        self.returncode = returncode
        self.stderr = stderr


def run_git(
    args: Sequence[str],
    cwd: Optional[str] = None,
    check: bool = True,
    binary: bool = False,
) -> subprocess.CompletedProcess:
    """Run ``git <args>`` and return the completed process.

    ``binary=True`` captures stdout as bytes (used for e.g. ``git diff
    --binary``). Otherwise stdout/stderr are decoded as UTF-8 (with
    ``errors="replace"`` so unusual filenames cannot crash us).
    """
    cmd = ["git", *args]
    try:
        if binary:
            proc = subprocess.run(cmd, cwd=cwd, capture_output=True)
        else:
            proc = subprocess.run(
                cmd, cwd=cwd, capture_output=True, text=True, errors="replace"
            )
    except FileNotFoundError as exc:
        if cwd and not os.path.isdir(cwd):
            raise GitError(f"working directory does not exist: {cwd}") from exc
        raise GitError("git executable not found on PATH") from exc
    except OSError as exc:
        raise GitError(f"failed to run git: {exc}") from exc

    if check and proc.returncode != 0:
        stderr = getattr(proc, "stderr", "") or ""
        raise GitError(
            f"git {' '.join(args)!r} failed (exit {proc.returncode}): {stderr.strip()}",
            returncode=proc.returncode,
            stderr=stderr,
        )
    return proc


def git_text(args: Sequence[str], cwd: Optional[str] = None, check: bool = True) -> str:
    """Run git and return decoded stdout (trailing whitespace preserved)."""
    return run_git(args, cwd=cwd, check=check, binary=False).stdout


def git_bytes(args: Sequence[str], cwd: Optional[str] = None, check: bool = True) -> bytes:
    """Run git and return raw stdout bytes."""
    return run_git(args, cwd=cwd, check=check, binary=True).stdout


def git_ok(args: Sequence[str], cwd: Optional[str] = None) -> bool:
    """Run git, returning True when it exits 0 and False otherwise."""
    return run_git(args, cwd=cwd, check=False, binary=False).returncode == 0
