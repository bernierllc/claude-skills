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

**Design reset (claude-skills#222, review round 3).** Three Cursor rounds each found new merge spellings that passed the rule as written: endpoint names (`/graphql`, the full URL), endpoints (`repos/o/r/merges`, `mergeBranch`), then a variable earlier in the path carrying `?` or `#`, a field word that is entirely a variable, `$'\x6d…'` and an unquoted glob. They did not converge because each round patched a hand-written text matcher. Two things already solve that class, and this item adopts both instead of inventing a third rule:

- **The lexer.** `~/.claude/hooks/gh-api-write-guard.py` (user-global, with `test_gh_api_write_guard.py`) lexes the line the way bash does and tags every word that run-time expansion can change (`Word.dynamic`: `$x`, `${..}`, `$(..)`, `$'..'`) or split. Its `parse_api` already resolves the method (last `-X` wins, fields imply POST) and the body fields, and its `NON_CANONICAL` check refuses `%`, `//` and dot segments. pr-guard's own `comment_posts()` (lines 499-563) walks the same `gh api` flags with less care.
- **The scope ruling.** Program Cop RULING 7404808802 (claude-skills#218, recorded in that hook's docstring) holds that a text parser over shell input catches honest and accidental calls only. Obfuscated spellings (ANSI-C escapes, `${IFS}`, commands built entirely at run time) are out of scope, pinned in an `OUT_OF_SCOPE` test list, and a P1 inside that scope is closed citing the ruling. For merges the real control is the ruleset proposed in `docs/superpowers/plans/2026-11-17-api-merge-guard.md` (not applied yet; it needs Matt's authorization per repo), whose line 27 keeps the client hooks as local feedback only.

Fix:

- **Shared parse.** Port `Word`, `lex`, `normalize` and `parse_api` from `gh-api-write-guard.py` into `pr-merge-flow/scripts/` with their lexer tests, and move `comment_posts()` onto them. That hook is tracked in no repo today, so the port names its source and date; when `plans/2026-11-21-tokenizer-first-merge-guard.md` ships its shared `shell_tokens` module, both move onto it. `comment_posts()` keeps its documented strict method comparison (`pr-merge-flow/SKILL.md:100-101`: only a literal uppercase `GET` counts as a read), so the port keeps the method as written rather than upper-casing it the way `parse_api` does.
- **Unreadable call.** A `gh api` call that could be a write or a merge and that the guard cannot read in full is refused. Each rule is gated the way `gh-api-write-guard.py` gates it (its lines 532-542 and 587), so reads and the comment posts `pr-merge-flow/SKILL.md` documents stay allowed:
  - a line with an unquoted `gh` word followed by `api` that `lex` cannot follow (`ValueError`) or that carries a heredoc. A heredoc body or a quoted string that only mentions `gh api` (`gh pr comment 5 -F - <<'EOF'` … `EOF`) is not gated;
  - a call where `parse_api` reports `uncertain` or an unresolved method, when the method is not a literal `GET` or the line names a merge or `graphql` (a flag that comes from a variable, as in `F='-X PUT'; gh api $F repos/o/r/pulls/17/merge`). Such a call never takes the GET exit. A `{owner}`/`{repo}`/`{branch}` placeholder is a literal word, since `gh` fills it from the repo, not the shell;
  - a non-GET call whose endpoint word is dynamic or non-canonical (`NON_CANONICAL`), or whose endpoint word as written, before `normalize`, contains `#`, `*` or `[`, or a `?` before a `merge`, `merges` or `merge-upstream` segment (the ported `Word` records no quoting, and a merge needs no query string). A `?` that starts a query string after the last segment (`DELETE repos/o/r/actions/caches?key=…`) is read the normal way;
  - a GraphQL call (`graphql` endpoint in any spelling) whose `query` field is dynamic, read from a file or stdin (`-F query=@q.graphql`, `-F query=@-`), given by `--input`, or carried by a field whose name is itself dynamic (`-f "$K"`). This is the source hook's query-only body check (lines 599-605). Other fields keep their current handling, so a dynamic GraphQL variable (`-F n="$N"`) and `comment_posts()`'s file and stdin bodies are not refused here.

  There is no literal-last-segment exception, so `gh api -X POST "repos/$REPO/issues/$N/comments"` is refused, as `gh-api-write-guard.py` already refuses it on this machine.
- **Existing lexer.** The checks that do not read `gh api` (`gh pr merge` selectors, `git` shapes) stay on pr-guard's own `shell_tokens()` (line 180), `segments()` (line 265) and `gh_words()` (line 439) until the tokenizer-first plan replaces them.
- **REST merge.** Refuse a non-GET call whose literal path, after dropping a query string, has a segment equal to `merge`, `merges` or `merge-upstream`, ignoring case.
- **GraphQL merge, any method and any endpoint.** Refuse a call carrying a literal `query` field that contains the `mutation` keyword and any of `merge` or `enqueue`, ignoring case (`mergePullRequest`, `mergeBranch`, `enablePullRequestAutoMerge`, `enqueuePullRequest`). Reads cannot mutate, so a query asking for `mergeable` or `mergedAt` passes. This applies whatever the endpoint is spelled and whatever the method, so `-X GET graphql` with a mutation is refused too.
- **Stated cost.** Computed write endpoints and GraphQL queries loaded from a file or a variable are refused (`gh api graphql -F query=@q.graphql`). The workaround is a literal endpoint or query in the command. Before release, measure both on the corpus `tokenizer-first-merge-guard.md` uses and state the numbers in the release notes, as that plan does at line 99.
- **Out of scope, pinned in `OUT_OF_SCOPE`:** the obfuscated spellings RULING 7404808802 names; `gh` aliases in pr-guard (`merge-guard.py` refuses `gh alias set` and the alias call); and merges with no merge word, where the base branch moves through the API (`gh api -X PATCH repos/o/r/git/refs/heads/main -f sha=…`, `PUT repos/o/r/contents/<path>` committing to the base branch, the `updateRef` and `createCommitOnBranch` mutations). These are the API form of api-merge-guard's surface 4 (`git push`) and are closed only by its ruleset.
- **No override.** There is no merge override comment today (the only marker is `codex-review-ok`, lines 174 and 1472), and this item adds none: an API merge gets no escape hatch that `gh pr merge` lacks.
- **Tests:**
  - refused: `gh api -X PUT repos/o/r/pulls/17/merge`, the same with `?x=1`, a trailing `/`, a `#`, `%6Derge`, `[m]erge` and `'merg?'`; `gh api -X GET -XPUT repos/o/r/pulls/17/merge` (last `-X` wins); `F='-X PUT'; gh api $F repos/o/r/pulls/17/merge`; a heredoc on a line with an unquoted `gh api`; `P='o/r/pulls/17/merge?'; gh api -X PUT "repos/$P/x"`; `gh api repos/o/r/merges -f base=main -f head=staging`; `gh api -X POST /graphql -f query='mutation{mergePullRequest(…)}'`, the full-URL spelling and a `-X GET` spelling; a literal `mergeBranch`; `K='query=mutation{…}'; gh api graphql -f "$K"` and the same with `-X GET`; `gh api graphql -F query=@-`; `gh api graphql -f query=$'mutation{\x6dergePullRequest(…)}'` (`$'..'` is dynamic);
  - allowed: `gh api repos/o/r/pulls/17` (a read), `gh api -X GET repos/o/r/pulls/17/merge`, `gh api repos/{owner}/{repo}/pulls --paginate --jq '.[].number'`, `gh api repos/$REPO/pulls/$N`, `gh api graphql -f query='query{repository(owner:"o",name:"r"){pullRequest(number:1){mergeable mergedAt}}}'`, the same query with `-F n="$N"`, `gh api -X POST repos/o/r/issues/5/comments -f body='ready to merge'`, `gh api -X DELETE 'repos/o/r/actions/caches?key=k'`, `gh pr comment 5 -F - <<'EOF'` with a body that mentions `gh api` …, and `echo "${X:-"y"}"`. Every `comment_posts()` allow case in `test_pr_guard.py` (lines 658, 665-667, 783-784) and the parity `ALLOWED_FLIPS` stay allowed;
  - `OUT_OF_SCOPE`: `${IFS}` standing in for whitespace, a command built entirely at run time (`$A $B $C`), and the ref-move shapes above.
  - `comment_posts()`: `-X get` with an unresolvable body file stays blocked, as `SKILL.md:100-101` documents.

`curl` and other HTTP clients stay outside every client hook (api-merge-guard's surface 3).

### 3. A Cursor shell payload is never read (P2)

Cursor's `beforeShellExecution` sends `command` at the top level of the payload. Both guards miss it: `pr-guard.py` `main()` (lines 1598-1604) reads only `tool_input.command`, `tool_input.cmd` and `input.command`, and `merge-guard.py` reads the same keys, so each exits 0 on a Cursor-shaped payload. Cursor's `preToolUse` already sends `tool_input.command`, which both read.

Fix, in both guards: read a top-level `command` as well. Tests:

- a recorded `beforeShellExecution` payload, refused;
- a recorded `preToolUse` payload, refused;
- an allowed merge on pr-guard's notes path, sent as each Cursor payload, is allowed. Cursor's hooks docs (https://cursor.com/docs/agent/hooks) say exit 2 blocks, and so does an exit-0 reply that does not match the hook's schema. Their output fields are `permission`, `user_message` and `agent_message` (plus `updated_input` for `preToolUse`). pr-guard's notes path prints Claude Code's `hookSpecificOutput` today, which has none of them. So when the payload carries `cursor_version` (every Cursor request does, for `beforeShellExecution` and `preToolUse` alike), the notes path prints `{"permission": "allow", "user_message": <the notes>}` instead, and the test asserts that reply and rc 0 for both events. For `preToolUse` the docs say both `user_message` and `agent_message` are shown only on a deny, so on an allow there the notes are lost; for `beforeShellExecution` the docs do not limit them to a deny. That loss on `preToolUse` is accepted: the notes are advice, and the allow is what matters.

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
