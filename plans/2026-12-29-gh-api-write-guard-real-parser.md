# gh-api-write-guard: replace the hand-written reader list with a real shell parse

Status: planned. Priority P2. Owner: the claude-skills project manager thread. Context: PR https://github.com/bernierllc/claude-skills/pull/254 (per-command judging), review rounds 1 to 8.

## What happened

The guard judges each command on a line and, after the line writes a file, refuses unless every other command is a known plain reader. Seven adversarial review rounds each found a program in the reader list that can run text or a file.

| Round | Finding |
|---|---|
| 3 | substitutions with echo or printf, copy or rename then run, computed write targets, `&>` writes, git and gh aliases, make, ed, osascript, lua |
| 4 | GNU sed `e`, `1e`, `s///e`, `-f` |
| 5 | GNU sed accepts unique long-option prefixes (`--fi` loads a script file) |
| 6 | GNU sed `-l` takes a value, `rg --pre`, GNU `sort --compress-program` |
| 7 | `git diff` and `git log -p` run `GIT_EXTERNAL_DIFF` and textconv programs, `git branch --edit-description` and `gh pr comment --editor` run `$EDITOR` or `$GH_EDITOR`, `gh pr checkout` runs a `post-checkout` hook, a written `/tmp/true` run by path matched by basename, `codex --sandbox` classified by a stray `read-only` word, prefix assignments such as `PATH=/tmp cat` |

Each fix removed or tightened one program. Round 8 cut the reader list to inert bare-name utilities (cat, head, tail, grep, jq, wc, ls, rm, diff, chmod, stat, touch, mkdir, tee, echo, printf, test, cut, tr, date, and similar), plain sed scripts, a short list of gh issue, pr and run subcommands, `doppler secrets get` and token exports, and dropped git and codex. The approach still asks for knowledge of every option of every program, and the approach asks for knowledge of every option of every program, which a hand-written lexer cannot hold.

## Root cause

Judging by program name needs a complete model of what each program can execute. The guard has no such model and cannot get one from a string lexer.

## Correct fix

1. Parse the line with a real shell parser (for example `bashlex`, or a vendored grammar) so redirects, substitutions, heredocs and word expansion are structural, not regex.
2. Replace the program reader list with a per-program option allowlist: a reader is accepted only with options it is known to take, and any unknown option makes the line strict.
3. Keep the corpus replay (14 allow rows, the denial audit) and the round-by-round blocked rows as the regression suite.

## Affected surfaces

`gh-api-write-guard/scripts/gh-api-write-guard.py` (`_is_reader`, `_runs_written_file`, `check_command`), its tests, and any guard that copies the lexer (the `pr-guard` shell-parsing plan shares the same root cause).

## Interim

Until this ships, PR 254 keeps the default-deny shape with the shortened reader list, and known over-refusals are written in SKILL.md.
