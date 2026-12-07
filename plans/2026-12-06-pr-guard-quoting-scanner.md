---
status: approved
owner: the aec traffic cop (Traffic Cop · agents-environment-config) owns the requirement and picks the fix shape (plan RULING 7383460862); the claude-skills pr-merge-flow author thread (work:matt-208-checks-forgery) implements; the claude-skills cop reviews and merges
priority: P1
---

# pr-guard: recognise a `gh pr merge` spelled with `$'...'` or `$"..."` quoting

Split out of PR https://github.com/bernierllc/claude-skills/pull/207 (pr-merge-flow 1.7.0, S2b step 3) under design reset option (b). Five review rounds (12 to 16) on that PR found P0/P1 bypasses in one area: a context-free text scanner, `names_gh_merge()`, that tried to spot a `gh ... merge` spelled with bash ANSI-C (`$'...'`) or locale (`$"..."`) quoting. Each fix caught the spellings it was shown, and the next round found another. This plan records the requirement, why the parser and the scanner both miss it, the candidate fixes and their cost.

**Ruling (aec cop, the requirement owner, https://github.com/bernierllc/nevar-platform-ops/issues/218#issuecomment-7469958977):** option (i). PR #207 ships the shared-head and freshness checks only, with the existing parser's quoting behaviour; `names_gh_merge()` was removed from it. The gap below stays open after #207, a test in `test_pr_guard.py` pins it (`_KNOWN_GAP`), and this plan owns the fix.

## Requirement

The guard's merge checks (shared-head, freshness, green checks, base rules) must run on every Bash command that will run `gh pr merge`, however the words `gh` and `merge` are quoted. A command the guard cannot read must be refused (fail closed), not allowed.

## What is true today

- **main (pr-merge-flow 1.6.6) does not recognise these spellings at all.** `merge_calls()` returns no call for `$'\x67h' pr merge ...`, `$'gh\0junk' pr merge ...` or `$"gh" pr merge ...`, so none of the merge checks run and the hook exits 0. Checked on 2026-12-06 against `origin/main`'s `pr-guard.py` (all five probe inputs below: no call found; a plain `gh pr merge` is found).
- **PR #207 (1.7.0) keeps that behaviour.** Its heads 49fada3 to 6865ef0 tried a second reader, `names_gh_merge()`, that stripped quoting with regular expressions and wildcard-matched the words. It caught the single-word spellings above, but it did not know where comments and ordinary quoted strings start and end, so a `$'` inside a comment or inside ordinary quotes was read as an ANSI-C opener and swallowed text up to the next `'`, which hid a later real merge. It was removed under the ruling above.

Inputs the hook allows today (exit 0; it should exit 2), from cop batch 5 (Codex high), with `H` = 40 hex digits:

```text
# $'
$'\x67h' pr merge 5 --merge --match-head-commit=H

printf %s "$'"; $'gh\0junk' pr merge 5 --merge --match-head-commit=H
```

## Root cause

The guard's parser (`merge_calls()`, `shell_tokens()`, shlex) does not decode `$'...'` or `$"..."` words and does not expand globs, so it does not see such a word as `gh` or `merge` and never reports a merge call. A second reader cannot patch this from outside: `names_gh_merge()` was a second, partial approximation of bash's quoting rules, written in regular expressions with no state. Bash quoting is context-dependent: whether `$'` opens an ANSI-C string depends on whether it sits in a comment, inside `"..."`, inside `'...'`, after a backslash, inside a heredoc body, or inside a nested `$(...)`. A stateless scanner cannot know any of that, so each round found a context it got wrong (rounds 12 to 16: escapes, octal and hex, NUL truncation, a literal suffix after truncation, and now comments and quotes). The real parser (`merge_calls()` and `merge_alone()`) already tracks that context, but it does not decode `$'...'` and `$"..."` words, so it does not see them as `gh` or `merge`.

## Boundary: runtime-built words

Some spellings are only known when bash runs: `g[h]` and `g?` (pathname expansion against the current directory), `$"..."` translated by a message catalog, variables, `eval`, and command substitution. No static reader can decide these. They are declared out of scope (an accepted limit, recorded in `SKILL.md` and in a `shortcut:` comment beside the reader), the same as the variable and `eval` spellings the guard already documents.

## Affected surfaces

- `pr-merge-flow/scripts/pr-guard.py`: `merge_calls()` and the tokenizer it uses, the `check()` call site, and `merge_alone()` (which refuses any `$'`/`$"` once it has parsed a merge).
- `pr-merge-flow/tests/test_pr_guard.py`: `_KNOWN_GAP` pins today's behaviour; the fix moves those inputs to the refusal tables.
- `pr-merge-flow/SKILL.md`: the boundary text.
- `review-gate/scripts/merge-guard.py` has the same class of gap. Fix (A) below would cover both guards.

## Candidate fixes

**(A) Recommended: decode `$'...'` and `$"..."` words in the shared tokenizer from [the tokenizer-first plan](2026-11-21-tokenizer-first-merge-guard.md) (P1).** That plan already builds one stateful shell tokenizer for both guards, with comment, quote, heredoc and substitution context, and it is additive (it only adds denials). This plan adds one rule to it: a word containing `$'...'` is decoded with bash's escape table (truncating at a NUL, as bash does), and a word containing `$"..."` is read as its literal text. The merge detectors then see the decoded word. A word the tokenizer cannot decode (unknown escape, unterminated quote) is a parse failure, which that plan already refuses.
- False-refusal cost: about zero beyond what the tokenizer-first plan already costs, because only words that decode to `gh` or `merge` change the outcome.
- Tests: every `_KNOWN_GAP` input flips from allow to refuse; also bring back the escape table from PR #207 round 16 (literal prefix and suffix around 19 escape spellings, four placements; see that PR's history at 6865ef0) and the comment and quote placements, each run through the real hook.

**(B) Interim, no quote tracking: refuse a command line that contains a `$'` or `$"` opener and could be a merge.** The sound form is "an opener, AND either the letters `merge` anywhere OR a backslash anywhere after the first opener", because `gh pr $'\155erge'` spells merge with no literal letters. The narrower "opener AND literal `merge`" form is unsound for that reason and is rejected.
- False-refusal cost, measured over the last 14 days of Claude Code transcripts on this machine (162,255 Bash commands): the sound form refuses 939 (0.58%); refusing any opener refuses 2,304 (1.4%); the unsound literal-`merge` form would refuse 319 (0.2%).
- Use only if (A) cannot land in time and the owner rules that the gap must close sooner. It would ship behind one seam (`INTERIM(hov:...)` per the interim-handover rule), removed when (A) lands.

## Recommendation

(A). It is the correct fix, it reuses a plan that is already approved and P1, and it would also cover the same gap in merge-guard. (B) refuses about 1 in 170 Bash commands to buy coverage that main has never had, and it is a third reader of bash quoting that would need its own review rounds.

## Not in scope

- Runtime-built words (above).
- PR #207's scope, decided by the ruling above.
