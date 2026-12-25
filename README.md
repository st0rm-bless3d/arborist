# Arborist

Safely find, classify, archive and remove stale git worktrees at scale.

AI coding agents and parallel agent runners create hundreds of git worktrees and
rarely clean them up. Arborist makes it safe to reclaim that space at the 500+
worktree scale, across one or many repositories, with a **plan-then-apply**
workflow and a **reversible archive**.

Arborist is read-only by default. The only command that changes anything is
`arborist apply <plan-file>`.

## Install

Requires Python 3.10+ and `git` on `PATH`. No third-party runtime dependencies.

```sh
pipx install git+https://github.com/st0rm-bless3d/arborist
```

The package named `arborist` on PyPI is a different project.

## Commands

### `arborist scan`

```sh
arborist scan                      # current repository, table output
arborist scan --repo ~/proj-a --repo ~/proj-b
arborist scan --json               # machine-readable
```

For every worktree (excluding the main one) it reports: path, branch, HEAD,
size on disk (and ignored-file bytes separately), last activity (max of newest
file mtime and last commit time), ahead/behind vs upstream or default branch,
merged-into-default-branch, lock state and reason, prunable (directory
missing), busy (a running process has its cwd or an open file inside the
worktree), and a classification.

### `arborist plan`

```sh
arborist plan -o plan.json
arborist plan --repo ~/proj-a --min-age 30d --max-count 20 --max-bytes 10G -o plan.json
arborist plan --include has-uncommitted has-unpushed -o plan.json
```

Writes a JSON plan listing worktrees to remove and, for each, whether it needs
an archive. Default `--include` is `merged-clean abandoned-clean
prunable-missing`. The classes `has-uncommitted`, `has-untracked-or-ignored`
and `has-unpushed` are only included when explicitly requested and always get
an archive. `busy` and `locked` (with a live or unknown PID) are never
included. A `.arborist-keep` file in a worktree root always protects it.

### `arborist apply`

```sh
arborist apply plan.json
arborist apply plan.json --archive-dir ./backups --archive-all
arborist apply plan.json --drop-unarchived
```

Re-checks every entry against live state (refusing any entry whose HEAD, dirty
state, busy state or path changed since the plan), then per entry: archives if
required, runs `git worktree remove`, and for `merged-clean` deletes the branch
with `git branch -d` (never `-D`). Every action is appended to
`<archive-dir>/audit.jsonl`.

An archive leaves out `node_modules`, `.venv`, `target` and files over
`--archive-max-file` (200 MB). `apply` refuses a worktree that holds any of
them and names them, unless you choose:

- `--archive-all` puts everything in the archive.
- `--drop-unarchived` deletes what is left out. `meta.json` lists each path with
  its size, and the audit log has the total.

A file that cannot be read always stops the removal.

### `arborist restore`

```sh
arborist restore ./arborist-archive/repo/name-20261206T043000123456
arborist restore ./arborist-archive/repo/name-... --path /new/location
```

Recreates a worktree from an archive: `git worktree add` at the saved ref,
applies the patch, extracts the tarball. An archive that would write outside the
worktree is refused.

### `arborist prune-meta`

```sh
arborist prune-meta              # dry-run: git worktree prune --verbose --dry-run
arborist prune-meta --apply      # actually prune stale metadata
```

## Classification

Exactly one class per worktree, first match wins:

1. `busy` — a running process has its cwd or an open file inside the worktree
   (or detection failed: unknown is treated as busy, fail closed).
2. `locked` — locked with a live or unknown PID.
3. `prunable-missing` — the worktree directory is gone.
4. `has-uncommitted` — tracked changes.
5. `has-untracked-or-ignored` — untracked or ignored files present.
6. `has-unpushed` — commits not reachable from any remote branch or the
   default branch.
7. `merged-clean` — HEAD is an ancestor of the default branch.
8. `abandoned-clean` — no changes, not merged, older than `--min-age`.
9. `clean` — no changes, not merged, younger than `--min-age`.

## Safety model

- Default is read-only. Only `apply` (and `prune-meta --apply`) mutate state.
- Worktrees are discovered from `git worktree list --porcelain`, never from a
  path convention.
- Worktrees are removed with `git worktree remove`. `--force --force` is used
  **only** for a locked worktree whose lock reason names a PID that is no
  longer running. Branches are deleted with `git branch -d` only.
- Process detection fails closed: if it cannot run, `busy` is `unknown` and the
  worktree is treated as busy. Without root it sees only your own processes, so
  a worktree that another user has open is not reported as busy.
- Archives are reversible, and `apply` refuses a worktree it cannot archive in
  full unless told otherwise: `tracked.patch` (`git diff HEAD --binary`),
  `untracked.tar.gz` (untracked + ignored files), and a `refs/arborist/...`
  ref keeping commits reachable.
- Per-run caps (`--max-count`, `--max-bytes`) limit how much one run removes.
- Exit codes: `0` ok, `1` error, `2` refused/unsafe.

## Prior art

- **[gh-reaper](https://github.com/ai-ecoverse/gh-reaper)** finds old worktrees
  across a machine by age and size and removes them.
- **[Worktrunk](https://github.com/max-sixty/worktrunk)** manages worktrees day to
  day.

Arborist is for the clean-up itself: it writes a plan you can read, archives
changes, untracked and ignored files and commits before it removes anything, and
can restore them.

## Development

```sh
python -m venv .venv && . .venv/bin/activate
pip install -e '.[test]'
pytest -q
```

## License

Apache-2.0. See [LICENSE](LICENSE).
