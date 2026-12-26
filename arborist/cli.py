"""Command line interface for Arborist."""

from __future__ import annotations

import argparse
import sys
from typing import List, Optional

from . import __version__
from .apply import run_apply
from .errors import ArboristError, RefusedError
from .model import DEFAULT_INCLUDE
from .plan import run_plan
from .prune import run_prune
from .restore import run_restore
from .scan import run_scan
from .units import parse_bytes, parse_duration


def _repos(value: Optional[List[str]]) -> List[str]:
    if not value:
        return ["."]
    return value


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="arborist",
        description="Safely find, classify, archive and remove stale git worktrees.",
    )
    parser.add_argument("--version", action="version", version=f"arborist {__version__}")
    sub = parser.add_subparsers(dest="command", required=True, metavar="COMMAND")

    scan = sub.add_parser("scan", help="report every non-main worktree (read-only)")
    scan.add_argument("--repo", action="append", default=None, help="repository path (repeatable)")
    scan.add_argument("--min-age", default="7d", help="age threshold for 'abandoned-clean' (default 7d)")
    scan.add_argument("--json", action="store_true", help="emit JSON")

    plan = sub.add_parser("plan", help="write a removal plan to a JSON file (read-only)")
    plan.add_argument("--repo", action="append", default=None, help="repository path (repeatable)")
    plan.add_argument("--min-age", default="7d", help="age threshold for 'abandoned-clean' (default 7d)")
    plan.add_argument(
        "--include",
        nargs="+",
        default=None,
        help="classes to include. Local work can only be archived (default: merged-clean abandoned-clean prunable-missing)",
    )
    plan.add_argument("--max-count", type=int, default=50, help="max worktrees per plan (default 50)")
    plan.add_argument("--max-bytes", default="50G", help="max total bytes per plan (default 50G)")
    plan.add_argument("-o", "--output", required=True, help="plan file to write")
    plan.add_argument("--json", action="store_true", help="also print the plan as JSON to stdout")

    apply = sub.add_parser("apply", help="archive local work and remove clean, pushed worktrees")
    apply.add_argument("plan_file", help="plan.json produced by 'arborist plan'")
    apply.add_argument("--archive-dir", default="arborist-archive", help="archive root directory")
    apply.add_argument("--archive-max-file", default="200MB", help="max single file in archive (default 200MB)")
    apply.add_argument("--archive-all", action="store_true", help="archive node_modules/.venv/target and oversized files")
    apply.add_argument(
        "--drop-unarchived",
        action="store_true",
        help="omit skipped files from the archive and keep the worktree",
    )
    apply.add_argument("--max-count", type=int, default=50, help="max worktrees per run (default 50)")
    apply.add_argument("--max-bytes", default="50G", help="max total bytes per run (default 50G)")
    apply.add_argument("--json", action="store_true", help="emit JSON summary")

    restore = sub.add_parser("restore", help="recreate a worktree from an archive")
    restore.add_argument("archive_path", help="archive directory created by apply")
    restore.add_argument("--path", default=None, help="target path (default: original path)")
    restore.add_argument("--json", action="store_true", help="emit JSON")

    prune = sub.add_parser("prune-meta", help="check missing worktree metadata (dry-run unless --apply)")
    prune.add_argument("--repo", action="append", default=None, help="repository path (repeatable)")
    prune.add_argument("--apply", action="store_true", help="actually prune metadata")
    prune.add_argument("--json", action="store_true", help="emit JSON")

    return parser


def main(argv: Optional[List[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    try:
        if args.command == "scan":
            return run_scan(
                _repos(args.repo),
                parse_duration(args.min_age),
                args.json,
            )
        if args.command == "plan":
            return run_plan(
                _repos(args.repo),
                parse_duration(args.min_age),
                args.include or list(DEFAULT_INCLUDE),
                args.max_count,
                parse_bytes(args.max_bytes),
                args.output,
                args.json,
            )
        if args.command == "apply":
            return run_apply(
                args.plan_file,
                args.archive_dir,
                parse_bytes(args.archive_max_file),
                args.archive_all,
                args.drop_unarchived,
                args.max_count,
                parse_bytes(args.max_bytes),
                args.json,
            )
        if args.command == "restore":
            return run_restore(args.archive_path, args.path, args.json)
        if args.command == "prune-meta":
            return run_prune(_repos(args.repo), args.apply, args.json)
        parser.print_help()
        return 1
    except RefusedError as exc:
        print(f"arborist: refused: {exc}", file=sys.stderr)
        return 2
    except ArboristError as exc:
        print(f"arborist: error: {exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("arborist: interrupted", file=sys.stderr)
        return 130
    except BrokenPipeError:
        return 1


if __name__ == "__main__":
    sys.exit(main())
