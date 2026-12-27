---
name: railway-backup-guard
description: Use when installing or changing the PreToolUse hook that blocks Railway service, volume and bucket deletes (MCP delete tools, railway CLI, GraphQL mutations) unless a verified local backup exists, or when a delete was refused with a railway-backup-guard message, including "blocked on an internal error" or "no Railway user token". Ships the hook and its self-test.
version: 1.0.0
---

# railway-backup-guard

A Claude Code `PreToolUse` hook, in `scripts/railway-backup-guard.py`. Exit 2 blocks the call and stderr says why. `scripts/railway-backup-guard.py --selftest` runs its built-in cases.

## What it does

- Blocks `mcp__railway__delete-service`, `delete-volume` and `delete-bucket` unless a verified local backup of the data being deleted exists under `~/backups/railway/<project>/<env>/<service>/<date>/`.
- Blocks Bash lines that hold both the words `railway` and `delete`, GraphQL delete mutations, and backboard requests with file bodies.
- Reads the project from the Railway API to learn which services hold volumes. Any failure to read blocks the delete (fail closed).

## Credential lookup

The read uses the user token in the Railway CLI's own order: `RAILWAY_API_TOKEN`, then `user.accessToken` in `~/.railway/config.json`, then the legacy `user.token`. Empty and null values are skipped. When none is found the hook raises its `Unreadable` error and the block message says `no Railway user token`.

Version 1.0.0 fixes the first release's bug: it read only `user.accessToken` and built `"Bearer " + token` outside its error handling, so a config with a null token raised `TypeError` and blocked every checked delete with "blocked on an internal error". The self-test now pins null, empty and missing tokens.

## Installing

`hooks.json` declares the hook (`pre_tool_use`, `blocking: true`, a 600 s timeout) and runs `scripts/railway-backup-guard.py` through `aec run-script`. Install with `aec install skill railway-backup-guard`; aec writes the hook entry into the agent's settings. Check the written entry afterwards: it must be a blocking `PreToolUse` hook matching the Railway MCP delete tools and Bash. An entry that is missing, or one that lets the call proceed after a crash or timeout, leaves deletes unguarded.

Replacing a hook already installed outside a repository (for example `~/.claude/hooks/railway-backup-guard.py`) is a decision for the person who owns the machine: show them the diff against the installed file first.

Hardening still open in a follow-up slice: backups keyed by volume instance and environment, bucket deletes through an environment patch, and stdin-piped `railway api` bodies.

## Notes

- The hook sends no token anywhere but the Railway API host. Never print the token while debugging; report only whether each source is set.
