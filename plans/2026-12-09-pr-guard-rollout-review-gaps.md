---
status: planned
owner: the claude-skills cop (fix and release); aec pins; each nevar cop re-vendors
priority: P1
---

# pr-merge-flow guard: gaps the nevar rollout review found (1.8.1)

Status: planned. Owner: the claude-skills cop (fix and release); aec (pin bump); each nevar repo's cop (re-vendor on its next `aec org apply`). Priority: P1, because item 1 blocks every nevar promotion into `main`; Program Cop · nevar.io is ruling on 1.8.1 against a 1.6.6 rollback.

Source: Cursor review of nevar-index#17 at c691601 (vendored pr-merge-flow 1.8.0, byte-identical to claude-skills `main` at a8535f9), 2026-12-09, in a network-jailed fixture with a stub `gh` that logs every call. Each finding below was reproduced against the vendored `pr-guard.py`; none of them was introduced by the nevar PRs. A second Cursor review (of this plan, on claude-skills#222) re-ran every probe and sorted the findings into the new ones below and those other plans already own.

## Why now

agents-environment-config#250 makes `aec org apply` vendor pr-merge-flow into each repo and wire `pr-guard.py` as a `PreToolUse` hook. The nevar rollout already put 1.8.0 on nevar-api, nevar-integrations and nevar-fund `staging`, and ten more PRs carry it. So these gaps are now each repo's merge guard, not only a global hook.

## Items

### 1. `check-guard-freshness.py` is not shipped, so every promotion into main is refused (release blocker)

`pr-guard.py` `stale_guard()` (near line 1157) runs `FRESHNESS_SCRIPT = Path(__file__).with_name("check-guard-freshness.py")` (line 1153) on every merge into main and refuses when the file is missing. Its comment (lines 1150-1152) says it is "vendored byte-identical from a released aec tag next to this file; absent until a released tag carries it". aec v2.59.0 (commit `24f665e`) now carries `scripts/check-guard-freshness.py` (blob `7756e4226e73f837a337bb9791cf5f6308c0dbab`, stdlib only, standalone), but `pr-merge-flow/scripts/` on `main` holds only `pr-guard.py`. Every repo with 1.8.0 refuses its next `staging` → `main` promotion with "check-guard-freshness.py is not vendored next to pr-guard.py". Program Cop already rolled nevar-mail's email_demo copy back to 1.6.6 after this blocked nevar-mail#1273.

Fix:

- Vendor the file byte-identical from aec v2.59.0 into `pr-merge-flow/scripts/`, and change the comment at lines 1150-1152 to name that tag and blob.
- Parity test, no network: `git hash-object pr-merge-flow/scripts/check-guard-freshness.py` equals `7756e4226e73f837a337bb9791cf5f6308c0dbab`. A later aec release changes the pin, the comment and the test in one commit.
- A test runs `stale_guard` against the vendored script with a recorded fresh and a recorded stale guard attempt.
- Update the stand-in comment at `tests/test_pr_guard.py:120` ("not vendored yet"), and re-check the not-vendored test at `:1296-1302`: it must still pass by removing the file in its fixture, not by the file being absent from the skill.
- Release 1.8.1.

### 2. A merge through `gh api` passes with no local feedback (P1, local half only)

`merge_calls()` (lines 747-755) yields only `gh pr merge`. `gh api -X PUT repos/<o>/<r>/pulls/<n>/merge` and `gh api graphql` with `mergePullRequest` or `enablePullRequestAutoMerge` (the `--auto` merge rule 4, lines 19-22, exists to stop) pass `pr-guard.py`, and review-gate's `merge-guard.py` passes them too.

**Enforcement is not this plan's.** `docs/superpowers/plans/2026-11-17-api-merge-guard.md` owns it: a repository ruleset requiring `Review Gate` on `main` and `staging`, which needs Matt's authorization per repo. That plan keeps the client hooks as fast local feedback only, and a text matcher can never be the boundary. This item gives pr-guard that local feedback for the API shapes, so an agent whose `gh pr merge` was just refused gets the same refusal on its next try instead of a silent merge. It does not close the gap, and the nevar rollout report says so.

Fix, fail closed. Two rounds of review found merge shapes that a list of endpoint spellings missed (`/graphql` and the full `https://api.github.com/graphql` URL, which gh sends as a working GraphQL request; `repos/o/r/merges`, which merges a branch with no pull request; the `mergeBranch` mutation; a `#` fragment that Go's URL parser drops). So the rule matches tokens, not endpoints:

- **Method.** Resolve the effective method the way `plans/pr-guard-shell-parsing-design.md` (line 82) specifies: the last `-X`/`--method` wins in every spelling (`-X PUT`, `-XPUT`, `--method=PUT`, `-X GET -XPUT` is a PUT). With no method flag, `-f`/`-F`/`--field`/`--raw-field`/`--input` make it a POST, as `gh` does. A GET is always allowed.
- **Merge token.** Refuse a non-GET `gh api` call when any of its words (the path and every field name and value) contains `merge` or `enqueue`, case-insensitively. That covers `pulls/<n>/merge` in any spelling, `repos/<o>/<r>/merges`, `merge-upstream`, and the `mergePullRequest`, `mergeBranch`, `enablePullRequestAutoMerge` and `enqueuePullRequest` mutations, whatever the endpoint is called.
- **Unreadable request.** Refuse a non-GET `gh api` call the guard cannot read in full:
  - a path containing `#`, `%`, `//`, `/./` or `/../`;
  - a path that is not a literal word, unless its last segment is a literal word and the path has no `..` (so `gh api -X POST "repos/$REPO/issues/$N/comments" -f body=ok` stays allowed, as `pr-merge-flow/SKILL.md:82` handles it today);
  - a field value read from a file or stdin (`-F x=@file`, `-F query=@-`), `--input`, or a value built from a variable or command substitution (`-f query="$(cat q.graphql)"`, `"mutation{${q}Request…}"`).
- **Stated cost.** The last rule refuses GraphQL reads that load their query from a file or a variable (`gh api graphql -F query=@q.graphql`). The workaround is a literal query in the command. Before release, measure how often the corpus `tokenizer-first-merge-guard.md` uses hits this rule and state the number in the release notes, as that plan does for its own false refusals (line 99).
- **No override.** There is no merge override comment today (the only marker is `codex-review-ok`, lines 174 and 1472), and this item adds none: an API merge gets no escape hatch that `gh pr merge` lacks.
- **Tests:**
  - refused: `gh api -X PUT repos/o/r/pulls/17/merge`, the same with `?x=1`, a trailing `/`, a `#` and `%6Derge`; `gh api repos/o/r/merges -f base=main -f head=staging`; `gh api -X POST /graphql -f query='mutation{mergePullRequest(…)}'` and the full-URL spelling; a literal `mergeBranch`; `gh api graphql -F query=@-`; `p=…; gh api -X PUT "$p"`;
  - allowed: `gh api repos/o/r/pulls/17` (a read), `gh api -X GET repos/o/r/pulls/17/merge`, a literal `gh api graphql -f query='query{…}'` with no merge token, and `gh api -X POST "repos/$REPO/issues/$N/comments" -f body=ok`.

`curl` and other HTTP clients stay outside every client hook (api-merge-guard's surface 3).

### 3. A Cursor shell payload is never read (P2)

Cursor's `beforeShellExecution` sends `command` at the top level of the payload. Both guards miss it: `pr-guard.py` `main()` (lines 1598-1604) reads only `tool_input.command`, `tool_input.cmd` and `input.command`, and `merge-guard.py` reads the same keys, so each exits 0 on a Cursor-shaped payload. Cursor's `preToolUse` already sends `tool_input.command`, which both read.

Fix, in both guards: read a top-level `command` as well. Tests:

- a recorded `beforeShellExecution` payload, refused;
- a recorded `preToolUse` payload, refused;
- an allowed merge on pr-guard's notes path, sent as a Cursor payload, is allowed. Cursor's hooks docs (https://cursor.com/docs/agent/hooks) say exit 2 blocks, and so does an exit-0 reply that does not match the hook's schema. pr-guard's notes path prints Claude Code's `hookSpecificOutput` today, which has no `permission` field. So for a Cursor-shaped payload (a top-level `command`), the notes path prints `{"permission": "allow", "agentMessage": <the notes>}` instead, and the test asserts that reply and rc 0.

The same docs contradict `plans/2026-11-21-tokenizer-first-merge-guard.md:149` ("Cursor has no exit-code deny"), and its line 148 (both guards read only `tool_input`/`input` `command`/`cmd`) is stale once this item lands. This item's PR corrects both lines.

The wiring half is aec's, in agents-environment-config `plans/2026-12-09-repo-hook-ownership-in-tracked-files.md` (on the unmerged agents-environment-config#250 branch), under "give Cursor the same script". aec maps no guard to Cursor `beforeShellExecution`, so nevar repos' `.cursor/hooks.json` runs only `afterFileEdit`.

### 4. False refusals (nits)

- An uppercase 40-hex `--match-head-commit` is refused, though GitHub accepts either case. Fix: compare case-insensitively. Test it.
- `gh pr merge --help` is refused by both guards (merge-guard says "could not resolve PR from merge selector"). Fix, in both: allow a `gh pr merge` whose only flag is `--help`/`-h`. Test it in each.

## Owned by other plans (not fixed here)

The review reproduced these on 1.8.0. Each owner already decides the fix, so this plan only records that the rollout hit them:

| Finding | Owner |
|---|---|
| `<<` inside `$(( … ))` hides the following lines from both guards, and bash runs them | `plans/2026-11-22-pr-guard-fail-closed-tokenizer.md`; `plans/2026-11-21-tokenizer-first-merge-guard.md:99` denies a shift in `$((1<<2))` as a stated cost |
| Wrappers missing from `WRAPPERS` (line 59): `stdbuf`, `setsid`, `watch`, `find -exec`, `caffeinate`, `arch`, `script`, git aliases, `python3 -c` | `plans/2026-11-21-tokenizer-first-merge-guard.md:101` (Rule A list) and R2. Its line 118 rules that pr-guard does not apply R3, so pr-guard gets no commit-message or mention denials. String-built merges (`os.system("gh pr "+"mer"+"ge …")`) pass merge-guard too; only the server-side ruleset closes them |
| Input that is not JSON exits 0 (`main()` at line 1588, `except ValueError` at 1596) | `plans/2026-11-21-tokenizer-first-merge-guard.md:147` ("Unreadable hook input denies") |
| `SELECTOR_MENTION` (line 1294) refuses text that only names a selector: `git commit -m 'fix GH_REPO handling in gh pr merge docs'`, `git commit -m 'gh: merge HOME page'` | Row 7245150282 in `plans/2026-11-29-routed-guard-findings-batch.md:23` (exempt only proven non-merge calls from `selector_risk`). Its only test is a `gh pr create --title` case, so this plan's PR adds a line there asking that row to test both `git commit -m` shapes too |

## Done when

- pr-merge-flow 1.8.1 ships item 1 with its tests, and aec pins that claude-skills commit. Every nevar repo re-vendors 1.8.1 through its cop, and a dry-run promotion payload passes the freshness step against a recorded fresh guard attempt.
- A later release carries items 2 to 4, each with the tests named above. Item 2 ships before the next nevar re-vendor after 1.8.1.

## Not in scope

The server-side ruleset (`docs/superpowers/plans/2026-11-17-api-merge-guard.md`, Matt-gated); `$"gh"` and `$'gh'` quoting (`plans/2026-12-06-pr-guard-quoting-scanner.md`); the shared tokenizer (`plans/2026-11-21-tokenizer-first-merge-guard.md`); gh aliases (`gh mm`), which `merge-guard.py` already refuses.
