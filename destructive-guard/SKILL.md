---
name: destructive-guard
description: Use when installing or changing the PreToolUse guard that blocks destructive shell commands (rm -rf outside scratch dirs, git reset --hard, force pushes, git branch -D, git clean -f, stash drop, database resets, production-mutating platform CLI calls). The guard ships with its own vendored shell parser and one test file per rule, and is deployed as an immutable, root-owned release named directly in managed settings.
version: 0.1.0
author: Bernier LLC
---

# Destructive guard

A Claude Code `PreToolUse` hook on `Bash`. Exit 2 blocks the call and stderr tells the agent why.

- `scripts/destructive-guard.py`: the guard. `--selftest` runs its built-in cases.
- `scripts/vendored_pr_guard.py`: a pinned copy of `pr-merge-flow`'s shell parser. The guard loads only this copy, so a change to another skill cannot change what the guard allows.
- `tests/`: pytest suite, `pytest destructive-guard/tests`.

Work in progress: per-rule test files, the no-override rules, the release installer and CI are still to land.
