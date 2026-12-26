"""Shared helpers for building git fixture repositories."""

from __future__ import annotations

import os
import subprocess
import sys
import time
from pathlib import Path

import arborist.cli as cli


def git(cwd, *args, check=True, env=None):
    """Run git in *cwd* (tests may use shutil.rmtree freely for fixtures)."""
    cmd = ["git", *args]
    e = dict(os.environ)
    if env:
        e.update(env)
    proc = subprocess.run(cmd, cwd=str(cwd), capture_output=True, text=True, env=e)
    if check and proc.returncode != 0:
        raise AssertionError(
            f"git {' '.join(args)} failed: {proc.stderr}\n{proc.stdout}"
        )
    return proc


def make_repo(tmp_path: Path, name: str = "repo") -> Path:
    """Create a barebones repository on branch ``main`` with one commit."""
    repo = tmp_path / name
    repo.mkdir(parents=True, exist_ok=True)
    git(repo, "init", "-q", "-b", "main")
    git(repo, "config", "user.email", "test@example.com")
    git(repo, "config", "user.name", "Test User")
    (repo / "base.txt").write_text("base\n")
    git(repo, "add", ".")
    git(repo, "commit", "-q", "-m", "base")
    git(repo, "update-ref", "refs/remotes/origin/main", "HEAD")
    return repo


def add_worktree(repo: Path, path: Path, branch: str | None = None, detached: bool = False):
    args = ["worktree", "add", "-q"]
    if branch:
        args += ["-b", branch]
    if detached:
        args += ["--detach"]
    args.append(str(path))
    git(repo, *args)
    return path


def commit_in_worktree(wt: Path, filename: str, content: str, message: str, date: str | None = None):
    (wt / filename).write_text(content)
    git(wt, "add", filename)
    env = None
    if date:
        env = {
            "GIT_AUTHOR_DATE": date,
            "GIT_COMMITTER_DATE": date,
        }
    git(wt, "commit", "-q", "-m", message, env=env)


def set_old_mtimes(path: Path, epoch: float):
    """Set every file (excluding .git) to an old mtime."""
    for root, dirs, files in os.walk(str(path)):
        dirs[:] = [d for d in dirs if d != ".git"]
        for name in files:
            if name == ".git":
                continue
            os.utime(os.path.join(root, name), (epoch, epoch))


def head_sha(wt: Path) -> str:
    return git(wt, "rev-parse", "HEAD").stdout.strip()


def run_arborist(*argv):
    """Run the CLI, returning (exit_code, stdout, stderr)."""
    import io
    from contextlib import redirect_stdout, redirect_stderr

    out = io.StringIO()
    err = io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        rc = cli.main(list(argv))
    return rc, out.getvalue(), err.getvalue()


def old_epoch(days: int = 30) -> float:
    return time.time() - days * 86400
