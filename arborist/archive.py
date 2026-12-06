"""Reversible archives: creation, audit logging, and restore."""

from __future__ import annotations

import json
import os
import re
import stat
import tarfile
import time
from typing import Dict, List, Optional

from .errors import ArboristError
from .git import git_text, git_bytes, git_ok, run_git

SKIP_DIRS = {"node_modules", ".venv", "target"}


def sanitize_name(name: str) -> str:
    """Turn a worktree basename into a safe file/ref name component."""
    name = re.sub(r"[^A-Za-z0-9._-]+", "-", name)
    name = name.strip(".-")
    return name or "worktree"


def make_timestamp() -> str:
    return time.strftime("%Y%m%dT%H%M%S") + f"{int(time.time() * 1_000_000) % 1_000_000:06d}"


def _should_skip_dir(name: str, archive_all: bool) -> bool:
    return (not archive_all) and name in SKIP_DIRS


def _should_skip_file(abspath: str, archive_max_file: int, archive_all: bool) -> bool:
    if archive_all:
        return False
    try:
        st = os.lstat(abspath)
    except OSError:
        return True
    if stat.S_ISREG(st.st_mode) and st.st_size > archive_max_file:
        return True
    return False


def _yield_files(rel: str, wt_path: str, archive_max_file: int, archive_all: bool):
    abspath = os.path.join(wt_path, rel)
    if not archive_all:
        parts = rel.replace("\\", "/").split("/")
        if any(p in SKIP_DIRS for p in parts):
            return
    try:
        st = os.lstat(abspath)
    except OSError:
        return
    if stat.S_ISDIR(st.st_mode):
        for root, dirs, files in os.walk(abspath):
            dirs[:] = [d for d in dirs if not _should_skip_dir(d, archive_all)]
            for name in files:
                fp = os.path.join(root, name)
                if _should_skip_file(fp, archive_max_file, archive_all):
                    continue
                yield fp, os.path.relpath(fp, wt_path)
    else:
        if _should_skip_file(abspath, archive_max_file, archive_all):
            return
        yield abspath, rel


def build_tarball(
    files: List[str],
    wt_path: str,
    out_path: str,
    archive_max_file: int,
    archive_all: bool,
) -> None:
    """Create a gzipped tarball of untracked + ignored files."""
    with tarfile.open(out_path, "w:gz") as tar:
        for rel in files:
            for abspath, arcname in _yield_files(rel, wt_path, archive_max_file, archive_all):
                try:
                    tar.add(abspath, arcname=arcname, recursive=False)
                except OSError:
                    continue


def create_archive(
    entry: dict,
    archive_dir: str,
    archive_max_file: int,
    archive_all: bool,
    untracked_files: Optional[List[str]] = None,
    ignored_files: Optional[List[str]] = None,
) -> str:
    """Create a full archive for a plan entry; return the archive directory path."""
    timestamp = make_timestamp()
    worktree_name = sanitize_name(os.path.basename(entry["path"].rstrip("/\\")))
    token = f"{worktree_name}-{timestamp}"

    repo_name = sanitize_name(entry["repo_name"])
    out_dir = os.path.join(archive_dir, repo_name, token)
    os.makedirs(out_dir, exist_ok=True)

    ref = f"refs/arborist/{token}"
    # Keep the commits reachable via a ref before anything else happens.
    git_text(["update-ref", ref, entry["head"]], cwd=entry["repo"])

    meta = {
        "path": entry["path"],
        "repo": entry["repo"],
        "repo_name": entry["repo_name"],
        "worktree_name": worktree_name,
        "branch": entry["branch"],
        "head": entry["head"],
        "classification": entry["classification"],
        "ref": ref,
        "timestamp": timestamp,
        "created_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    }
    with open(os.path.join(out_dir, "meta.json"), "w", encoding="utf-8") as fh:
        json.dump(meta, fh, indent=2)
        fh.write("\n")

    # Tracked changes as a binary patch.
    patch = git_bytes(["diff", "HEAD", "--binary"], cwd=entry["path"], check=False)
    with open(os.path.join(out_dir, "tracked.patch"), "wb") as fh:
        fh.write(patch)

    # Untracked + ignored files as a tarball (live lists from the re-check).
    files: List[str] = list(untracked_files if untracked_files is not None else [])
    for rel in (ignored_files or []):
        if rel not in files:
            files.append(rel)
    build_tarball(
        files,
        entry["path"],
        os.path.join(out_dir, "untracked.tar.gz"),
        archive_max_file,
        archive_all,
    )
    return out_dir


def audit_line(record: Dict) -> str:
    return json.dumps(record, sort_keys=True)


def load_meta(archive_path: str) -> Dict:
    meta_path = os.path.join(archive_path, "meta.json")
    if not os.path.isfile(meta_path):
        raise ArboristError(f"not an arborist archive (missing meta.json): {archive_path}")
    with open(meta_path, "r", encoding="utf-8") as fh:
        return json.load(fh)


def _safe_extract(tar: tarfile.TarFile, dest: str) -> None:
    dest_real = os.path.realpath(dest)
    for member in tar.getmembers():
        if member.name.startswith("/") or member.name.startswith("\\"):
            continue
        parts = member.name.replace("\\", "/").split("/")
        if ".." in parts:
            continue
        resolved = os.path.realpath(os.path.join(dest, member.name))
        if resolved != dest_real and not resolved.startswith(dest_real + os.sep):
            continue
    tar.extractall(dest)


def restore_archive(archive_path: str, target_path: Optional[str] = None) -> str:
    """Recreate a worktree from an archive; return the restored path."""
    meta = load_meta(archive_path)
    repo = meta.get("repo")
    if not repo or not os.path.isdir(repo):
        raise ArboristError(f"archive repository no longer exists: {repo!r}")
    if not git_ok(["rev-parse", "--is-inside-work-tree"], cwd=repo):
        raise ArboristError(f"archive repository is not a git worktree: {repo!r}")

    target = os.path.abspath(target_path or meta.get("path"))
    if not target:
        raise ArboristError("archive has no path and no --path was given")

    if os.path.exists(target) and os.listdir(target):
        raise ArboristError(f"refusing to restore over non-empty path: {target}")

    # Resolve the saved ref (preferred) or fall back to the saved commit.
    ref = meta.get("ref")
    commit = meta.get("head")
    if ref and git_ok(["rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}"], cwd=repo):
        checkout = ref
    elif commit and git_ok(["rev-parse", "--verify", "--quiet", f"{commit}^{{commit}}"], cwd=repo):
        checkout = commit
    else:
        raise ArboristError("archive references a commit that no longer exists")

    branch = meta.get("branch")
    if branch and not git_ok(["show-ref", "--verify", "--quiet", branch], cwd=repo):
        short = branch[len("refs/heads/") :] if branch.startswith("refs/heads/") else branch
        git_text(["worktree", "add", "-b", short, target, checkout], cwd=repo)
    else:
        git_text(["worktree", "add", target, checkout], cwd=repo)

    patch_path = os.path.join(archive_path, "tracked.patch")
    if os.path.isfile(patch_path) and os.path.getsize(patch_path) > 0:
        proc = run_git(["apply", patch_path], cwd=target, check=False)
        if proc.returncode != 0:
            proc2 = run_git(["apply", "--3way", patch_path], cwd=target, check=False)
            if proc2.returncode != 0:
                raise ArboristError(f"failed to apply tracked.patch: {proc2.stderr.strip()}")

    tarball_path = os.path.join(archive_path, "untracked.tar.gz")
    if os.path.isfile(tarball_path):
        with tarfile.open(tarball_path, "r:gz") as tar:
            _safe_extract(tar, target)

    return target
