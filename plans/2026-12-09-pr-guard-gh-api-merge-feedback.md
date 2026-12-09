---
status: planned
owner: a new claude-skills author thread after item 1 merges; Traffic Cop · claude-skills reviews and merges
priority: P1
---

# pr-guard: local feedback for merges through `gh api`

Status: planned. Owner: a new claude-skills author thread, started after pr-merge-flow 1.8.1 (item 1) merges; Traffic Cop · claude-skills merges but does not author (its ACK on #296). ETA: PR by 2026-12-11 16:00Z, merged by 2026-12-12 12:00Z. Priority: P1 (local feedback only; enforcement is the ruleset below). Split out of `plans/2026-12-09-pr-guard-rollout-review-gaps.md` item 2 by the Program Cop · nevar.io ruling addendum (https://github.com/bernierllc/nevar-platform-ops/issues/296): it ships as its own release after pr-merge-flow 1.8.1, not bundled with it, and it justifies no rollback or new hold.

Source: Cursor review of nevar-index#17 at c691601 (vendored pr-merge-flow 1.8.0), 2026-12-09, then six Cursor rounds on claude-skills#222, the last three after a design reset (https://github.com/bernierllc/claude-skills/pull/222#issuecomment-7566500720 and https://github.com/bernierllc/claude-skills/pull/222#issuecomment-7566869546).

## The gap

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
- **Stated cost.** Computed write endpoints and GraphQL queries loaded from a file or a variable are refused (`gh api graphql -F query=@q.graphql`). The workaround is a literal endpoint or query in the command. Before release, measure both over the same transcript sample `plans/2026-12-06-pr-guard-quoting-scanner.md:53` used (14 days, 162,255 Bash commands) and state the rates in the release notes.
- **Out of scope, pinned in `OUT_OF_SCOPE`:** the obfuscated spellings RULING 7404808802 names; `gh` aliases in pr-guard (`merge-guard.py` refuses `gh alias set` and the alias call); and merges with no merge word, where the base branch moves through the API (`gh api -X PATCH repos/o/r/git/refs/heads/main -f sha=…`, `PUT repos/o/r/contents/<path>` committing to the base branch, the `updateRef` and `createCommitOnBranch` mutations). These are the API form of api-merge-guard's surface 4 (`git push`) and are closed only by its ruleset.
- **No override.** There is no merge override comment today (the only marker is `codex-review-ok`, lines 174 and 1472), and this item adds none: an API merge gets no escape hatch that `gh pr merge` lacks.
- **Tests:**
  - refused: `gh api -X PUT repos/o/r/pulls/17/merge`, the same with `?x=1`, a trailing `/`, a `#`, `%6Derge`, `[m]erge` and `'merg?'`; `gh api -X GET -XPUT repos/o/r/pulls/17/merge` (last `-X` wins); `F='-X PUT'; gh api $F repos/o/r/pulls/17/merge`; a heredoc on a line with an unquoted `gh api`; `P='o/r/pulls/17/merge?'; gh api -X PUT "repos/$P/x"`; `gh api repos/o/r/merges -f base=main -f head=staging`; `gh api -X POST /graphql -f query='mutation{mergePullRequest(…)}'`, the full-URL spelling and a `-X GET` spelling; a literal `mergeBranch`; `K='query=mutation{…}'; gh api graphql -f "$K"` and the same with `-X GET`; `gh api graphql -F query=@-`; `gh api graphql -f query=$'mutation{\x6dergePullRequest(…)}'` (`$'..'` is dynamic);
  - allowed: `gh api repos/o/r/pulls/17` (a read), `gh api -X GET repos/o/r/pulls/17/merge`, `gh api repos/{owner}/{repo}/pulls --paginate --jq '.[].number'`, `gh api repos/$REPO/pulls/$N`, `gh api graphql -f query='query{repository(owner:"o",name:"r"){pullRequest(number:1){mergeable mergedAt}}}'`, the same query with `-F n="$N"`, `gh api -X POST repos/o/r/issues/5/comments -f body='ready to merge'`, `gh api -X DELETE 'repos/o/r/actions/caches?key=k'`, `gh pr comment 5 -F - <<'EOF'` with a body that mentions `gh api` …, and `echo "${X:-"y"}"`. Every `comment_posts()` allow case in `test_pr_guard.py` (lines 658, 665-667, 783-784) and the parity `ALLOWED_FLIPS` stay allowed;
  - `OUT_OF_SCOPE`: `${IFS}` standing in for whitespace, a command built entirely at run time (`$A $B $C`), and the ref-move shapes above.
  - `comment_posts()`: `-X get` with an unresolvable body file stays blocked, as `SKILL.md:100-101` documents.

`curl` and other HTTP clients stay outside every client hook (api-merge-guard's surface 3).

## Open review findings (claude-skills#222 round 6, head 46218916)

These were raised on the text above and are not yet fixed. The PR that implements this plan resolves each one first.

- **P1.** The heredoc and `ValueError` rule refuses any line with an unquoted `gh api`, which is wider than the source hook's gate (`api` plus `PROTECTED_HINT`, `gh-api-write-guard.py` lines 532-543). It refuses comment posts that `pr-merge-flow/SKILL.md:82-88` documents: `gh api repos/o/r/issues/5/comments -F body=@- <<'EOF'`, a `cat > b.md <<'EOF'` before `-F body=@b.md`, and a `${MSG:-"…"}` body. Fix: gate that rule on the same merge-segment or `graphql` hint as the `uncertain` rule, and use pr-guard's `strip_comments_and_heredocs()` (line 88) and `segments()` to find the call. Add the first input as an allowed test.
- **P2.** `'merg?'` in the refused list contradicts the narrowed `?` rule; drop that test (a glob that needs a matching file is obfuscation under RULING 7404808802) or refuse a segment whose `?` glob matches a merge word.
- **P2.** Say "resolves to GET" instead of "literal `GET`" in the `uncertain` rule, so `gh api repos/$REPO/pulls/$N` stays allowed under `comment_posts()`'s strict reading.
- **P2.** Define "names a merge" as a `merge`, `merges` or `merge-upstream` path segment or word, so `--jq .merged` is not a hint.
- **Nit.** `ALLOWED_FLIPS` (`test_pr_guard_parity.py:27`) is `{}` and lists blocks the new code may drop, not allows, and the parity test does not fail on new blocks; every "stays allowed" case needs its own allow test.

## Done when

- A pr-merge-flow release after 1.8.1 ships this item with the tests named above, every finding in the previous section is fixed, aec pins that claude-skills commit, and the nevar repos pick it up on their next `aec org apply`.
- The port lives inline in `pr-guard.py`, with no new sibling module: `destructive-guard/scripts/destructive-guard.py:74-81` loads a pinned copy of `pr-guard.py` by file path, so when destructive-guard next re-vendors it, a sibling import would make it fall back to `_crude_segments` on an `ImportError`, and `destructive-guard/tests/test_install_root.py:98` pins its release directory to three files. If a sibling module is unavoidable, the same release updates destructive-guard's vendored copy, install file list and that test.

## Not in scope

The server-side ruleset (`docs/superpowers/plans/2026-11-17-api-merge-guard.md`, Matt-gated); the review-gate `merge-guard.py` half of ruling item 2, blocked until the AEC cop names the aec tag carrying the review-gate change, an owner and date Program Cop owes (Traffic Cop · claude-skills ACK on #296); `curl` and other HTTP clients; the shared tokenizer (`plans/2026-11-21-tokenizer-first-merge-guard.md`).
