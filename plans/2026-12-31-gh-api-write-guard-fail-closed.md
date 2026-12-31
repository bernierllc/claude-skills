---
status: planned
owner: claude-skills project manager thread
---

# gh-api-write-guard: fail closed on non-literal gh commands

Status: planned. Priority P1. Owner: the claude-skills project manager thread. Context: PR https://github.com/bernierllc/claude-skills/pull/254.

## Root cause

The guard models shell expansion to learn what a line will run. Bash has more ways to build a command than the guard models, so each review round finds another form. This is separate from the reader-list root cause in `2026-12-29-gh-api-write-guard-real-parser.md`.

## Open bypasses as of 1.2.4

All need only one command line.

- Parameter expansion forms: `${g:-gh}`, `${g:2}`, `${g/GH/gh}`, `${!n}`.
- A shell reading a heredoc or a pipe: `bash <<'E'` or `cat <<E | bash` around `gh alias set` or `gh repo edit --default-branch`. Present since before 1.2.0.
- Values set by `read`, `for`, `printf -v`, positional parameters, `$(...)`, arrays or a changed `IFS`.
- More than 64 assignments to one name push the later, dangerous value out of the list that is checked.
- One unset extra variable makes `_fill` return nothing, so `eval "$C" "$x"` and `bash -c "$C $x"` are allowed.
- A quoted or split `edit` word: `e=edit; gh repo "$e" "$f" dev`. `repo_edit_computed` reads the words as written, not expanded.
- A here-string into a shell: `bash <<< "$C"`.
- Options between `-c` and the script: `bash -c -e "$C"`.

Closed in 1.2.4: `bash -c -- "$C"`, `sh -c -- "$C"`, and computed long flags such as `--"$x"` or `--default-"$x"`.

## Known over-refusal

`GIT_DIR=` or `GIT_WORK_TREE=` before `git commit -F -` is still judged as if the message could run. Only the `-m` form reads past those two words.

## Correct fix

Stop expanding. When a line could resolve to `gh api` (write), `gh alias set|import` or `gh repo edit`, require the program, the subcommand and every argument that could carry a method, path or flag to be literal, and refuse otherwise with a message that names the fix: write the literal command. A shell fed by a heredoc or a pipe counts as non-literal. Remove `readings`, `_assigned`, `_fill` and `shell_text` once this covers their rows.

## Design questions to settle first

1. What makes a line one that could resolve to gh: the word `gh` anywhere, a computed program name, or a shell reading stdin.
2. Which ordinary lines this would refuse (`"$PYTHON" script.py`, `bash <<E` setup scripts). Measure against recorded commands before choosing.
3. Whether any computed value stays allowed, for example `--body "$x"` or a path segment in a GET.

## Affected surfaces

`gh-api-write-guard/scripts/gh-api-write-guard.py`, its tests, `SKILL.md`, the manifest. Installing the hook stays a separate approved step.
