---
name: arborist
description: Safely find, classify, archive and remove stale git worktrees. Run a read-only scan and plan first, show the plan to a human, and never apply without explicit approval.
---

# Arborist

Arborist safely finds, classifies, archives and removes stale git worktrees.
It is read-only by default; the only mutating command is `arborist apply`.

## How to use

1. Scan the repositories you care about (read-only):

   ```sh
   arborist scan --json
   arborist scan --repo /path/to/repo --repo /path/to/other --json
   ```

2. Produce a removal plan (read-only):

   ```sh
   arborist plan -o plan.json
   ```

3. **Show the plan to the human** and wait for explicit approval before
   proceeding. Never run `apply` without explicit human approval in the
   conversation.

4. Only after the human explicitly approves, apply the plan:

   ```sh
   arborist apply plan.json
   ```

## Rules

- Never run `arborist apply` without explicit human approval in the
  conversation.
- `arborist scan` and `arborist plan` are safe and read-only; run them freely.
- Never add `--drop-unarchived` unless the human has seen what it deletes.
- To undo a removal, use `arborist restore <archive-path>` from
  `<archive-dir>/<repo>/<worktree>-<timestamp>/`.
- A `.arborist-keep` file in a worktree root protects it from any plan.
