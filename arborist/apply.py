"""The ``arborist apply`` command: the only command that mutates anything."""

from __future__ import annotations

import json
import os
import time
from typing import Dict, List, Optional

from .archive import audit_line, create_archive
from .busy import collect_busy_paths_linux, is_linux
from .discovery import gather_repo, status_files
from .errors import ArboristError, RefusedError
from .git import git_text, run_git
from .model import Worktree


def _load_plan(plan_file: str) -> dict:
    if not os.path.isfile(plan_file):
        raise ArboristError(f"plan file not found: {plan_file}")
    with open(plan_file, "r", encoding="utf-8") as fh:
        plan = json.load(fh)
    if not isinstance(plan, dict) or not isinstance(plan.get("entries"), list):
        raise ArboristError(f"invalid plan file: {plan_file}")
    return plan


def _changed_reason(entry: dict, fresh: Worktree) -> Optional[str]:
    if fresh.head != entry.get("head"):
        return "HEAD changed since plan"
    if fresh.busy != entry.get("busy"):
        return "busy state changed since plan"
    if fresh.has_uncommitted != entry.get("has_uncommitted"):
        return "tracked changes appeared or disappeared since plan"
    if fresh.has_untracked_or_ignored != entry.get("has_untracked_or_ignored"):
        return "untracked/ignored files appeared or disappeared since plan"
    if fresh.has_unpushed != entry.get("has_unpushed"):
        return "unpushed commits appeared or disappeared since plan"
    if fresh.effectively_locked:
        return "worktree is now locked with a live or unknown PID"
    if fresh.prunable != entry.get("prunable", False):
        return "worktree prunable state changed since plan"
    return None


def _remove_worktree(entry: dict, fresh: Worktree) -> None:
    dirty = fresh.has_uncommitted or fresh.has_untracked_or_ignored
    if fresh.force_removable_locked:
        args = ["worktree", "remove", "--force", "--force", entry["path"]]
    elif dirty:
        args = ["worktree", "remove", "--force", entry["path"]]
    else:
        args = ["worktree", "remove", entry["path"]]
    git_text(args, cwd=entry["repo"])


def _delete_branch(entry: dict) -> Optional[str]:
    branch = entry.get("branch")
    if entry.get("classification") != "merged-clean" or not branch:
        return None
    short = branch[len("refs/heads/") :] if branch.startswith("refs/heads/") else branch
    proc = run_git(["branch", "-d", short], cwd=entry["repo"], check=False)
    if proc.returncode != 0:
        return f"git branch -d {short} failed: {proc.stderr.strip()}"
    return None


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
    entries: List[dict] = plan["entries"]

    os.makedirs(archive_dir, exist_ok=True)
    audit_path = os.path.join(archive_dir, "audit.jsonl")

    if is_linux():
        busy_paths = collect_busy_paths_linux()
    else:
        busy_paths = None

    # Gather fresh state once per repository.
    fresh_by_repo: Dict[str, Dict[str, Worktree]] = {}
    for entry in entries:
        repo = entry.get("repo")
        if not repo:
            continue
        if repo not in fresh_by_repo:
            try:
                wts = gather_repo(repo, 0.0, busy_paths)
            except ArboristError:
                wts = []
            fresh_by_repo[repo] = {
                os.path.realpath(wt.path): wt for wt in wts
            }

    results: List[dict] = []
    removed_count = 0
    removed_bytes = 0
    refused_any = False

    for entry in entries:
        if removed_count >= max_count:
            results.append({"path": entry["path"], "status": "skipped", "reason": "max-count reached"})
            continue

        reason = None
        fresh = fresh_by_repo.get(entry.get("repo"), {}).get(
            os.path.realpath(entry["path"])
        )
        if fresh is None:
            reason = "worktree no longer present at path"
        else:
            reason = _changed_reason(entry, fresh)

        if reason is not None:
            refused_any = True
            record = {
                "action": "refuse",
                "path": entry.get("path"),
                "head": entry.get("head"),
                "classification": entry.get("classification"),
                "reason": reason,
                "status": "refused",
                "timestamp": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            }
            results.append(record)
            with open(audit_path, "a", encoding="utf-8") as fh:
                fh.write(audit_line(record) + "\n")
            continue

        # Byte cap (never exceed it mid-run).
        size = entry.get("size_bytes", 0) or 0
        if removed_bytes + size > max_bytes:
            results.append({"path": entry["path"], "status": "skipped", "reason": "max-bytes reached"})
            continue

        archive_dir_entry = None
        skipped: List[dict] = []
        branch_error = None
        try:
            if entry.get("archive"):
                # List the files now: earlier entries may have taken a while.
                untracked, ignored, _ = status_files(entry["path"])
                archive_dir_entry, skipped = create_archive(
                    entry,
                    archive_dir,
                    archive_max_file,
                    archive_all,
                    untracked_files=untracked,
                    ignored_files=ignored,
                    drop_unarchived=drop_unarchived,
                )
            _remove_worktree(entry, fresh)
            branch_error = _delete_branch(entry)
        except ArboristError as exc:
            refused_any = True
            record = {
                "action": "refuse",
                "path": entry.get("path"),
                "head": entry.get("head"),
                "classification": entry.get("classification"),
                "reason": str(exc),
                "status": "refused",
                "timestamp": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            }
            results.append(record)
            with open(audit_path, "a", encoding="utf-8") as fh:
                fh.write(audit_line(record) + "\n")
            continue

        removed_count += 1
        removed_bytes += size
        record = {
            "action": "remove",
            "path": entry.get("path"),
            "head": entry.get("head"),
            "branch": entry.get("branch"),
            "classification": entry.get("classification"),
            "archived": bool(archive_dir_entry),
            "archive_dir": archive_dir_entry,
            "skipped_bytes": sum(item["bytes"] for item in skipped),
            "branch_deleted": branch_error is None and entry.get("classification") == "merged-clean",
            "branch_error": branch_error,
            "status": "ok",
            "timestamp": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        }
        results.append(record)
        with open(audit_path, "a", encoding="utf-8") as fh:
            fh.write(audit_line(record) + "\n")

    summary = {
        "removed": removed_count,
        "removed_bytes": removed_bytes,
        "refused": refused_any,
        "results": results,
    }
    if as_json:
        print(json.dumps(summary, indent=2))
    else:
        for r in results:
            status = r.get("status")
            if status == "ok":
                print(f"removed  {r['path']}")
            elif status == "refused":
                print(f"refused  {r['path']} ({r.get('reason')})")
            else:
                print(f"skipped  {r['path']} ({r.get('reason')})")

    return 2 if refused_any else 0
