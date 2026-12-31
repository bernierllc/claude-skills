---
status: planned
owner: claude-skills project manager thread
---

# gh-api-write-guard: fail closed on non-literal gh commands

Status: planned. Priority P1. Owner: the claude-skills project manager thread. Context: PR https://github.com/bernierllc/claude-skills/pull/254.

## Root cause

The guard models shell expansion to learn what a line will run. Bash has more ways to build a command than the guard models, so each review round finds another form. This is separate from the reader-list root cause in `2026-12-29-gh-api-write-guard-real-parser.md`.

## Open bypasses as of 1.1.0

All need only one command line.

- Parameter expansion forms: `${g:-gh}`, `${g:2}`, `${g/GH/gh}`, `${!n}`.
- A shell reading a heredoc or a pipe: `bash <<'E'` or `cat <<E | bash` around `gh alias set` or `gh repo edit --default-branch`.
- Values set by `read`, `for`, `printf -v`, positional parameters, `$(...)`, arrays or a changed `IFS`.
- More than 64 assignments to one name, or a value longer than 65536 characters, pushes the dangerous text out of what is checked.
- One unset extra variable makes `_fill` return nothing, so `eval "$C" "$x"` and `bash -c "$C $x"` are allowed.
- A computed or split `repo` or `edit` word: `e=edit; gh repo "$e" "$f" dev`. `repo_edit_computed` reads the words as written, not expanded.
- A here-string into a shell: `bash <<< "$C"`.
- Options between `-c` and the script: `bash -c -e "$C"`.
- Reading past `GIT_DIR=` or `GIT_WORK_TREE=` before `git commit -F -` (see the allowances below; it widens, so it is not in 1.1.0).

Closed in 1.1.0: `bash -c -- "$C"`, `sh -c -- "$C"`, `eval "$C"` with variables set on the line, computed `gh repo edit` flags, `gh alias` definitions that can reach a protected write, and hook input that is not valid JSON.

## Skill review findings (at 9351406b)

Findings 1 to 5 are also allowed by 1.0.1. Checked against 1.1.0 by judging the command strings.

| # | Finding | State in 1.1.0 |
|---|---|---|
| 1 | A line the lexer cannot parse is allowed for default-branch changes: `D=${1:-$(pwd)}; gh repo edit o/r --default-branch main`, or the same prefix before `gh api -X PATCH repos/o/r --input "$D/b.json"`. Ruleset and environment deletes stay refused. | open |
| 2 | Flags before the subcommand skip two checks: `gh repo --default-branch=main edit o/r`, `gh alias --clobber=true set ...`. | open |
| 3 | Brace expansion passes, ruleset delete included: `gh {api,-XDELETE} repos/o/r/rulesets/1`, `{gh,api} ...`, `gh {repo,edit} ...`. | open |
| 4 | A computed flag name: `gh repo edit o/r --"$FLAG" main`, `--$FLAG=main`. | closed |
| 5 | Renaming the default branch: `gh api -X POST repos/o/r/branches/main/rename`. | open |
| 6 | SKILL.md pointed installed users at a plan they do not have, and the description promises more than the guard does given the bypasses. | pointer removed; description open |
| 7 | The module docstring does not mention the `gh alias` refusal. | open |
| 8 | By reading only: a `tool_input` that is not an object raises outside the `try`, so the hook does not block. | open |

## Allowances held out of 1.1.0

The Program Manager ruled (an agent ruling, not the administrator's words) that these loosen the hook against 1.0.1 and need the administrator's approval. No code for them ships until the design below states them and they are approved. The last implementation is commit 25b7c37 of PR 254, with its allowed and refused rows.

| Allowance | Command class it widens (1.0.1 refuses it when the text names a protected call) |
|---|---|
| Literal `git commit -m` values | commit messages |
| Messages from stdin or `"$(cat <<'E' ...)"` | `git commit`, `gh issue` and `gh pr` `create`, `comment`, `edit`, `review` |
| `git -C`, `--git-dir`, `--work-tree`, inert `-c` keys, `GIT_DIR=`, `gh -R` read past | the two rows above, in those spellings |
| `echo` and `printf` arguments as data | prose printed with nothing consuming it |
| `cat`, `tee` and safe `python3 -` heredoc bodies as data | writing or reading documents that mention a protected call |
| Quoted `*`, `?`, `[` in reader lines | `grep` and other reader patterns |
| Readers and a few `gh` read or comment subcommands after a write | write-then-read lines |
| `xargs -I{}` over a literal read | loops of GET calls |

The fail-closed design must say which of these classes it widens.

## Correct fix

Stop expanding. When a line could resolve to `gh api` (write), `gh alias set|import` or `gh repo edit`, require the program, the subcommand and every argument that could carry a method, path or flag to be literal, and refuse otherwise with a message that names the fix: write the literal command. A shell fed by a heredoc or a pipe counts as non-literal. Remove `readings`, `_assigned`, `_fill` and `shell_text` once this covers their rows.

## Design questions to settle first

1. What makes a line one that could resolve to gh: the word `gh` anywhere, a computed program name, or a shell reading stdin.
2. Which ordinary lines this would refuse (`"$PYTHON" script.py`, `bash <<E` setup scripts). Measure against recorded commands before choosing.
3. Whether any computed value stays allowed, for example `--body "$x"` or a path segment in a GET.

## Affected surfaces

`gh-api-write-guard/scripts/gh-api-write-guard.py`, its tests, `SKILL.md`, the manifest. Installing the hook stays a separate approved step.
