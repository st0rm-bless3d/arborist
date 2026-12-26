"""Reversible archives: creation, audit logging, and restore."""

from __future__ import annotations

import json
import os
import re
import shutil
import stat
import tarfile
import time
from contextlib import nullcontext
from typing import Dict, List, Optional, Tuple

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


def _size(abspath: str) -> int:
    if os.path.isdir(abspath) and not os.path.islink(abspath):
        return sum(
            os.lstat(os.path.join(root, name)).st_size
            for root, _dirs, files in os.walk(abspath)
            for name in files
        )
    return os.lstat(abspath).st_size


def select_files(
    files: List[str], wt_path: str, archive_max_file: int, archive_all: bool
) -> Tuple[List[str], List[dict]]:
    """Split untracked and ignored paths into those to archive and those left out.

    Every path ends up in one of the two lists, so nothing is dropped unseen.
    """
    keep: List[str] = []
    skipped: List[dict] = []

    def skip(rel: str, reason: str) -> None:
        skipped.append({"path": rel, "bytes": _size(os.path.join(wt_path, rel)), "reason": reason})

    def visit(rel: str) -> None:
        abspath = os.path.join(wt_path, rel)
        st = os.lstat(abspath)
        if stat.S_ISDIR(st.st_mode):
            if not archive_all and os.path.basename(rel) in SKIP_DIRS:
                skip(rel, "skipped directory")
                return
            for name in sorted(os.listdir(abspath)):
                visit(os.path.join(rel, name))
        elif stat.S_ISREG(st.st_mode) or stat.S_ISLNK(st.st_mode):
            if not archive_all and st.st_size > archive_max_file:
                skip(rel, "larger than --archive-max-file")
            else:
                keep.append(rel)
        else:
            skip(rel, "not a regular file")

    skip_roots: Dict[str, None] = {}
    try:
        for rel in dict.fromkeys(os.path.normpath(f) for f in files):
            parts = rel.split(os.sep)
            at = next((i for i, part in enumerate(parts[:-1]) if part in SKIP_DIRS), None)
            if at is not None and not archive_all:
                skip_roots[os.sep.join(parts[: at + 1])] = None
            else:
                visit(rel)
        for rel in skip_roots:
            skip(rel, "skipped directory")
    except OSError as exc:
        raise ArboristError(f"cannot read a file that needs an archive: {exc}") from exc
    return keep, skipped


def build_tarball(files: List[str], wt_path: str, out_path: str) -> None:
    """Create a gzipped tarball; fail when any file cannot be read."""
    try:
        with tarfile.open(out_path, "w:gz") as tar:
            for rel in files:
                tar.add(os.path.join(wt_path, rel), arcname=rel, recursive=False)
    except OSError as exc:
        raise ArboristError(f"cannot archive a file: {exc}") from exc


def create_archive(
    entry: dict,
    archive_dir: str,
    archive_max_file: int,
    archive_all: bool,
    untracked_files: Optional[List[str]] = None,
    ignored_files: Optional[List[str]] = None,
    drop_unarchived: bool = False,
) -> Tuple[str, List[dict]]:
    """Archive a plan entry; return the archive directory and what was left out.

    Refuses before writing anything when content would be left out, unless
    ``drop_unarchived`` is set.
    """
    files, skipped = select_files(
        [*(untracked_files or []), *(ignored_files or [])],
        entry["path"],
        archive_max_file,
        archive_all,
    )
    if skipped and not drop_unarchived:
        shown = ", ".join(item["path"] for item in skipped[:3])
        more = f" and {len(skipped) - 3} more" if len(skipped) > 3 else ""
        total = sum(item["bytes"] for item in skipped)
        raise ArboristError(
            f"{total} bytes would not be archived: {shown}{more}; "
            "use --archive-all to keep them or --drop-unarchived to omit them"
        )

    timestamp = make_timestamp()
    worktree_name = sanitize_name(os.path.basename(entry["path"].rstrip("/\\")))
    token = f"{worktree_name}-{timestamp}"

    repo_name = sanitize_name(entry["repo_name"])
    repo_dir = os.path.join(archive_dir, repo_name)
    if os.path.islink(repo_dir):
        raise ArboristError(f"archive directory is a link: {repo_dir}")
    out_dir = os.path.join(repo_dir, token)
    try:
        os.makedirs(out_dir, mode=0o700)
    except OSError as exc:
        raise ArboristError(f"cannot create archive directory: {exc}") from exc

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
        "skipped": skipped,
    }
    with open(os.path.join(out_dir, "meta.json"), "w", encoding="utf-8") as fh:
        json.dump(meta, fh, indent=2)
        fh.write("\n")

    # Tracked changes as a binary patch.
    patch = git_bytes(["diff", "HEAD", "--binary"], cwd=entry["path"])
    with open(os.path.join(out_dir, "tracked.patch"), "wb") as fh:
        fh.write(patch)

    build_tarball(files, entry["path"], os.path.join(out_dir, "untracked.tar.gz"))
    return out_dir, skipped


def audit_line(record: Dict) -> str:
    return json.dumps(record, sort_keys=True)


def load_meta(archive_path: str) -> Dict:
    meta_path = os.path.join(archive_path, "meta.json")
    if not os.path.isfile(meta_path):
        raise ArboristError(f"not an arborist archive (missing meta.json): {archive_path}")
    with open(meta_path, "r", encoding="utf-8") as fh:
        return json.load(fh)


def _checked_members(tar: tarfile.TarFile) -> List[tarfile.TarInfo]:
    """Refuse an archive that names anything outside the worktree."""
    members = tar.getmembers()
    regular = set()
    for member in members:
        parts = member.name.lower().replace("\\", "/").split("/")
        if os.path.isabs(member.name) or ".." in parts or ".git" in parts:
            raise ArboristError(f"unsafe path in archive: {member.name!r}")
        if member.isreg():
            regular.add(member.name)
        elif member.islnk():
            if member.linkname not in regular:
                raise ArboristError(f"hard link does not name a file in the archive: {member.linkname!r}")
        elif not (member.isdir() or member.issym()):
            raise ArboristError(f"unsupported file type in archive: {member.name!r}")
    return members


def _extract_checked(tar: tarfile.TarFile, members: List[tarfile.TarInfo], dest: str) -> None:
    """Restore only new files. Keep symlinks as links and never follow them."""
    dest = os.path.realpath(dest)
    for member in members:
        path = os.path.normpath(os.path.join(dest, member.name))
        parent = os.path.dirname(path)
        if os.path.realpath(parent) != parent or os.path.islink(path):
            raise ArboristError(f"archive path passes through a link: {member.name!r}")
        os.makedirs(parent, exist_ok=True)
        if member.isdir():
            os.makedirs(path, exist_ok=True)
        elif member.issym():
            os.symlink(member.linkname, path)
        elif member.islnk():
            os.link(os.path.join(dest, member.linkname), path)
        else:
            with tar.extractfile(member) as source, open(path, "xb") as target:
                shutil.copyfileobj(source, target)
                os.fchmod(target.fileno(), member.mode & 0o777)
            os.utime(path, (member.mtime, member.mtime))


def restore_archive(archive_path: str, target_path: Optional[str] = None) -> str:
    """Recreate a worktree from an archive; return the restored path."""
    archive_path = os.path.abspath(archive_path)
    meta = load_meta(archive_path)
    repo = meta.get("repo")
    if not repo or not os.path.isdir(repo):
        raise ArboristError(f"archive repository no longer exists: {repo!r}")
    if not git_ok(["rev-parse", "--is-inside-work-tree"], cwd=repo):
        raise ArboristError(f"archive repository is not a git worktree: {repo!r}")

    target = target_path or meta.get("path")
    if not target:
        raise ArboristError("archive has no path and no --path was given")

    target = os.path.abspath(target)
    if os.path.exists(target) and os.listdir(target):
        raise ArboristError(f"refusing to restore over non-empty path: {target}")

    tarball_path = os.path.join(archive_path, "untracked.tar.gz")
    try:
        with tarfile.open(tarball_path, "r:gz") if os.path.isfile(tarball_path) else nullcontext() as tar:
            members = _checked_members(tar) if tar else []
            _checkout(meta, repo, target, os.path.join(archive_path, "tracked.patch"))
            if tar:
                _extract_checked(tar, members, target)
    except (OSError, EOFError, tarfile.TarError) as exc:
        raise ArboristError(f"cannot restore archive: {exc}") from exc
    return target


def _checkout(meta: dict, repo: str, target: str, patch_path: str) -> None:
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

    if os.path.isfile(patch_path) and os.path.getsize(patch_path) > 0:
        proc = run_git(["apply", patch_path], cwd=target, check=False)
        if proc.returncode != 0:
            proc2 = run_git(["apply", "--3way", patch_path], cwd=target, check=False)
            if proc2.returncode != 0:
                raise ArboristError(f"failed to apply tracked.patch: {proc2.stderr.strip()}")
