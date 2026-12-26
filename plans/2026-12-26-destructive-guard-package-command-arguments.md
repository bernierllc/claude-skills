# destructive-guard: know which packages run their arguments

Status: planned, priority P3. Owner: the claude-skills cop. Origin: the last Codex review of https://github.com/bernierllc/claude-skills/pull/247 (destructive-guard 0.5.0), accepted there as a known limit. Tracker: https://app.notion.com/p/Follow-up-destructive-guard-package-command-exemption-npx-cowsay-doppler-run-over-block-P3-4424efecc95a811c8252fd0fcf23cb63

## What happens

`npx`, `npm exec` and `bunx` start a package and hand it the rest of the words. Some packages only use those words as text, others run them as a command. The guard treats every package as one that runs them.

| Command | Before 0.5.0 | 0.5.0 | What really happens |
|---|---|---|---|
| `npx cowsay git reset --hard` | refused | refused | prints the words |
| `npx cowsay bash -c 'git reset --hard'` | refused | refused | prints the words |
| `npx cowsay doppler run -- git reset --hard` | refused | refused | prints the words |
| `npx cowsay doppler run --command='git reset --hard'` | allowed | refused | prints the words |
| `npx cross-env A=1 git reset --hard` | refused | refused | runs the reset |
| `npx cross-env A=1 doppler run --command='git reset --hard'` | allowed | refused | runs the reset |
| `npx cowsay doppler run --command='git status'` | allowed | allowed | prints the words |

The fourth row is the one the review reported. It is the same false refusal the first three rows always had, now also for doppler's `--command`. The sixth row is why 0.5.0 does not allow it: from the words alone the two commands look the same.

Priority P3: only a command that carries a destructive command as text is affected, the refusal is the safe direction, and running the text without the package, or writing it to a file, avoids it.

## Root cause

The guard has no knowledge of what a package does with its arguments. `npx_script()` lists every way npx could read its words, and `check()` tests each of them as a command. For words after an unknown package that is the only safe reading.

A package name alone does not settle it either. `npx NAME` starts whatever `NAME` resolves to: a binary in the project's `node_modules/.bin`, a local or global install, or the registry's latest version. A project can have its own `cowsay` that runs its arguments.

## Correct fix

Skip the arguments of a package command only when both of these are established:

1. Which program starts. The name, with npx's own options read exactly (`-p` / `--package`, `-c`, `--`), resolves to a known package at a known version. Anything the guard cannot resolve, such as a path, a URL, a git reference, an alias (`npm:`), a tag, or a name whose local binary is not from that package, keeps today's reading.
2. That this program treats its arguments as data. That comes from a short list kept with the guard, each entry with the package name, the versions checked and the reason. No wildcard, and no rule derived from a package's name or description.

Everything else stays refused as today. The list starts empty, and an entry is added only for a package that agents were really refused on, taken from the guard's own log or a transcript.

Do not:

- add an exemption for `--command` alone. That would allow `npx cross-env A=1 doppler run --command='git reset --hard'`.
- list the packages that run their arguments (`cross-env`, `dotenv-cli`, `concurrently`, ...) and allow the rest. A package missing from that list would be allowed.
- run `npx` or read the registry from the hook.

An exemption allows commands that the guard refuses today, so it is a loosening. It needs the maintainer's approval as a change to an enforcement hook, unlike 0.5.0, which only added refusals.

## Before building it

Count the refusals first. For 0.5.0 the count is zero: of 7,546 commands with doppler in 2,655 local agent transcripts, 45 are newly refused, and none of them runs doppler behind `npx`, `npm exec`, `npm x` or `bunx`. Rows 1 to 3 of the table, which were refused before 0.5.0 too, are not counted yet.

If that count is zero as well, close this plan as "not needed" and keep the limit documented.

## Tests that change

In `destructive-guard/tests/test_doppler.py`, on 0.5.0:

- `test_doppler_behind_another_command` pins `npm exec -- foo doppler run --command 'git reset --hard'` as refused. It stays refused, because `foo` is unknown.
- Every row of the table above becomes a test. For a listed package rows 1 to 4 become allowed. Rows 5 and 6 stay refused.

New tests: a listed name that resolves to a local binary from another package, a listed name with a version outside the checked range, `-p other listed-name`, `-c`, and a listed package name behind `sudo`, `env` and `xargs`. All stay refused.

## Done when

- The count above is recorded here, with the decision to build or close.
- If built: the before and after probe shows as newly allowed only commands whose program is on the list, and nothing newly refused.
