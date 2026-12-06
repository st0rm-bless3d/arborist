# Changelog

All notable changes to Arborist are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and this project
adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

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
- `skills/arborist/SKILL.md` agent guidance: scan and plan, show the plan to a
  human, never `apply` without explicit approval.
