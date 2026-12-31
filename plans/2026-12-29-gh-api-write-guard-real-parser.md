# gh-api-write-guard: replace the hand-written reader list with a real shell parse

Status: partly shipped in 1.2.0 (see Outcome). Priority P2. Owner: the claude-skills project manager thread. Context: PR https://github.com/bernierllc/claude-skills/pull/254 (per-command judging), review rounds 1 to 8.

## What happened

The guard judges each command on a line and, after the line writes a file, refuses unless every other command is a known plain reader. Seven adversarial review rounds each found a program in the reader list that can run text or a file.

| Round | Finding |
|---|---|
| 3 | substitutions with echo or printf, copy or rename then run, computed write targets, `&>` writes, git and gh aliases, make, ed, osascript, lua |
| 4 | GNU sed `e`, `1e`, `s///e`, `-f` |
| 5 | GNU sed accepts unique long-option prefixes (`--fi` loads a script file) |
| 6 | GNU sed `-l` takes a value, `rg --pre`, GNU `sort --compress-program` |
| 7 | `git diff` and `git log -p` run `GIT_EXTERNAL_DIFF` and textconv programs, `git branch --edit-description` and `gh pr comment --editor` run `$EDITOR` or `$GH_EDITOR`, `gh pr checkout` runs a `post-checkout` hook, a written `/tmp/true` run by path matched by basename, `codex --sandbox` classified by a stray `read-only` word, prefix assignments such as `PATH=/tmp cat` |

Each fix removed or tightened one program. Round 8 cut the reader list to inert bare-name utilities (cat, head, tail, grep, jq, wc, ls, rm, diff, chmod, stat, touch, mkdir, tee, echo, printf, test, cut, tr, date, and similar), plain sed scripts, a short list of gh issue, pr and run subcommands, `doppler secrets get` and token exports, and dropped git and codex. The approach still asks for knowledge of every option of every program, which a hand-written lexer cannot hold.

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

## Outcome (1.2.0, 2026-12-31)

### Parser choice

The incumbent asked for was the parser destructive-guard ships, `destructive-guard/scripts/vendored_pr_guard.py` (`segments()`). It is not used. It is built on `shlex` in POSIX mode, which drops quoting: `'$x'`, `"$x"` and `$x` come back as the same word, and `>` and `'>'` too. This guard decides on exactly those differences (computed endpoint, computed method, split word, redirect or argument). Its own `lex()` already records them and already handles quoting, operators, subshells, substitutions and redirects, so swapping would have weakened the guard. No new parser was written. Probes of chaining, pipes, subshells, wrappers, env prefixes, variables and shell heredocs found no missed write on the 1.1.0 lexer.

`2026-12-03-destructive-guard-parser-split-threat-model.md` plans one shared shell reader for the guards. That reader must keep per-word quoting state before this guard can join it.

### Fixed

False positives, decided from the parsed command: a quoted `*`, `?` or `[` in a pure reader line (for example `grep 'gh api.*rulesets' . | head`), `git commit` and `gh issue|pr` messages from stdin or `$(cat <<EOF)`.

### Still open

The root cause above stands: after a line writes a file, judging still rests on a list of reader programs. A parser does not remove it. Known over-refusals that remain: `git` or `codex` after a write; a heredoc beside a protected `gh api` call in any other command. Removing the list means either an option allowlist per program or accepting write-then-run as out of scope. The second loosens the hook and needs the administrator's approval. Owner: the claude-skills project manager.

Review fixes on the same release: `gh alias set` with a shell form or an expansion that can reach an api call or a repo edit, and `gh alias import`, are refused; `git commit -m` text is data like `-F -`; `git -C` and `gh -R` are read past; a line that defines a function gets no message exemption; unreadable hook input is refused.

1.2.1: a computed program name counts as possibly `gh` for `alias set`/`import` and `repo edit --default-branch`; a line that defines a function gets no `gh` argument exemption; a joined `-C<dir>` is read past (git itself rejects that form).

1.2.2: unquoted variables assigned on the line are expanded for the alias and `repo edit` checks; `git -c` is read past only for a few inert keys; `git commit -e` gets no message exemption. Not resolved: values set by `read`, `for`, arrays or a changed `IFS`.
