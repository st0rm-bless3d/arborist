"""Apply a removal plan after checking each worktree against Git."""

from __future__ import annotations

import json
import os
import time
from typing import List, Optional

from .archive import audit_line, create_archive
from .busy import collect_busy_paths_linux, is_linux
from .discovery import gather_repo, worktree_records
from .errors import ArboristError, RefusedError
from .git import git_text, run_git
from .model import ARCHIVE_CLASSES, DEFAULT_INCLUDE, Worktree
from .plan import KEEP_FILE, open_output


def _load_plan(plan_file: str) -> dict:
    if not os.path.isfile(plan_file):
        raise ArboristError(f"plan file not found: {plan_file}")
    with open(plan_file, "r", encoding="utf-8") as fh:
        plan = json.load(fh)
    if not isinstance(plan, dict) or not isinstance(plan.get("entries"), list):
        raise ArboristError(f"invalid plan file: {plan_file}")
    for entry in plan["entries"]:
        if not isinstance(entry, dict) or not all(
            isinstance(entry.get(field), str) and os.path.isabs(entry[field])
            for field in ("repo", "path")
        ):
            raise ArboristError("expected absolute repository and worktree paths")
    return plan


def _check_entry(entry: dict, wt: Worktree) -> None:
    for field in ("repo", "path", "head", "branch", "classification", "prunable",
                  "busy", "has_uncommitted", "has_untracked_or_ignored", "has_unpushed"):
        if getattr(wt, field) != entry.get(field):
            raise RefusedError(f"{field} changed since plan")
    if wt.busy is not False or wt.locked:
        raise RefusedError("worktree is busy or locked")
    if os.path.lexists(os.path.join(wt.path, KEEP_FILE)):
        raise RefusedError(f"worktree contains {KEEP_FILE}")


def remove_worktree(wt: Worktree) -> None:
    """Apply the same checks to planned removals and missing worktree metadata."""
    if wt.busy is not False or wt.locked or wt.classification not in DEFAULT_INCLUDE:
        raise RefusedError(f"cannot remove {wt.classification} worktree")
    if wt.has_uncommitted or wt.has_untracked_or_ignored or wt.has_unpushed:
        raise RefusedError("worktree has local changes or unpushed commits")
    if wt.prunable and os.path.lexists(wt.path):
        raise RefusedError("worktree path still exists")
    # A scan of a large tree can outlast a commit or a branch switch.
    matches = [r for r in worktree_records(wt.repo) if r["worktree"] == wt.path]
    if (len(matches) != 1 or matches[0].get("HEAD") != wt.head
            or matches[0].get("branch") != wt.branch or "locked" in matches[0]
            or ("prunable" in matches[0]) != wt.prunable):
        raise RefusedError("worktree changed during inspection")
    git_text(["worktree", "remove", "--", wt.path], cwd=wt.repo)


def _delete_branch(wt: Worktree) -> Optional[str]:
    branch = wt.branch
    if wt.classification != "merged-clean" or not branch:
        return None
    current = run_git(["rev-parse", "--verify", branch], cwd=wt.repo, check=False)
    if current.returncode or current.stdout.strip() != wt.head:
        return "branch changed since removal"
    short = branch.removeprefix("refs/heads/")
    proc = run_git(["branch", "-d", "--", short], cwd=wt.repo, check=False)
    if proc.returncode != 0:
        return f"git branch -d {short} failed: {proc.stderr.strip()}"
    return None


def _open_audit(archive_dir: str):
    if os.path.islink(os.path.normpath(archive_dir)):
        raise RefusedError("archive directory is a symbolic link")
    try:
        os.makedirs(archive_dir, mode=0o700, exist_ok=True)
    except OSError as exc:
        raise RefusedError(f"cannot create archive directory: {exc}") from exc
    return open_output(os.path.join(archive_dir, "audit.jsonl"), append=True)


def run_apply(
    plan_file: str,
    archive_dir: str,
    archive_max_file: int,
    archive_all: bool,
    drop_unarchived: bool,
    max_count: int,
    max_bytes: int,
    as_json: bool,
) -> int:
    plan = _load_plan(plan_file)
    busy_paths = collect_busy_paths_linux() if is_linux() else None
    results: List[dict] = []
    removed_count = 0
    removed_bytes = 0
    refused_any = False

    with _open_audit(archive_dir) as audit:
        for entry in plan["entries"]:
            path = entry["path"]
            if removed_count >= max_count:
                results.append({"path": path, "status": "skipped", "reason": "max-count reached"})
                continue

            record = {
                "path": path,
                "head": entry.get("head"),
                "branch": entry.get("branch"),
                "classification": entry.get("classification"),
                "archived": False,
                "archive_dir": None,
                "skipped_bytes": 0,
                "timestamp": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            }
            try:
                # Earlier entries may have taken time. Inspect only this path now.
                matches = gather_repo(
                    entry["repo"], plan.get("min_age_seconds", 0), busy_paths, only_path=path
                )
                if len(matches) != 1:
                    raise RefusedError("worktree no longer present at path")
                wt = matches[0]
                _check_entry(entry, wt)
                if removed_bytes + wt.size_bytes > max_bytes:
                    results.append({"path": path, "status": "skipped", "reason": "max-bytes reached"})
                    continue
                if entry.get("archive") and wt.classification in ARCHIVE_CLASSES:
                    directory, skipped = create_archive(
                        wt.plan_entry(), archive_dir, archive_max_file, archive_all,
                        wt.untracked_files, wt.ignored_files, drop_unarchived,
                    )
                    record.update(archived=True, archive_dir=directory,
                                  skipped_bytes=sum(item["bytes"] for item in skipped))
                    raise RefusedError(f"local work kept in place, archive at {directory}")
                remove_worktree(wt)
            except ArboristError as exc:
                refused_any = True
                record.update(action="refuse", reason=str(exc), status="refused")
            else:
                removed_count += 1
                removed_bytes += wt.size_bytes
                branch_error = _delete_branch(wt)
                record.update(
                    action="remove", status="ok", branch_error=branch_error,
                    branch_deleted=bool(
                        wt.branch and wt.classification == "merged-clean" and not branch_error
                    ),
                )
            results.append(record)
            audit.write(audit_line(record) + "\n")
            audit.flush()

    if as_json:
        print(json.dumps({
            "removed": removed_count, "removed_bytes": removed_bytes,
            "refused": refused_any, "results": results,
        }, indent=2))
    else:
        for r in results:
            if r["status"] == "ok":
                print(f"removed  {r['path']}")
            else:
                print(f"{r['status']}  {r['path']} ({r['reason']})")
    return 2 if refused_any else 0
