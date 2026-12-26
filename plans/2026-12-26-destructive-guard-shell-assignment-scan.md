# destructive-guard: read `SHELL=` from parsed assignments, not from the command text

Status: planned, priority P2. Owner: the claude-skills cop. Tracker: https://app.notion.com/p/PLACE-2026-12-26-destructive-guard-shell-assignment-scan-4424efecc95a810fb295f857f0a03a35. Origin: PR https://github.com/bernierllc/claude-skills/pull/247 (destructive-guard 0.5.0). This is the design reset for `sets_foreign_shell()`: review rounds up to round 24 kept finding another spelling it reads wrongly, so its remaining cases are listed here instead of being patched one at a time.

## Why the scan exists

`doppler run --command '<text>'` runs the text with `$SHELL` when that value ends in a shell Doppler knows (`/bash`, `/dash`, `/fish`, `/zsh`, `/ksh`, `/csh`, `/tcsh`), and with `sh` otherwise. The guard reads the text as `sh`. Under fish or csh the same text can mean something else, so the guard refuses `--command` when the command sets `SHELL` to one of those.

## Root cause

`sets_foreign_shell()` works on the raw command text with regular expressions. It has to guess, from text, what the shell parser already knows: which word is an assignment, which command it applies to, what is quoted, what is a comment and what is only printed. Each fix teaches the scan one more spelling. `doppler_words()` has a smaller form of the same problem: it gets words after quote removal, so it cannot tell a quoted brace, glob or `$` from an unquoted one.

## Known limits

Refused although harmless (the safe direction):

1. A printed word: `echo SHELL=/bin/fish; doppler run --command 'id'`.
2. Another variable's value that holds `SHELL=/bin/fish`, when the command has a `$` or a backtick outside comments, even if nothing uses the variable.
3. `SHELL=fish` with no slash. Doppler then uses `sh`; the guard treats it as fish.
4. A `SHELL=` for one command counts for every `doppler --command` in the same line.
5. A script that starts with a harmless `SHELL=` and ends in a comment naming fish, csh or tcsh: `bash -c 'SHELL=/bin/bash; id # /bin/fish'` next to a `doppler --command`.
6. Under a fish or csh `SHELL`, `doppler run --help --command '<text>'` when the text or another option's value holds a brace or a `$`, or is a word with a glob character that could match an option (`'*'`, `'a*'`, `'ls?'`). Unquoted, these could cancel `--help`.

Not noticed (allowed, as before 0.5.0):

7. `SHELL` set by `read SHELL` or `printf -v SHELL`.
8. `SHELL+=/fish` as a prefix in front of `doppler`. The guard strips no `NAME+=value` prefix, with or without doppler.
9. A value with a `#` word before `SHELL=` that `export` later splits unquoted: `a='B=1 #C=1 SHELL=/bin/fish'; export $a; doppler run --command id`. The scan reads the value as a script, where `#` starts a comment.

None of 7 to 9 is a form an agent writes by accident, so they are outside the threat model in [the parser-split plan](2026-12-03-destructive-guard-parser-split-threat-model.md). In 7 and 9 the `--command` text is still checked, as `sh`. In 8 it is not checked at all, because the guard does not see a doppler command behind the prefix, as before 0.5.0.

## A related limit: a printed script

10. `env echo watch doppler run --command 'echo hi'` and `env echo bash -c 'doppler run --command echo hi'` only print their arguments, but are refused. Priority P3: rare, and the safe direction.

Root cause: `check()` still reads the words behind `env echo` as commands, because the guard before 0.5.0 did, and it must not allow what that one refused. For a script inside those words (`watch` joins its arguments into one, `bash -c` takes one) the check starts again and follows doppler in it, so it applies the rules for doppler's own options to text that is only printed.

## Correct fix

1. Keep the quoting on each word. The shell reader returns, per command, its words with a mark for the quoted parts, and its assignments. This is step 2 of the parser-split plan (one shell reader for the guards), so do it there and do not build a second reader.
2. Track `SHELL` the way the guard tracks the directory: a prefix assignment or `env` argument applies to that command, `export`, `declare -x` and a plain assignment to the commands after it in the same shell, and a subshell or `bash -c` gets its own copy.
3. When doppler is reached, use the tracked value. A value the reader cannot resolve stays refused.
4. Apply Doppler's own rule to the value: only an ending of `/fish`, `/csh` or `/tcsh` is foreign.
5. Let `doppler_words()` use the quoting marks, so a quoted brace, glob or `$` no longer counts against `--help`.
6. Delete `sets_foreign_shell()`, `SHELL_IN_VALUE` and `RAW_WORD`.

For case 10: a command that only prints its arguments starts nothing itself, but what it prints can still be run: `env echo git reset --hard | sh`, refused today, must stay refused. So the shared reader keeps all arguments and where the output goes, and the guard skips reading the arguments as a command only when the output does not go into a pipe, a substitution or a file. Each command this newly allows is a named exception in the parser-split plan's parity table. Until then, pass on that the script is an argument, and let `check()` skip the doppler-only refusals inside it, as it already does for a doppler command written there directly.

This removes 1 to 6, 8 and 9. Case 7 stays a documented limit unless the shared reader covers it.

## If the shared reader is far off

Do not add another spelling to the scan. Replace it with one rule: a command that contains the text `SHELL=` or `SHELL+=` anywhere and starts `doppler run --command` is refused, with the advice to use `doppler run -- <command>`. It refuses more harmless commands, needs no parsing, and the workaround is always available.

## Done when

- Every blocked and allowed `SHELL` command in `tests/test_doppler.py` keeps its verdict, and cases 1 to 6 and 10 become allowed tests.
- A comparison with real shells is in the test suite: run each command in bash and zsh with a doppler stub that prints its `SHELL`, and compare that with the verdict. No command that hands doppler a foreign shell is allowed, apart from the documented limits.
- The before and after probe shows nothing newly allowed other than cases 1 to 6 and 10.
