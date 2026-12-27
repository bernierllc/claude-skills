---
status: planned
owner: agents-environment-config maintainers
---

# railway-backup-guard: skill-review findings tracked past PR 250

Found by the skill-reviewer pass on PR 250 (head 3463f03). Fixed in PR 250: command-position `railway` match (a path or branch named `railway-backup-guard` no longer blocks), unknown `serviceId` blocks. The rest is tracked here; slice 2 of `agents-environment-config/plans/2026-12-27-railway-backup-guard-redesign.md` (backup record written by a script) removes items 1 and 2 by construction.

1. Postgres `.dump` verification has no selftest case (data dump, schema-only, truncated); a missing `pg_restore` reads as "internal error". Cover with a fixture skipped when `pg_dump` is absent, and say "pg_restore not installed".
2. A tarball or generic-store backup is not checked for content (an empty tar passes `gzip -t`). Fixed by the slice 2 record (counts taken at backup time).
3. `hooks.json` has no matcher or `onFailure`, so an `aec install` runs the hook on every tool and fails open. Needs the aec hooks schema to support both; until then SKILL.md says to edit settings.json by hand.
4. Scope: `delete-service-backup`, `restore-service-backup`, `restore-database-to-time`, `delete-sandboxes` and a renamed MCP server prefix are unguarded. Decide guard or document as limits.
5. Style: split SKILL.md Installing and Limits, drop release history, drop the hard-coded "Matt" text from stderr, add `author`.
6. CI: `railway-backup-guard/tests` runs through `scripts/test_skill_selftests.py` because pushing a `ci.yml` step needs a token with `workflow` scope. Move it to its own CI step when one is available.
7. Slice 2 follow-up (Codex round 6): the backup script trusts the operator that the connection URL and the resource ids name the same store, so a stale URL variable could produce a record labeled for another service or volume. The fix is to resolve the URL host against the service (or volume) through the Platform API before writing the record. Needs a design decision on how the host maps to a service id; until then this is a known limit of the record, stated in SKILL.md.
9. Codex round 13 (P2): the postgres writer certifies an instance when every other database holds no objects, but the dump and `pg_dumpall --globals-only` do not preserve those databases' own definitions (owner, database-level grants, settings). An intentionally empty extra database is lost on restore. The fix is to capture `CREATE DATABASE` plus its owner, grants and `ALTER DATABASE ... SET` settings (from `pg_database`, `pg_db_role_setting`) into the globals file, or to refuse certification while any extra database exists. Needs a decision on which; stated as a known limit in SKILL.md.
8. Same class (skill review of 44446c0): `--source` of a volume or bucket backup is not tied to the volume or bucket either, so `--source` pointing at an empty or unrelated directory yields a valid record (including `empty: true` with proof) for a populated volume. Also `os.walk` counts only files, so a source holding only symlinked directories records `empty: true`. The fix is the same Platform API resolution as item 7 (mount path or bucket identity from the API), and counting directory entries and symlinks as content for the empty proof.
