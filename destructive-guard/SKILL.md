---
name: destructive-guard
description: Use when installing or changing the PreToolUse guard that blocks destructive shell commands (rm -rf outside scratch dirs, git reset --hard, force pushes, git branch -D, git clean -f, stash drop, database resets, production-mutating platform CLI calls). The guard ships with its own vendored shell parser and one test file per rule, and is deployed as an immutable, root-owned release named directly in managed settings.
version: 0.2.0
author: Bernier LLC
---

# Destructive guard

A Claude Code `PreToolUse` hook on `Bash`. Exit 2 blocks the call and stderr tells the agent why.

- `scripts/destructive-guard.py`: the guard. `--selftest` runs its built-in cases.
- `scripts/vendored_pr_guard.py`: a pinned copy of `pr-merge-flow`'s shell parser. The guard loads only this copy, so a change to another skill cannot change what the guard allows.
- `tests/`: pytest suite, `pytest destructive-guard/tests`.

There is no override. Nothing written into a command (a comment, a marker, a timestamp) unblocks it: the block message asks the agent to have the user run the exact command themselves (`! <command>`). The one waiver is `data-ok: <reason>`, which clears only the check on removing a worktree that holds more than 10 MB of git-ignored data, and is logged.

- `MUTATION.md`: which test files fail when each rule's predicate is disabled (`tests/mutation_check.py --write` regenerates it).
- CI: `.github/workflows/destructive-guard.yml` on macOS, path-filtered to this directory. Do not make it a required check.

Work in progress: the release installer is still to land.
