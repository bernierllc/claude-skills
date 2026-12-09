# Vendored hook scripts: four defects the nevar rollout runs into

Defect 1 hits repos that wire verification-writer without `docs/verification`; defect 2 repos that wire route-scanner with neither `src/app` nor `app`; defect 3 only Cursor hooks; defect 4 only nevar-mail.

Status: planned. Owner: the claude-skills cop (fix and release); aec (pin bump); each nevar repo's cop (re-vendor on its next `aec org apply`). Source: Cursor review of the 30 `chore(aec): vendor org skills and wire their hooks` PRs (AEC-REPO-HOOKS, 2026-12-09).

## Why now

agents-environment-config#250 makes `aec org apply` vendor hook-bearing skills into each repo and wire their hooks into `.claude/settings.json` and `.cursor/hooks.json`. The nevar rollout did that in 30 repos, so these script defects now run on every edit there, instead of only on machines that installed the skills globally with hooks dormant.

## Root cause, and what is not this plan's

The catalog's `verification-writer/hooks.json` already limits `vw-scan-on-edit` to repos with `docs/verification` and `vw-route-scan-on-edit` to repos with an app or routes directory, each with a `match` glob. Two aec gaps stop that from reaching the vendored wiring:

- aec checked `when` only at install time, after creating `docs/verification` empty, which git does not keep. agents-environment-config#250 (open, not yet released) re-checks `when` paths each time a shell-guarded hook runs (Claude, Gemini, git); until a release carrying it is re-applied, the vendored hooks still run unconditionally.
- aec does not render `match` (decision P1-D10), and Cursor commands are unguarded. Both are tracked in agents-environment-config `plans/2026-12-09-repo-hook-ownership-in-tracked-files.md` (on the unmerged agents-environment-config#250 branch `fix/org-apply-repo-hooks`), item 5.

The scripts must still fail quietly on their own: the Cursor hook and anything that runs them directly get no aec guard.

## Defects

### 1. `scan-versions.py` exits 1 when `docs/verification/` is missing (verification-writer)

`verification-writer/scripts/scan-versions.py` (the `not found` branch near line 530) prints `ERROR: docs/verification/ not found` and exits 1. 28 of the 30 nevar repos have no `docs/verification/`, so the hook reports an error after every edit wherever it is not guarded.

Fix: with `--quiet` (which only the hook passes; the hook also passes `--root .`, so `--root` does not tell a hook run apart), a missing verification directory means nothing to scan: exit 0 silently. Without `--quiet`, keep the error and exit 1. Test both.

### 2. `route-scanner.py` exits 1 when the repo has routes but no `app/` (verification-writer)

`verification-writer/scripts/route-scanner.py` (around line 211) only tries `src/app` and `./app`, while the hook's `when.repo_has_any` also accepts `pages`, `src/routes`, `src/pages`, `src/screens`, `src/views` and `templates`. nevar-fund has `src/routes` and no `app/`, so every edit prints `Error: ./app is not a directory` and exits 1.

Fix: narrow the hook's `when.repo_has_any` to `src/app` and `app`, and its `match` (`vw-route-scan-on-edit` in `hooks.json`) to `app/**` and `src/app/**` so the two agree once aec renders `match`, the only layout the scanner reads (it recognises Next.js App Router `page.*`/`route.*` files only, so walking `src/routes`, `templates` or `src/screens` would turn a loud error into a silently empty result). Other frameworks need their own scanners, a separate plan. With `--quiet` and no root present, exit 0 silently, with no summary on stderr (lines 237-242 print one today). Test a `src/routes`-only repo.

### 3. `sync-tests.js` never reads a Cursor payload (playwright-test-generator)

`playwright-test-generator/scripts/sync-tests.js` (around line 320) reads only `tool_input.file_path`. Cursor's `afterFileEdit` sends `file_path` at the top level, so the Cursor hook prints usage and exits 0: it never syncs. The Claude payload works.

Fix: read `tool_input.file_path`, falling back to the top-level `file_path`. Add a test with a recorded Cursor `afterFileEdit` payload.

### 4. The lossless layout-1 fold from nevar-mail#567 is not upstream (playwright-test-generator `scripts/lib/manifest.js`)

nevar-mail fixed its vendored copy in 5cf8b5fb6 (nevar-mail#567). When a stale layout-1 `items.json` sits next to layout-2 files, the fold merges the layout-1 IDs the layout-2 doc does not hold (reported as `idsMerged`) and verifies before writing. It also added read-only loads and ordered saves. Catalog 4.2.0 still drops those IDs (its source comment: "A 2.0 file always wins"). nevar-mail#1277 therefore keeps mail's own copy instead of re-vendoring 4.2.0, and the next `aec org apply` in mail would re-vendor 4.2.0 over it.

Fix: port #567's `manifest.js` change and its `manifest-layout.test.js` cases onto 4.2.0. Then nevar-mail re-vendors and drops its local divergence.

nevar-mail#1277 also keeps mail's base `verification-writer` scripts: 3.9.0's `scan-versions.py` imports `verification_paths.py`, which mail's `.claude/skills/*` ignore keeps out of git. Mail's re-vendor must commit `verification_paths.py` with it, and mail's `.gitignore` must un-ignore `!.claude/skills/verification-writer/` so a plain `git add` keeps new files (added in nevar-mail#1277).

## Done when

- One playwright-test-generator release and one verification-writer release carry the four fixes, with tests.
- aec pins that claude-skills commit.
- Each of the 30 nevar repos has re-vendored those releases (its cop runs `aec org apply` and merges the result), and nevar-mail's vendored copies equal the catalog's.

## Not in scope

The tracked-files ownership questions are covered by agents-environment-config `plans/2026-12-09-repo-hook-ownership-in-tracked-files.md` (on the unmerged agents-environment-config#250 branch `fix/org-apply-repo-hooks`) (stale template entries, tracked `.githooks` edits, gemini hooks while disabled, fresh-clone fail-open, `match` rendering and Cursor guards).
