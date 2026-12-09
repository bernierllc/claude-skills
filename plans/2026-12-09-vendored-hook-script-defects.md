# Vendored hook scripts: three defects every nevar repo now runs

Status: planned. Owner: the claude-skills cop (fix and release); aec (pin bump); each nevar repo's cop (re-vendor on its next `aec org apply`). Source: Cursor review of the 30 `chore(aec): vendor org skills and wire their hooks` PRs (AEC-REPO-HOOKS, 2026-12-09).

## Why now

agents-environment-config#250 makes `aec org apply` vendor hook-bearing skills into each repo and wire their hooks into `.claude/settings.json` and `.cursor/hooks.json`. The nevar rollout did that in 30 repos, so these script defects now run on every edit there, instead of only on machines that installed the skills globally with hooks dormant.

## Defects

### 1. `scan-versions.py` exits 1 when `docs/verification/` is missing (verification-writer)

`verification-writer/scripts/scan-versions.py` (the `not found` branch near line 530) prints `ERROR: docs/verification/ not found` and exits 1. Its PostToolUse hook runs on every Edit/Write/MultiEdit, and 28 of the 30 nevar repos have no `docs/verification/`, so Claude shows a hook error after every edit and Cursor's `afterFileEdit` hook fails the same way.

Fix: as a hook (`--quiet`), a repo with no verification directory has nothing to scan: exit 0 silently. Keep the error for an explicit CLI run that names a root. Test both.

### 2. `sync-tests.js` never reads a Cursor payload (playwright-test-generator)

`playwright-test-generator/scripts/sync-tests.js` (around line 320) reads only `tool_input.file_path`. Cursor's `afterFileEdit` sends `file_path` at the top level, so the Cursor hook prints usage and exits 0: it never syncs. The Claude payload works.

Fix: read `tool_input.file_path`, falling back to the top-level `file_path`. Add a test with a recorded Cursor `afterFileEdit` payload.

### 3. The lossless layout-1 fold from nevar-mail#567 is not upstream (playwright-test-generator `scripts/lib/manifest.js`)

nevar-mail fixed its vendored copy in 5cf8b5fb6 (nevar-mail#567). When a stale layout-1 `items.json` sits next to layout-2 files, the fold merges the layout-1 IDs the layout-2 doc does not hold (reported as `idsMerged`) and verifies before writing. It also added read-only loads and ordered saves. Catalog 4.2.0 still has "an existing layout-2 file always wins", which drops those IDs. nevar-mail#1277 therefore keeps mail's own copy instead of re-vendoring 4.2.0, and the next `aec org apply` in mail would re-vendor 4.2.0 over it.

Fix: port #567's `manifest.js` change and its `manifest-layout.test.js` cases onto 4.2.0. Then nevar-mail re-vendors and drops its local divergence.

## Done when

- One playwright-test-generator release and one verification-writer release carry the three fixes, with tests.
- aec pins that claude-skills commit.
- nevar-mail's vendored copy equals the catalog's.

## Not in scope

The tracked-files ownership questions are covered by agents-environment-config `plans/2026-12-09-repo-hook-ownership-in-tracked-files.md` (stale template entries, tracked `.githooks` edits, gemini hooks while disabled, fresh-clone fail-open).
