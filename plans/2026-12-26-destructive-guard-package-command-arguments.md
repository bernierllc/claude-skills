# destructive-guard: know which packages run their arguments

Status: planned, priority P3. Owner: the claude-skills cop. Origin: the last Codex review of https://github.com/bernierllc/claude-skills/pull/247 (destructive-guard 0.5.0), accepted there as a known limit. Tracker: https://app.notion.com/p/Follow-up-destructive-guard-package-command-exemption-npx-cowsay-doppler-run-over-block-P3-4424efecc95a811c8252fd0fcf23cb63

## What happens

`npx`, `npm exec` and `bunx` start a package and hand it the rest of the words. Some packages only use those words as text, others run them as a command. The guard treats every package as one that runs them.

| Command | Before 0.5.0 | 0.5.0 | What really happens |
|---|---|---|---|
| `npx cowsay git reset --hard` | refused | refused | runs nothing |
| `npx cowsay bash -c 'git reset --hard'` | refused | refused | runs nothing |
| `npx cowsay doppler run -- git reset --hard` | refused | refused | runs nothing |
| `npx cowsay doppler run --command='git reset --hard'` | allowed | refused | runs nothing |
| `npx cross-env A=1 git reset --hard` | refused | refused | runs the reset |
| `npx cross-env A=1 doppler run --command='git reset --hard'` | allowed | refused | runs the reset |
| `npx cowsay doppler run --command='git status'` | allowed | allowed | runs nothing |

`cowsay` reads some of the words as its own options (`-c`, `--command=...`) and prints the rest. It runs none of them.

The fourth row is the one the review reported. It is the same false refusal the first three rows always had, now also for doppler's `--command`. The sixth row is why 0.5.0 does not allow it: from the words alone the two commands look the same.

Priority P3: only a command that carries a destructive command as text is affected, the refusal is the safe direction, and running the text without the package, or writing it to a file, avoids it.

## Root cause

The guard has no knowledge of what a package does with its arguments. `npx_script()` lists every way npx could read its words, and `check()` tests each of them as a command. For words after an unknown package that is the only safe reading.

A package name alone does not settle it either. `npx NAME` starts whatever `NAME` resolves to: a binary in the project's `node_modules/.bin`, a local or global install, or the registry's latest version. A project can have its own `cowsay` that runs its arguments.

## Correct fix

Skip an argument of a package command only when all three of these are established:

1. Which program starts, and what starts it. Everything between the typed command and the program is verified for this call: the runner, the environment and configuration it reads (npm's `script-shell`, for example, names another interpreter while the package stays the same), the interpreter and the program's files. If any part is unknown, today's reading stays. The runner's own options are read exactly (`-p` / `--package`, `-c`, `--`), and the name resolves, in the directory the runner starts in, to an installed program whose files match a hash recorded in the list. The name and version a local package states about itself are not proof, because any project can write them. Anything the guard cannot check this way keeps today's reading: a package npx would still have to download, a path, a URL, a git reference, an alias (`npm:`) or a tag.
2. That this program treats this argument as data. That comes from a short list kept with the guard, each entry with the package name, the versions checked, their hashes, the argument positions and options that are only data, and the reason. An option that loads a file or starts something is not data. No wildcard, and no rule derived from a package's name or description.
3. That the shell does nothing with it first. Substitutions, redirections, pipes and the other commands on the line run whatever the package does, so they are checked as today. A package command whose output goes into a pipe, a substitution or a file gets no exemption, because the text could be run from there. Checked as today is also everything a wrapper such as `sudo`, `env` or `xargs` adds.

The runner's options and where the package's arguments begin come from the shared shell reader, step 2 of `2026-12-03-destructive-guard-parser-split-threat-model.md`. Do not add a second option parser to this guard. Case 10 of `2026-12-26-destructive-guard-shell-assignment-scan.md` needs the same thing, a way to mark arguments as data, so build it once. The move to the shared reader itself allows nothing new: its parity table lets no case pass that is refused today. This plan comes after it, and lists each command it newly allows as a named exception in that table.

Everything else stays refused as today. The list starts empty, and an entry is added only for a package that agents were really refused on, taken from the guard's own log or a transcript.

Do not:

- add an exemption for `--command` alone. That would allow `npx cross-env A=1 doppler run --command='git reset --hard'`.
- list the packages that run their arguments (`cross-env`, `dotenv-cli`, `concurrently`, ...) and allow the rest. A package missing from that list would be allowed.
- run `npx` or read the registry from the hook.

An exemption allows commands that the guard refuses today, so it is a loosening. It needs its own approval by the maintainer as a change to an enforcement hook. The approval of 0.5.0 does not cover it: that release added the doppler checks and an exception for exact `doppler run` commands that the installer has to configure.

## Before building it

Count the refusals first. For 0.5.0 the count is zero: of 7,546 commands with doppler in 2,655 local agent transcripts, 45 are newly refused, and none of them runs doppler behind `npx`, `npm exec`, `npm x` or `bunx`. Rows 1 to 3 of the table, which were refused before 0.5.0 too, are not counted yet.

If that count is zero as well, close this plan as "not needed" and keep the limit documented.

## Tests that change

In `destructive-guard/tests/test_doppler.py`, on 0.5.0:

- `test_doppler_behind_another_command` pins `npm exec -- foo doppler run --command 'git reset --hard'` as refused. It stays refused, because `foo` is unknown.
- Every row of the table above becomes a test. For a listed package rows 1 to 4 become allowed. Rows 5 and 6 stay refused.

New tests. Each one carries a destructive command, as in rows 1 to 4, and is refused both before and after the exemption:

- a listed name that resolves to a local binary from another package
- a local program that states the listed name and version but has other files
- a listed name with a version outside the checked range, or not installed
- `-p other listed-name`
- a listed package started with another interpreter: `npm_config_script_shell` in the environment, or `script-shell` in an npm configuration file
- the runner's own `-c`: `npx -c 'git reset --hard'`, also with `-p listed-name`. A `-c` after the package name belongs to the package and is a separate test, decided by the list entry.
- an argument the list entry does not name as data
- shell content around a listed package: `npx cowsay "$(git reset --hard)"`, `npx cowsay hi; git reset --hard`, `npx cowsay git reset --hard | sh`, `$(npx cowsay git reset --hard)`
- a listed package behind `sudo`, `env` and `xargs`

## Done when

- The count above is recorded here, with the decision to build or close.
- If built: the before and after probe shows as newly allowed only commands whose program is on the list, and nothing newly refused.
