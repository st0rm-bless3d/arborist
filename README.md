# Arborist

Cleans up old git worktrees across repositories: scan, plan, apply, restore.

- `scan` and `plan` change nothing
- Uncommitted work, untracked files and unpushed commits are archived first and can be restored
- Skips worktrees that are in use or locked, and any with a `.arborist-keep` file

```sh
pipx install git+https://github.com/st0rm-bless3d/arborist
```

Python 3.10+, git, no other dependencies. `arborist` on PyPI is a different project.

## Use

```sh
arborist scan --repo ~/proj-a --repo ~/proj-b
arborist plan --min-age 30d -o plan.json
arborist apply plan.json
arborist restore ./arborist-archive/<repo>/<name>
arborist prune-meta --apply        # git worktree prune
```

| Option | |
|---|---|
| `scan --json` | Machine-readable |
| `plan --include has-uncommitted has-unpushed` | Also plan these classes; always archived |
| `plan --max-count 20 --max-bytes 10G` | Limit one run |
| `apply --archive-dir DIR` | Default `./arborist-archive` |
| `apply --archive-all` | Also archive `node_modules`, `.venv`, `target` and files over 200 MB |
| `apply --drop-unarchived` | Delete those without an archive |
| `restore --path DIR` | Restore somewhere else |

Without `--archive-all` or `--drop-unarchived`, a worktree that holds such files is refused.

## Classes

First match wins. The default plan takes `merged-clean`, `abandoned-clean` and `prunable-missing`.

| Class | |
|---|---|
| `busy` | A process uses it, or that could not be checked |
| `locked` | Lock with a live or unknown PID |
| `prunable-missing` | Folder is gone |
| `has-uncommitted` | Changed files |
| `has-untracked-or-ignored` | |
| `has-unpushed` | Commits on no remote or default branch |
| `merged-clean` | Merged; its branch is deleted too (`git branch -d`) |
| `abandoned-clean` | Unmerged, older than `--min-age` |
| `clean` | Unmerged, younger |

`apply` checks every entry again and refuses what changed since the plan. Without root, `busy` sees only your own processes. Exit codes: `0` ok, `1` error, `2` refused.

## Development

`pip install -e '.[test]'`, `pytest -q`

## License

[Apache-2.0](LICENSE)
