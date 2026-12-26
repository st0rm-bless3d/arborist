# Arborist

Find and remove old Git worktrees across repositories.

- `scan` and `plan` leave worktrees in place.
- `apply` removes only clean worktrees whose commits are on a remote-tracking branch.
- A lock, an open file or a `.arborist-keep` file prevents removal.

```sh
pipx install git+https://github.com/st0rm-bless3d/arborist
```

Requires Python 3.10+ and Git with `git worktree list --porcelain -z`.
There are no other runtime dependencies. `arborist` on PyPI is a different project.

## Use

```sh
arborist scan --repo ~/proj-a --repo ~/proj-b
arborist plan --min-age 30d -o plan.json
arborist apply plan.json
arborist restore "$archive" --path ~/restored
arborist prune-meta --apply
```

Arborist uses local remote-tracking refs. Fetch first if they may be stale.
A commit merged only into a local default branch still counts as unpushed.
Use plans you trust. Each entry names the repository and path to change.

| Option | Effect |
|---|---|
| `scan --json` | Machine-readable output |
| `plan --include has-uncommitted has-untracked-or-ignored has-unpushed` | Plan archives for local work |
| `plan --max-count 20 --max-bytes 10G` | Limit one run |
| `apply --archive-dir DIR` | Default `./arborist-archive` |
| `apply --archive-all` | Include `node_modules`, `.venv`, `target` and files over 200 MB |
| `apply --drop-unarchived` | Omit excluded content from the archive |
| `restore --path DIR` | Restore into another directory |

When a plan includes local work, `apply` writes the requested archive, keeps
the original worktree and returns 2. Use the printed directory as `$archive`
for `restore`. If files would be left out, choose
`--archive-all` or `--drop-unarchived` to create the archive.

Restore only trusted archives. Their metadata chooses a repository and a
default destination. The untracked files in an archive cannot overwrite
checked-out files or Git metadata. Restore preserves symbolic links without
following them.

`prune-meta` lists missing worktrees. With `--apply`, it checks each one
before removing metadata. Staged changes, an unreadable index or unpushed
commits prevent removal.

## Classes

First match wins. The default plan takes `merged-clean`, `abandoned-clean` and `prunable-missing`.

| Class | Meaning |
|---|---|
| `busy` | A process uses it, or that could not be checked |
| `locked` | Git worktree lock, including one with an expired PID |
| `prunable-missing` | Folder is gone or Git marked the worktree prunable |
| `has-uncommitted` | Tracked changes or paths hidden by skip-worktree or assume-unchanged |
| `has-untracked-or-ignored` | Local files outside the index |
| `has-unpushed` | No remote-tracking branch contains the commit |
| `merged-clean` | Merged. Arborist also attempts `git branch -d` |
| `abandoned-clean` | Unmerged, older than `--min-age` |
| `clean` | Unmerged, younger |

`apply` checks every entry again and refuses what changed since the plan.
Without root, `busy` sees only your own processes.
Exit code 0 means success, 1 means error and 2 means a removal was refused.

## Development

`pip install -e '.[test]'`, `pytest -q`

## License

[Apache-2.0](LICENSE)
