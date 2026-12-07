---
status: approved
owner: the aec traffic cop (Traffic Cop · agents-environment-config) owns the requirement and picks the fix shape (plan RULING 7383460862); the claude-skills pr-merge-flow author thread (work:matt-208-checks-forgery) implements; the claude-skills cop reviews and merges
priority: P1
---

# pr-guard: recognise a `gh pr merge` spelled with `$'...'` or `$"..."` quoting

Split out of PR https://github.com/bernierllc/claude-skills/pull/207 (pr-merge-flow 1.7.0, S2b step 3) under design reset option (b). Five review rounds (12 to 16) on that PR found P0/P1 bypasses in one area: a context-free text scanner, `names_gh_merge()`, that tried to spot a `gh ... merge` spelled with bash ANSI-C (`$'...'`) or locale (`$"..."`) quoting. Each fix closed the spellings it was shown, and the next round found another. This plan records the requirement, why the scanner cannot meet it, the candidate fixes and their cost. It does not change code.

## Requirement

The guard's merge checks (shared-head, freshness, green checks, base rules) must run on every Bash command that will run `gh pr merge`, however the words `gh` and `merge` are quoted. A command the guard cannot read must be refused (fail closed), not allowed.

## What is true today

- **main (pr-merge-flow 1.6.6) does not recognise these spellings at all.** `merge_calls()` returns no call for `$'\x67h' pr merge ...`, `$'gh\0junk' pr merge ...` or `$"gh" pr merge ...`, so none of the merge checks run and the hook exits 0. Checked on 2026-12-06 against `origin/main`'s `pr-guard.py` (all five probe inputs below: no call found; a plain `gh pr merge` is found).
- **PR #207 head 6865ef0 adds `names_gh_merge()`,** a second reader that strips quoting with regular expressions and wildcard-matches the words. It catches the three single-word spellings above, but it does not know where comments and ordinary quoted strings start and end. So a `$'` inside a comment or inside ordinary quotes is read as an ANSI-C opener and swallows text up to the next `'`, which hides a later real merge.

Failing inputs on 6865ef0 (the real hook exits 0; it should exit 2), from cop batch 5 (Codex high), with `H` = 40 hex digits:

```text
# $'
$'\x67h' pr merge 5 --merge --match-head-commit=H

printf %s "$'"; $'gh\0junk' pr merge 5 --merge --match-head-commit=H
```

## Root cause

`names_gh_merge()` is a second, partial approximation of bash's quoting rules, written in regular expressions with no state. Bash quoting is context-dependent: whether `$'` opens an ANSI-C string depends on whether it sits in a comment, inside `"..."`, inside `'...'`, after a backslash, inside a heredoc body, or inside a nested `$(...)`. A stateless scanner cannot know any of that, so each round found a context it got wrong (rounds 12 to 16: escapes, octal and hex, NUL truncation, a literal suffix after truncation, and now comments and quotes). The real parser (`merge_calls()` and `merge_alone()`) already tracks that context, but it does not decode `$'...'` and `$"..."` words, so it does not see them as `gh` or `merge`.

## Boundary: runtime-built words

Some spellings are only known when bash runs: `g[h]` and `g?` (pathname expansion against the current directory), `$"..."` translated by a message catalog, variables, `eval`, and command substitution. No static reader can decide these. They are declared out of scope (an accepted limit, recorded in `SKILL.md` and in a `shortcut:` comment beside the reader), the same as the variable and `eval` spellings the guard already documents.

## Affected surfaces

- `pr-merge-flow/scripts/pr-guard.py`: `names_gh_merge()`, the `check()` call site, and `merge_alone()` (which refuses any `$'`/`$"` once it has parsed a merge).
- `pr-merge-flow/tests/test_pr_guard.py`: the round-14 to round-16 tables and the accepted-limit asserts.
- `pr-merge-flow/tests/test_pr_guard_parity.py`: the `new_blocks_ansi_quoted` counter.
- `pr-merge-flow/SKILL.md`: the boundary text.
- `review-gate/scripts/merge-guard.py` has the same class of gap. The shared tokenizer below fixes both guards.

## Candidate fixes

**(A) Recommended: decode `$'...'` and `$"..."` words in the shared tokenizer from [the tokenizer-first plan](2026-11-21-tokenizer-first-merge-guard.md) (P1).** That plan already builds one stateful shell tokenizer for both guards, with comment, quote, heredoc and substitution context, and it is additive (it only adds denials). This plan adds one rule to it: a word containing `$'...'` is decoded with bash's escape table (truncating at a NUL, as bash does), and a word containing `$"..."` is read as its literal text. The merge detectors then see the decoded word. A word the tokenizer cannot decode (unknown escape, unterminated quote) is a parse failure, which that plan already refuses.
- False-refusal cost: about zero beyond what the tokenizer-first plan already costs, because only words that decode to `gh` or `merge` change the outcome.
- Tests: the five probe inputs above, the round-16 1,824-entry escape table, and the comment and quote placements, each run through the real hook.

**(B) Interim, no quote tracking: refuse a command line that contains a `$'` or `$"` opener and could be a merge.** The sound form is "an opener, AND either the letters `merge` anywhere OR a backslash anywhere after the first opener", because `gh pr $'\155erge'` spells merge with no literal letters. The narrower "opener AND literal `merge`" form is unsound for that reason and is rejected.
- False-refusal cost, measured over the last 14 days of Claude Code transcripts on this machine (162,255 Bash commands): the sound form refuses 939 (0.58%); refusing any opener refuses 2,304 (1.4%); the unsound literal-`merge` form would refuse 319 (0.2%).
- Use only if (A) cannot land in time and the owner rules that the gap must close sooner. It would ship behind one seam (`INTERIM(hov:...)` per the interim-handover rule), removed when (A) lands.

## Recommendation

(A). It is the correct fix, it reuses a plan that is already approved and P1, and it closes the same gap in merge-guard. (B) refuses about 1 in 170 Bash commands to buy coverage that main has never had, and it is a third reader of bash quoting that would need its own review rounds.

## Not in scope

- Runtime-built words (above).
- PR #207's scope decision, which the aec cop makes on bernierllc/nevar-platform-ops#218 and records in that PR's body.
