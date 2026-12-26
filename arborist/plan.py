"""The ``arborist plan`` command."""

from __future__ import annotations

import json
import os
import stat
import time
from typing import List

from .discovery import scan_repos
from .errors import ArboristError, RefusedError
from .model import INCLUDABLE_CLASSES, Worktree

KEEP_FILE = ".arborist-keep"


def _validate_include(include: List[str]) -> List[str]:
    for cls in include:
        if cls not in INCLUDABLE_CLASSES:
            raise ArboristError(
                f"cannot include class {cls!r}; valid classes: "
                + ", ".join(INCLUDABLE_CLASSES)
            )
    return list(include)


def build_plan(
    repo_paths: List[str],
    min_age_seconds: float,
    include: List[str],
    max_count: int,
    max_bytes: int,
) -> dict:
    include = _validate_include(include)
    worktrees = scan_repos(repo_paths, min_age_seconds)

    candidates: List[Worktree] = []
    for wt in worktrees:
        if wt.classification not in include:
            continue
        if os.path.lexists(os.path.join(wt.path, KEEP_FILE)):
            continue  # honour the keep sentinel
        candidates.append(wt)

    # Prefer reclaiming the most space within the byte cap.
    candidates.sort(key=lambda w: (-w.size_bytes, w.path))

    entries: List[dict] = []
    total_bytes = 0
    for wt in candidates:
        if len(entries) >= max_count:
            break
        if wt.size_bytes and total_bytes + wt.size_bytes > max_bytes:
            # Never exceed the byte budget for a single run.
            continue
        entries.append(wt.plan_entry())
        total_bytes += wt.size_bytes

    plan = {
        "version": 1,
        "created_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "min_age_seconds": min_age_seconds,
        "include": include,
        "max_count": max_count,
        "max_bytes": max_bytes,
        "repos": list(repo_paths),
        "total_size_bytes": total_bytes,
        "entries": entries,
    }
    return plan


def open_output(path: str, *, append: bool = False):
    """Open a private output file without following links in a checkout."""
    flags = os.O_WRONLY | os.O_CREAT | os.O_NOFOLLOW | os.O_NONBLOCK
    try:
        fd = os.open(path, flags | (os.O_APPEND if append else 0), 0o600)
    except OSError as exc:
        raise RefusedError(f"cannot open output file: {exc}") from exc
    info = os.fstat(fd)
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
        os.close(fd)
        raise RefusedError("output must be a regular file without other links")
    fh = os.fdopen(fd, "a" if append else "w", encoding="utf-8")
    if not append:
        fh.truncate()
    return fh


def run_plan(
    repo_paths: List[str],
    min_age_seconds: float,
    include: List[str],
    max_count: int,
    max_bytes: int,
    output_path: str,
    as_json: bool,
) -> int:
    plan = build_plan(repo_paths, min_age_seconds, include, max_count, max_bytes)
    with open_output(output_path) as fh:
        json.dump(plan, fh, indent=2)
        fh.write("\n")
    if as_json:
        print(json.dumps(plan, indent=2))
    else:
        n = len(plan["entries"])
        print(f"wrote plan with {n} worktree(s) to {output_path}")
        for entry in plan["entries"]:
            archive = " (archive only)" if entry["archive"] else ""
            print(f"  - {entry['classification']:<24} {entry['path']}{archive}")
    return 0
