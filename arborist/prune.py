"""The ``arborist prune-meta`` command."""

from __future__ import annotations

import json
from typing import List

from .apply import remove_worktree
from .busy import collect_busy_paths_linux, is_linux
from .discovery import gather_repo
from .errors import ArboristError


def run_prune(repo_paths: List[str], apply: bool, as_json: bool) -> int:
    results = []
    refused = False
    busy_paths = collect_busy_paths_linux() if is_linux() else None
    for repo in repo_paths:
        lines = []
        for wt in gather_repo(repo, 0, busy_paths, prunable_only=True):
            if not apply:
                lines.append(f"missing  {wt.path}")
                continue
            try:
                remove_worktree(wt)
            except ArboristError as exc:
                refused = True
                lines.append(f"refused  {wt.path} ({exc})")
            else:
                lines.append(f"pruned  {wt.path}")
        results.append({"repo": repo, "dry_run": not apply, "output": "\n".join(lines)})

    if as_json:
        print(json.dumps(results, indent=2))
    else:
        for r in results:
            mode = "dry-run" if r["dry_run"] else "apply"
            print(f"[{r['repo']}] ({mode})")
            if r["output"]:
                print(r["output"])
    return 2 if refused else 0
