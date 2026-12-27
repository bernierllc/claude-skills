---
name: railway-backup-guard
description: Use when installing or changing the PreToolUse hook that blocks Railway service, volume and bucket deletes (MCP delete tools, railway CLI, GraphQL mutations) unless a verified local backup exists, or when a delete was refused with a railway-backup-guard message, including "blocked on an internal error" or "`railway api` failed". Ships the hook and its self-test.
version: 1.2.1
---

# railway-backup-guard

A Claude Code `PreToolUse` hook, in `scripts/railway-backup-guard.py`. Exit 2 blocks the call and stderr says why. `scripts/railway-backup-guard.py --selftest` runs its built-in cases.

## What it does

- Blocks `mcp__railway__delete-service`, `delete-volume` and `delete-bucket` unless a verified local backup of the data being deleted exists. A service delete needs `~/backups/railway/<project>/<env>/<service>/<date>/<file>`; a volume delete needs `~/backups/railway/<project>/<env>/volume-<volumeId>/<date>/<file>` (keyed by volume id, so a replacement volume on the same service never inherits an old backup); a bucket delete needs `~/backups/railway/<project>/<env>/bucket-<bucketId>/<date>/<file>.tar.gz` or `.tgz`, one per environment the delete covers (a bucket delete that names no environment needs every environment).
- Judges a backup by its record, not its file format. `scripts/railway-backup.py` (`postgres|redis|volume|bucket`) takes the backup and writes `<file>.json` (mode 600) holding kind, source ids, count, size, sha256 and created time, or `empty: true` with proof. The hook accepts a backup only when the kind fits the file suffix (`.dump` postgres, `.rdb` redis, `.tar.gz`/`.tgz` volume or bucket), sha256 and size match the file, count is above zero (or `empty: true` with proof), and the ids equal the ids being deleted.
- A postgres backup also carries `<file>.globals.sql` (`pg_dumpall --globals-only`: roles and grants) whose sha256 is in the record; the hook blocks without it. The writer refuses to certify a postgres instance when another database holds relations, routines, schemas, extensions, enum or domain types or large objects the dump does not cover (template1 included).
- A delete-volume call is checked against `volume-<id>` and the record ids `{volume_id}`. For a database volume run `railway-backup.py postgres|redis --for-volume-id <id>`; for a plain volume, `railway-backup.py volume` (add `--store <service> --service-id <id>` to back up a file-backed service for a service delete). A delete-service call is checked against the service store and the ids `{service_id, volume_ids}`.
- From Bash, allows only these `railway` subcommands: `whoami`, `status`, `logs`, `list`, `version`, `help`, `docs`, and `api` with an inline query holding no `mutation`. Any other `railway <word>` (and any flag before the subcommand) is blocked, with a pointer to the MCP delete tools; paths such as `~/backups/railway/...` are not commands. The rules below still apply on top of it.
- Blocks Bash lines that hold both `railway` and one of `delete`, `remove`, `rm`, GraphQL delete mutations, and backboard requests with file bodies.
- Reads the project with `railway api` to learn which services hold volumes. Any failure to read blocks the delete (fail closed). A service with no volume needs no backup, so deleting a stateless service passes.

## Credentials

The hook holds no token. `railway api` uses whatever login the Railway CLI on the machine has: `RAILWAY_API_TOKEN`, the config file, or a wrapper on `PATH` that injects a token (some machines run the CLI that way, so the config file stays empty). When the CLI is not logged in, the hook blocks with `` `railway api` failed `` or `` `railway api` returned an error``; run `railway whoami` to see why. The hook never prints the CLI's output, only the failure class.

The first release read the token itself and only from `user.accessToken`, building `"Bearer " + token` outside its error handling, so a config with a null token raised `TypeError` and blocked every checked delete with "blocked on an internal error". Reading through the CLI removes that code. The self-test runs the real `gql` against fake CLI scripts for success, non-zero exit, non-JSON, an errors array and empty data.

## Installing

The hook is installed outside any repository (`~/.claude/hooks/railway-backup-guard.py`) and wired in `~/.claude/settings.json` on `PreToolUse` for the three MCP delete tools and for `Bash`, with `"timeout": 600` and `"onFailure": "block"`. Without `onFailure: "block"` Claude Code lets the call through when the hook cannot start or is killed. `aec install skill railway-backup-guard` installs it from `hooks.json`, but aec does not yet write `onFailure`, so after an aec install add `"onFailure": "block"` to both entries by hand; the hook's own deadline (540 s, under the 600 s timeout) covers the timeout case, not a hook that cannot start. A delete must pass `staged: false` (Railway can default an omitted `staged` to true, and a staged delete applies later through `accept-deploy` with no re-check). The attached service's name sets a volume backup's format (a Redis export never clears a Postgres volume). Any Bash request carrying a GraphQL `mutation` to the Railway API is blocked, and so is a `railway api` call whose query comes from a file, stdin, a variable, a command substitution or a pipe into `railway api` (only an inline read query passes), since buckets and volumes can also be removed by an environment patch. Known limit: an unscoped bucket delete needs a backup for every environment, because the API read does not say where the bucket exists; pass `environmentId` to scope it. Replacing an installed hook is a decision for the person who owns the machine: show them the diff against the installed file first.

## Notes

- Never print a token while debugging; report only whether each source is set.
- Known limit: `railway-backup.py` does not check that `--url-env` points at the store named by the resource ids; a stale connection variable yields a record for the wrong store. Confirm the variable before backing up (tracked in `plans/2026-12-27-railway-backup-guard-skill-review-followups.md`, item 7). The same holds for `--source` of a volume or bucket backup: it is not tied to the resource, so point it at the real mount or download (item 8).
- The guard stops an agent's honest mistake. A deliberately hidden request (a script file, an encoded body) is out of its reach.
