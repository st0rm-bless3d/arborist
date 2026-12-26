# Changelog

All notable changes to Arborist are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and this project
adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [0.2.1] - 2026-12-25

### Fixed

- `apply` keeps worktrees with local changes, untracked or ignored files,
  unpushed commits or a Git lock. Explicit archive requests still create
  archives and report the refused removal with exit code 2.
- `prune-meta --apply` and `apply` keep missing worktree metadata when the
  index has staged changes or the commit is missing from remote-tracking refs.
- Plans and audit logs refuse linked output files. A rename in Git status
  no longer adds an unrelated path to an archive.
- Archive directories are private. Restore accepts relative archive paths
  and rejects damaged tar files, links into the checkout and attempts to
  replace existing files or Git metadata.
- CI requests read-only repository access and removes checkout credentials
  before installing dependencies and running tests.

## [0.2.0] - 2026-12-25

### Fixed

- `apply` deleted content that the archive leaves out (`node_modules`, `.venv`,
  `target`, files over `--archive-max-file`) without saying so. It now refuses
  the worktree and names the content. `--drop-unarchived` allows it.
- `apply` went on when a file could not be read or was a link to a directory
  inside an ignored directory. Links are archived; an unreadable file stops the
  removal.
- `restore` could write outside the worktree from a crafted archive.
- The busy check resolves each open path once, not once per worktree.

### Added

- `meta.json` lists what an archive leaves out, and the audit log has the total.

## [0.1.0] - 2026-12-06

### Added

- `arborist scan`: report every non-main worktree (path, branch, HEAD, size,
  ignored bytes, last activity, ahead/behind, merged, lock state, prunable,
  busy) with a fail-closed busy check and an exact-one classification.
- `arborist plan`: read-only removal plan with `--min-age`, `--include`,
  `--max-count`, `--max-bytes`, and a `.arborist-keep` sentinel.
- `arborist apply`: re-checks every entry against live state, archives when
  required (`tracked.patch`, `untracked.tar.gz`, `refs/arborist/...` ref),
  removes with `git worktree remove`, deletes merged branches with
  `git branch -d`, and appends a JSONL audit log.
- `arborist restore`: recreates a worktree from an archive.
- `arborist prune-meta`: wraps `git worktree prune` (dry-run by default).
- Package layout installable with `pipx install .`, Apache-2.0 license,
  pytest suite, and GitHub Actions CI (Python 3.10 and 3.12).
