"""The ``arborist plan`` command."""

from __future__ import annotations

import json
import os
import time
from typing import List, Optional

from .discovery import scan_repos
from .errors import ArboristError
from .model import (
    DEFAULT_INCLUDE,
    INCLUDABLE_CLASSES,
    PlanEntry,
    Worktree,
)
from .units import parse_bytes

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
        if wt.busy is None or wt.busy is True:
            continue  # busy or unknown -> never planned
        if wt.effectively_locked:
            continue  # locked with live/unknown PID -> never planned
        if wt.classification not in include:
            continue
        if os.path.exists(os.path.join(wt.path, KEEP_FILE)):
            continue  # honour the keep sentinel
        candidates.append(wt)

    # Prefer reclaiming the most space within the byte cap.
    candidates.sort(key=lambda w: (-w.size_bytes, w.path))

    entries: List[PlanEntry] = []
    total_bytes = 0
    for wt in candidates:
        if len(entries) >= max_count:
            break
        if wt.size_bytes and total_bytes + wt.size_bytes > max_bytes:
            # Never exceed the byte budget for a single run.
            continue
        entries.append(PlanEntry.from_worktree(wt))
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
        "entries": [e.to_dict() for e in entries],
    }
    return plan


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
    with open(output_path, "w", encoding="utf-8") as fh:
        json.dump(plan, fh, indent=2)
        fh.write("\n")
    if as_json:
        print(json.dumps(plan, indent=2))
    else:
        n = len(plan["entries"])
        print(f"wrote plan with {n} worktree(s) to {output_path}")
        for entry in plan["entries"]:
            archive = " (archive)" if entry["archive"] else ""
            print(f"  - {entry['classification']:<24} {entry['path']}{archive}")
    return 0
