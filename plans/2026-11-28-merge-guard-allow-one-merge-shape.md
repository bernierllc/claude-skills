# merge-guard: allow one merge shape instead of parsing every shell write

Status: planned. Priority: P2 (defence in depth against an agent's mistake; the server-side ruleset and `Review Gate` check still hold). Origin: PR https://github.com/bernierllc/claude-skills/pull/170 (review-gate 3.9.1), five Codex-high review rounds, 2026-11-28. Owner: the claude-skills traffic cop routes it; the plan author for review-gate picks it up.

## What happened

`review-gate/scripts/merge-guard.py` decides which repo, host and token a `gh pr merge` will act on by reading the Bash command text. #170 fixed one spelling (`NAME+=value` read as `value`, though Bash appends to the inherited value). Each review round then found another way to write the same selector variable, and each fix opened the next:

| Round | Finding |
|---|---|
| 1 | `env NAME+=v` is a literal variable `NAME+`; `export`/`declare` appends read wrong |
| 2 | arithmetic writes (`((GH_HOST+=1))`, `let`, `++`) |
| 3 | `: $((GH_HOST=1))`, arithmetic not at the command head |
| 4 | nested parentheses and `\|`/`&` inside `$((…))` cut by the chain splitter; `==` |
| 5 | `declare -i n; n="GH_HOST=1"` (integer attribute makes a plain assignment arithmetic); `: ${GH_HOST:=x}` |

3.9.3 is the first deletion on this path: two more P2s on the 3.9.2 emulation (`export TOKEN+=x; gh pr merge … -R ghe.example/o/r` and `declare -x`, where the guard checks the inherited base and Bash runs base+suffix; macOS Bash 3.2 bare `TOKEN+=x gh …`, which runs gh with only the suffix) were the sixth and seventh follow-up in the append area, so the emulation (`_append_assignment`, `TOKEN_APPEND_MARK`, `_inherited_ref`) is removed and any `+=` onto a selector or token name beside `gh pr merge` is blocked in every form, with a full-path `check_command` regression per form and per name. It only ever blocks, so it is safe, and it is one step toward the allowlist below. Review of 3.9.3 itself then found the same class twice more (round 1: a quote-split verb `p"r" m"erge"` and quote-split names/operators `GH_"TOKEN"+=x`, fixed by reading the raw and the quote-removed text; round 2: a nested subscript `NAME[a[0]]+=x`, fixed by a lazy subscript match). Three P1s in this area, all one cause (a regex over text standing in for the shell's word rules), so no further spelling is patched: the next one is the allowlist, which accepts literal values only and needs no quoting or subscript reading.

3.9.2 (#171, enterprise-token append) went three more rounds, all P2 and all one cause, quoting lost after `shlex`: a quoted `TOKEN='${TOKEN}x'` vs an append (fixed with an unspellable marker), `a:~` tilde expansion (fixed), and a later appended word's tilde (`TOKEN+=a TOKEN+=~/x`, fixed). Round 3 then found the opposite error from that last fix: `GH_CONFIG_DIR=/tmp/ GH_CONFIG_DIR+='~profile'` (quoted, so literal in Bash) is now read as dynamic and blocked, where 3.9.1 resolved it; the same quoted tilde makes a token lookup keep the inherited token. Both fail safe (a false block, or an unchanged lookup token; never a wrong approval) and match how a quoted leading `~` is already read. Not patched a fourth time: telling quoted from unquoted needs quoting provenance, which the allowlist below replaces by accepting literal values only.

Both round-5 spellings behave the same on `origin/main` (3.9.0): neither is blocked there. They are not regressions from #170, so #170 ships the append fix and the fail-closed arithmetic scan, and this plan owns the rest.

## Root cause

The guard re-implements shell semantics to predict the environment a merge child will have. Bash has too many ways to write a variable (assignment, `+=`, `declare -i`, `let`, `((…))`, `$((…))`, `${V:=x}`, `${V=x}`, array subscripts, `printf -v`, `read`, `getopts`, namerefs, `eval`, `[[ a -eq b ]]` operands, `for ((…))`), and each is a separate rule that review finds one at a time. Nothing in the guard says what a valid merge looks like; it only enumerates what is wrong.

## What already exists

- `pr-merge-flow/SKILL.md` already documents the one merge shape the cop uses: `gh pr merge <n> --squash --match-head-commit <sha>` (`--merge` where the repo promotes by merge commit), never `--auto`.
- `check_command`, `prior_tracked_gh_export`, `path_override_for_merge` and `_repo_operand_unresolvable` already fail closed on dynamic operands; they are the deny path this plan keeps.
- `pr-guard.py` already blocks any mention of a selector name beside `gh pr merge` (`selector_risk`), a text scan rather than a parser. That is the model.

## Correct fix

1. **Allow one shape.** A command containing `gh pr merge` is allowed only when every statement in it is either the merge in the documented shape (optional `-R owner/repo`, optional leading `GH_HOST=`/`GH_REPO=` literal assignments, literal operands) or a statement from a short list of known-inert commands (`cd`, `echo`, `git`, `gh pr view|checks|status`, `sleep`, `date`) with no `$`, backtick, `((`, `let`, `declare`/`typeset`/`local`/`export`/`unset`, `eval`, `source`, `read`, `printf -v`, `mapfile` or `getopts`. Anything else fails closed with one message that names the allowed shape.
2. **Keep the existing resolver** for the allowed shape only, so `-R`, `GH_REPO` and `GH_HOST` still resolve exactly as today.
3. **Delete** the per-spelling code once the allowlist lands: `_arith_*`, `arithmetic_may_write`, and the declaration/loop/`printf -v`/`read`/`getopts` branches in `_part_exports_tracked_gh`, `sets_path_override` and `_part_unsets_tracked_gh`. The allowlist covers all of them with no per-form rule.
4. **Tests:** one table of denied spellings (every form in the rounds above plus `[[ … -eq … ]]`, `for ((…))`, `${V=x}`, `${a[GH_HOST=1]}`, `declare -n`, `eval`, `printf -v`) that must be blocked on the head and on 3.9.0 alike, and a table of allowed merge commands from the pr-merge-flow docs and from cop transcripts that must pass. Add the differential parity test the pr-guard plan (`pr-guard-shell-parsing-design.md`) already specifies, pointed at merge-guard: a block on the previous release may not turn into an allow without a listed, reasoned entry.
5. **Docs:** review-gate `SKILL.md` states the allowed shape; the cop reference in each consuming repo needs no change because it already uses the documented shape.

## Affected surfaces

`review-gate/scripts/merge-guard.py`, `review-gate/tests/test_check_review_gate.py`, `review-gate/SKILL.md`, `review-gate/hooks.json` (version), vendored copies in every repo that installs review-gate (re-vendor through each repo's cop), and `pr-merge-flow/tests/test_pr_guard_parity.py` if the parity harness is shared.

## Risk and sequencing

The allowlist can block a merge command a cop legitimately runs (for example one that builds the SHA with `$(gh pr view … --jq …)`). Mitigation: ship it with the parity test over real cop commands first, and make the block message print the exact allowed shape. Land after #170 releases; it needs no migration.
