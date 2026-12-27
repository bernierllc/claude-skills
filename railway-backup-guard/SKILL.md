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

Wire the hook by hand until aec can express it. `hooks.json` is the declaration aec reads, but aec's `pre_tool_use` translation has no per-hook `matcher` or `onFailure`, and its generated command wrapper exits 0 with a warning when the script is missing. An `aec install` alone is therefore not a guard: do not rely on it.

Copy `scripts/railway-backup-guard.py` to a stable path and add this to the settings file of the scope you want guarded (`~/.claude/settings.json` for every project; aec itself writes `<repo>/.claude/settings.json`, which does not cover other repos):

```json
{"hooks": {"PreToolUse": [{"matcher": "Bash|mcp__railway__.*",
  "hooks": [{"type": "command", "timeout": 600, "onFailure": "block",
    "command": "python3 /absolute/path/railway-backup-guard.py"}]}]}}
```

Run the interpreter on the script directly, with no wrapper: a missing script then makes `python3` exit 2, which blocks the call. `onFailure` makes a crash, startup failure or timeout block too; it needs a Claude Code version that supports it (see the hooks reference, "block the action when a hook fails"). The script itself fails closed: every error it can catch exits 2.

The guard covers the `Bash` tool and the Railway MCP delete tools only. Shell commands run through any other tool (for example `PowerShell` on Windows) are not guarded; do not rely on this hook there, and verify the shell path and the MCP path separately when you use both.

Verify in the session you will rely on before trusting the guard. Settings can be ignored (for example when managed policy sets `allowManagedHooksOnly`, which skips user and project hooks), and `/hooks` shows what is loaded. Then run `python3 /absolute/path/railway-backup-guard.py --selftest`, and in that session ask the agent to run a harmless Railway delete against a project that does not exist: the call must be refused with a railway-backup-guard message. A delete that runs, or no message, means the guard is not wired.

Replacing a hook already installed outside a repository (for example `~/.claude/hooks/railway-backup-guard.py`) is a decision for the person who owns the machine: show them the diff against the installed file first.

Hardening still open in a follow-up slice: backups keyed by volume instance and environment, bucket deletes through an environment patch, and stdin-piped `railway api` bodies.

## Notes

- The hook sends no token anywhere but the Railway API host. Never print the token while debugging; report only whether each source is set.
