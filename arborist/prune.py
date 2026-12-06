"""The ``arborist prune-meta`` command."""

from __future__ import annotations

import json
from typing import List, Optional

from .git import git_text


def run_prune(repo_paths: List[str], apply: bool, as_json: bool) -> int:
    results = []
    for repo in repo_paths:
        args = ["worktree", "prune", "--verbose"]
        if not apply:
            args.insert(2, "--dry-run")
        out = git_text(args, cwd=repo)
        results.append({"repo": repo, "dry_run": not apply, "output": out.strip()})

    if as_json:
        print(json.dumps(results, indent=2))
    else:
        for r in results:
            mode = "dry-run" if r["dry_run"] else "apply"
            print(f"[{r['repo']}] ({mode})")
            if r["output"]:
                print(r["output"])
    return 0
