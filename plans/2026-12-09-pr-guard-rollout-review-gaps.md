---
status: planned
owner: the claude-skills cop (fix and release); aec pins; each nevar cop re-vendors
priority: P1
---

# pr-merge-flow guard: gaps the nevar rollout review found (1.8.1)

Status: planned. Owner: the claude-skills cop (fix and release); aec (pin bump); each nevar repo's cop (re-vendor on its next `aec org apply`). Priority: set by the PM, except item 1, which Program Cop · nevar.io is ruling on now because it blocks every nevar promotion.

Source: Cursor review of nevar-index#17 at c691601 (vendored pr-merge-flow 1.8.0, byte-identical to claude-skills `main` at a8535f9), 2026-12-09, in a network-jailed fixture with a stub `gh` that logs every call. Each finding below was reproduced against the vendored `pr-guard.py`; none of them was introduced by the nevar PRs.

## Why now

agents-environment-config#250 makes `aec org apply` vendor pr-merge-flow into each repo and wire `pr-guard.py` as a `PreToolUse` hook. The nevar rollout already put 1.8.0 on nevar-api, nevar-integrations and nevar-fund `staging`, and ten more PRs carry it. So these gaps are now each repo's merge guard, not only a global hook.

## Items

### 1. `check-guard-freshness.py` is not shipped, so every promotion into main is refused (release blocker)

`pr-guard.py` `stale_guard()` (near line 1153) runs `FRESHNESS_SCRIPT = Path(__file__).with_name("check-guard-freshness.py")` on every merge into main and refuses when the file is missing. Its comment says it is "vendored byte-identical from a released aec tag next to this file; absent until a released tag carries it". aec v2.59.0 now carries `scripts/check-guard-freshness.py`, but `pr-merge-flow/scripts/` on `main` holds only `pr-guard.py`. Every repo with 1.8.0 refuses its next `staging` → `main` promotion with "check-guard-freshness.py is not vendored next to pr-guard.py". Program Cop already rolled nevar-mail's email_demo copy back to 1.6.6 after this blocked nevar-mail#1273.

Fix: vendor `scripts/check-guard-freshness.py` byte-identical from aec v2.59.0 into `pr-merge-flow/scripts/`, add a parity test that fails when it drifts from the aec tag the comment names, and release 1.8.1. A test runs `stale_guard` against the vendored script with a recorded fresh and a recorded stale guard attempt.

### 2. A merge through `gh api` passes with no checks (P1)

`merge_calls()` (lines 747-755) yields only `gh pr merge`. These pass `pr-guard.py`, and review-gate's `merge-guard.py` passes them too:

- `gh api -X PUT repos/<o>/<r>/pulls/<n>/merge`
- `gh api graphql` with `mergePullRequest`
- `gh api graphql` with `enablePullRequestAutoMerge`, which is the `--auto` merge rule 4 (lines 19-22) exists to stop

An agent whose `gh pr merge` was just refused can reasonably try the API next. `plans/2026-11-23-pr-merge-flow-registry-fence.md` (Coverage) records the gap and defers it "if those paths turn up in practice"; this review is that.

Fix: refuse any `gh api` call whose path ends in `/pulls/<n>/merge` (any method, `-X`/`--method` in any position) or whose GraphQL body contains `mergePullRequest` or `enablePullRequestAutoMerge`, including a body passed with `-f query=`, `-F query=@file` or `--input`. Allow it only with the same override comment `gh pr merge` uses. Tests: one per shape above, plus a pin that `gh api …/pulls/<n>` (a read) and `gh api …/pulls/<n>/merge` with `-X GET` stay allowed.

### 3. `<<` inside `$(( … ))` hides the next lines (P2)

`strip_comments_and_heredocs()` (line 88) treats `<<` inside arithmetic as a heredoc operator, and skips every line up to one equal to the "delimiter". With `echo $((1<<true))`, then `gh pr merge 17 --squash --auto` on the next line, then `true`, both guards see no merge, and bash runs the hidden line (the stub logged `pr merge 17 --squash --auto`). Belongs in the shared tokenizer of `plans/2026-11-21-tokenizer-first-merge-guard.md`. Until then: do not open a heredoc on `<<` inside an unclosed `$((`, and test the probe above.

### 4. Wrappers the list leaves out (P2)

`WRAPPERS` (line 59) is `env, sudo, nice, timeout, xargs, nohup, time, exec`. `caffeinate -i`, `setsid`, `stdbuf`, `arch`, `script -q`, `watch`, `find -exec`, `git -c alias.m='!gh …'` and `python3 -c 'os.system(…)'` all pass `pr-guard.py`; only `merge-guard.py` refuses them. Fix: do as `merge-guard.py` does. When a segment whose command is not `gh` contains the words `gh`, `pr` and `merge`, refuse with the reason. Test each wrapper above.

### 5. Text that is not JSON passes unchecked (P2)

`main()` (line 1596) returns 0 on `json.load` `ValueError`, while every other malformed payload fails closed (a list as `command`, a list as the payload, invalid UTF-8, a lone surrogate). Fix: exit 2 with the reason. Test it.

### 6. A Cursor shell payload is never read (P2)

Cursor's `beforeShellExecution` sends `command` at the top level of the payload; `main()` (lines 1598-1604) reads only `tool_input.command`, `tool_input.cmd` and `input.command`, so a Cursor-shaped payload exits 0 unchecked. Fix here: read a top-level `command` as well, with a recorded Cursor payload in the tests. The wiring half (aec maps no guard to Cursor `beforeShellExecution`, so nevar repos' `.cursor/hooks.json` runs only `afterFileEdit`) is aec's: item 5 of agents-environment-config `plans/2026-12-09-repo-hook-ownership-in-tracked-files.md` (on the unmerged agents-environment-config#250 branch).

### 7. False refusals (nits)

- `SELECTOR_MENTION` (line 1294) refuses `git commit -m 'fix GH_REPO handling in gh pr merge docs'` and `git commit -m 'gh: merge HOME page'`, where nothing merges.
- An uppercase 40-hex `--match-head-commit` is refused; GitHub accepts either case.
- `gh pr merge --help` is refused.

## Done when

- pr-merge-flow 1.8.1 ships item 1 with its tests, and aec pins that claude-skills commit. Every nevar repo re-vendors 1.8.1 through its cop, and a dry-run promotion payload passes the freshness step against a recorded fresh guard attempt.
- A later release carries items 2 to 7, each with the tests named above. Item 2 is P1: it ships before the next nevar re-vendor after 1.8.1.

## Not in scope

`$"gh"` and `$'gh'` quoting (`plans/2026-12-06-pr-guard-quoting-scanner.md`), the shared tokenizer (`plans/2026-11-21-tokenizer-first-merge-guard.md`), and gh aliases (`gh mm`), which `merge-guard.py` already refuses.
