"""The ``arborist restore`` command."""

from __future__ import annotations

import json
import os
from typing import Optional

from .archive import load_meta, restore_archive


def run_restore(archive_path: str, target_path: Optional[str], as_json: bool) -> int:
    meta = load_meta(archive_path)
    restored = restore_archive(archive_path, target_path)
    result = {
        "restored_path": restored,
        "archive_path": os.path.abspath(archive_path),
        "branch": meta.get("branch"),
        "head": meta.get("head"),
        "classification": meta.get("classification"),
    }
    if as_json:
        print(json.dumps(result, indent=2))
    else:
        print(f"restored worktree at {restored}")
        if result["branch"]:
            print(f"branch: {result['branch']}")
        print(f"HEAD:   {result['head']}")
    return 0
