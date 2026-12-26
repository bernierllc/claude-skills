---
name: destructive-guard
description: Use when installing or changing the PreToolUse guard that blocks destructive shell commands (recursive rm outside scratch dirs, git reset --hard, force or all-branch pushes, git branch -D, git clean without -n, stash drop, database resets, curl writes, production-mutating platform CLI calls). The guard ships with its own vendored shell parser and one test file per rule, and is deployed as an immutable, root-owned release named directly in managed settings.
version: 0.5.0
author: Bernier LLC
---

# Destructive guard

A Claude Code `PreToolUse` hook on `Bash`. Exit 2 blocks the call and stderr tells the agent why.

- `scripts/destructive-guard.py`: the guard. `--selftest` runs its built-in cases.
- `scripts/vendored_pr_guard.py`: a pinned copy of `pr-merge-flow`'s shell parser. The guard loads only this copy, so a change to another skill cannot change what the guard allows.
- `tests/`: pytest suite, `pytest destructive-guard/tests`.

It fails closed. A command the parser cannot tokenize (unbalanced quotes, an unclosed `$(`), hook input without a string `tool_input.command`, and a command whose command word or deciding argument is an expansion it cannot read (`"$x"`, `"$@"`, `$(...)`, `$'...'`) for `rm`, `git`, `curl`, `railway`, `supabase`, `eval` or a shell's `-c` script are all blocked. It follows only cheap, certain values: `$(git branch --show-current)`, `$(mktemp ...)`, and a variable assigned one literal value once in the same command. After a `cd` it cannot follow (`cd "$d"`, `pushd`, a wrapper such as `sudo`), relative paths count as unknown.

`doppler run [options] -- <command>` (and `doppler run --command '<text>'`) is checked as `<command>`, so every rule applies behind doppler too. Doppler runs the `--command` text with `$SHELL` when that ends in a shell it knows, and with `sh` otherwise; the guard always reads the text as `sh`, also for ksh. When the guard's own `$SHELL` is fish, csh or tcsh, or a word anywhere in the command, or in a script it runs, sets `SHELL=` to one of these or to a value the guard cannot read (`SHELL=$(which fish)`), it blocks `--command` whenever Doppler may run the text (not in `doppler run --help`), unless the exact command is allowed below; use `doppler run -- <command>` there. A comment or text in a heredoc that no shell runs does not count, except a comment that names fish, csh or tcsh in a script whose first word is a `SHELL=` of its own. A `SHELL` set in another way (`read SHELL`, `printf -v SHELL`) is not noticed. After a doppler option the guard does not know, it cannot tell where the command begins or which `--command` value counts, so it checks every value and every word as the possible start and blocks if any reading is destructive.

Nothing written into a command (a comment, a marker, a timestamp) unblocks it. Only the person who installs the guard can make exceptions, for exact `doppler run` commands (below). For the rest, the block message asks the agent to have the user run the exact command themselves (`! <command>`). A command that names doppler may hold a token, so the message does not repeat it, and replaces the token in the reason with `[redacted]`. The one waiver is `data-ok: <reason>`, which clears only the check on removing a worktree that holds more than 10 MB of git-ignored data, and is logged to `$DESTRUCTIVE_GUARD_LOG` (default `~/.claude/state/destructive-guard.jsonl`), without the command when it names doppler.

- `MUTATION.md`: how many tests in each rule's own test file fail when its predicate is disabled (`tests/mutation_check.py --write` regenerates it).
- CI: `.github/workflows/destructive-guard.yml` on macOS, path-filtered to this directory. Do not make it a required check.

## Allow exact `doppler run` commands

Some commands are safe only because of the Doppler config they run under: `railway config apply` names no environment, so the guard blocks it, but a config that holds a staging-only token makes it a staging command. The guard cannot see that; the person who installs it can. They list such commands in `allowed-commands.json`, a JSON list of argv lists. There is no such file by default, and the normal rules decide every command.

```json
[
  ["doppler", "run", "-p", "my-project", "-c", "my-config", "--", "railway", "config", "plan"],
  ["doppler", "run", "-p", "my-project", "-c", "my-config", "--", "railway", "config", "apply", "--yes"],
  ["doppler", "run", "-p", "my-project", "-c", "my-config", "--", "bash", "-c", "railway config plan"]
]
```

The first two entries allow plan and apply; the third allows the `bash -c` spelling of plan only. This apply form needs `--yes`: without it and without `--json`, Railway refuses to apply when there is no terminal, as in an agent's shell. Railway then still refuses changes that remove resources unless `--confirm-destructive` is given too; leave that flag out of an entry.

- An entry matches the whole command, word for word. Another config or one more flag does not match, nor does a chained command, a pipe, a redirect, an expansion (in zsh, so is an unquoted `=` at the start of a word or right after `=` or `:`), an unquoted `#` (a comment, or in zsh with `EXTENDED_GLOB` a pattern) or any backslash outside single quotes; then the normal rules decide.
- A quoted word is compared as text. In a `bash -c` entry the script is one such word: the entry allows exactly that script, whatever it does, so list only a script you would allow as a whole.
- Every entry must start with `doppler`, `run`. There are no wildcards.
- The file sits beside `releases/`, so it outlives a release switch: `sudo install -o root -g wheel -m 0644 allowed-commands.json /usr/local/libexec/agent-guard/`. When the guard is not installed as a release, the file sits beside `destructive-guard.py`.
- The guard ignores the whole file, and says so on stderr, when it is malformed, is not a regular file (a symlink counts), has a different owner than the guard, is writable by group or others, or has a macOS ACL.
- Only a root install protects the file. A guard installed under your own account shares that account with the agent, which could write this file, or edit the guard itself.
- List only commands whose Doppler config cannot reach production. The guard does not check that.
- An entry applies in every directory, not only in the one where you tested it. The two checks below must hold wherever the agent can run the command: repeat them in each directory that has its own saved Doppler token or linked Railway project.
- Check which token the agent's shell uses, too. The entry fixes the words `-p my-project -c my-config`, not the credential: a `DOPPLER_TOKEN` in the environment, or a token saved for the directory, may be a service token, which belongs to one config and can select that one instead. In the same environment, run `doppler run -p my-project -c my-config -- sh -c 'echo $DOPPLER_PROJECT $DOPPLER_CONFIG'` to see what is really selected.
- Check the Railway credential as well. The config must hold `RAILWAY_TOKEN`, a project token, which belongs to one environment. Without it, Railway uses a token already in the environment or a saved login, and the environment named by `RAILWAY_PROJECT_ID` and `RAILWAY_ENVIRONMENT_ID`, or else the linked one. `doppler secrets -p my-project -c my-config --only-names` lists the names in the config without their values, and `doppler run -p my-project -c my-config -- railway status` shows the project and environment Railway really uses. Repeat these checks whenever the config or a token changes. Where you can, use `railway config apply --environment <name>` with a non-production environment instead: it needs no entry.

## Install, roll back, uninstall

`install-root.sh` installs a tagged release as root and names it in managed settings. Run it yourself; it needs `sudo`:

```
sudo destructive-guard/install-root.sh <tag> <sha>   # install, or switch to, the release at <sha>
sudo destructive-guard/install-root.sh --uninstall   # remove the guard's managed-settings handler
```

- `<tag>` must resolve to `<sha>` in this checkout. The files come from git objects at `<sha>`, each re-hashed, and land in `/usr/local/libexec/agent-guard/releases/<sha>/` with a `MANIFEST.sha256`. A release is never modified after install; an existing one is reused only if it still matches its manifest and that manifest matches the files fetched for `<sha>`.
- Managed settings (`/Library/Application Support/ClaudeCode/managed-settings.json`) get exactly one handler, `/usr/bin/python3 -I -S <release>/destructive-guard.py` under the `Bash` matcher with `onFailure: "block"`. Every other key and handler is kept. The new file is written beside the old, validated, then renamed into place.
- Rerunning is safe: the same `<tag> <sha>` changes nothing. Roll back by installing the older tag.
- It refuses, before changing anything, when Claude Code is older than 2.1.295, when settings are ambiguous (two guard handlers, a guard under a non-`Bash` matcher, a handler that is not the exact command), or when a directory on the path is writable by anyone but root.
- `--uninstall` refuses while the user's own `~/.claude/settings.json` has no guard hook, under an exact `Bash` matcher, whose script exists, so the machine is never left unguarded.
- `tests/test_install_root.py` drives it against a temp root (`AGENT_GUARD_TEST_ROOT`) without sudo.
