---
name: gh-api-write-guard
description: Use when installing or changing the PreToolUse hook that stops an agent's honest or accidental changes to GitHub objects an administrator owns (repository and organization rulesets, branch protection, environments, the default branch) through gh api, gh repo edit, curl or wget, when switching on its one allowed write (creating a branch ruleset under a verified ask), or when a command was just refused with a gh-api-write-guard message. Ships the hook, the installation-file writer and its tests.
version: 1.1.0
---

# gh-api-write-guard

A Claude Code `PreToolUse` hook on `Bash`, in `scripts/gh-api-write-guard.py`. Exit 2 blocks the call and stderr says why. `scripts/gh-api-write-guard.py --version` prints the hook version.

## What it refuses

Everything in this section holds only when the hook can read the call. What it cannot read, or reads wrongly, is under "Known limits".

- Changes to GitHub objects an administrator owns: ruleset paths, branch protection, environments (except a secret set or delete), every `orgs/` and `organizations/` path, and GraphQL mutations on branch protection, rulesets and environments.
- PUT, PATCH and DELETE of a ruleset through `gh api`, `curl` and `wget`, GitHub Enterprise `api/v3/` URLs included.
- Default-branch changes: a repository PATCH that sets `default_branch` or has a body the hook cannot inspect, and `gh repo edit --default-branch`, also in their `curl` and `wget` forms.
- `curl` and `wget` writes of any method to a rulesets URL, and GraphQL writes through them that name a ruleset mutation or have a body the hook cannot read.
- A `gh alias` definition that could later make a protected write, judged when it is set: `gh alias import`, a shell alias (`!` or `--shell`), an expansion the hook cannot read, and one that is or can be completed into an `api` call or a `repo edit`.

The `curl` and `wget` check judges a write by its destination and over-refuses on purpose: a write is refused when a word's first token names a GitHub host, when its text holds `rulesets`, or when the host or an earlier path segment is written in a way the hook cannot read (computed, globbed, percent-encoded, non-ASCII, a dot segment, a doubled slash, curl `--variable` or `--expand-url`). So `/items/$ID/comments` on a local API needs the literal URL. A body value shaped like `user@host.tld/repos/o/r`, or a file operand shaped like `repos/o/r` (`-o repos/o/r`), is refused too.

A program name computed at run time (`$g`) is treated as possibly `gh` for `alias` and `repo edit --default-branch`, and on a line that defines a function `gh` arguments are not taken as data. When `gh repo edit` is written literally, an argument computed at run time is refused unless it is the quoted value of a text flag such as `--description`, or joined to a literal long flag with `=` and quoted. A line that names `gh` and assigns more, or longer, values than the hook expands is refused. A line the hook cannot parse that holds the word `alias` or `repo edit` is refused. Hook input that is not valid JSON is refused.

## Known limits

These are classes, not a complete list. The open list, with examples, is in `plans/2026-12-31-gh-api-write-guard-fail-closed.md` in the skill's source repository.

- Commands built at run time: expansion forms, brace expansion, values from `read`, loops or substitutions, computed or split words.
- Shells fed indirectly: `eval` or `sh -c` with extra variables, options between `-c` and the script, a here-string, heredoc or pipe.
- Other spellings: flags before the subcommand, a branch rename through the API, GraphQL mutations outside the three kinds above (`updateOrganization`), lines the hook cannot parse.
- `curl` and `wget` destinations the hook does not see: a GitHub URL after other text in a word, a URL built at run time (`"$BASE/r"`), a computed last segment, a host named only in `Host:`, `--resolve` or `--connect-to`, a GitHub Enterprise host without `github` in its name, URLs read from a file, `curl -K`.
- Other clients and scripts.

Known false positive: prose that mentions `eval`, `source`, `xargs` or `exec` and `api` can be refused (`echo "do not source the api docs"`).

Scope: it stops honest and accidental writes. Obfuscated spellings, and a process that holds an administrator credential, are out of scope; the real control is credential permissions. A same-user process can also replace the hook.

## The one allowed write: create a branch ruleset

A create adds a ruleset and cannot remove or weaken a check in an existing one. It is **off by default**. It is switched on only by an installation file the user owns, outside any repository:

```
python3 <skill dir>/install_config.py --doppler-project <project> --doppler-config <config> \
  --owner <owner> --ask-repository <owner>/<repo> --authority-key <key> [--gh-path /abs/gh] [--aec-path /abs/aec]
python3 <skill dir>/install_config.py --remove      # creation off again
```

`<skill dir>` is the installed skill directory (the one holding this file). Run the writer from there: it loads the hook from `scripts/` beside itself, so a copy of the hook alone cannot run it.

The file is `~/.config/gh-api-write-guard/install.json`, mode 0600. A missing, untrusted, unreadable or malformed file means every create is refused. The hook reads the home directory from the account database, never from `$HOME`.

With the file in place, a create passes only in exactly this single-command shape:

```
doppler run --only-secrets GH_TOKEN -p <project> -c <config> -- gh api -X POST repos/<owner>/<repo>/rulesets --input <file>  # ask: <issue URL>
```

- `<project>`, `<config>`, `<owner>` equal the installation values; the payload file says `"target": "branch"`; no `-f`/`-F`, no stdin payload, no `--hostname`, no environment assignment, no chaining.
- The ask URL is a direct URL of an open issue labelled `ask` in the configured ask repository (not a comment URL), and its text holds a whole line `ruleset: <owner>/<repo> <payload-file-name>`.
- `aec authority check <authority key> --actor $AEC_ACTOR --gate ask_complete=pass --gate poa_rules_hold=pass` exits 0. The `aec` authority policy entry for the key must list those two gates under `requires`: `aec` ignores a gate the entry does not name, so a key without them proves nothing. `AEC_ACTOR` is the actor name that entry authorizes, and it must be set in the environment the hook runs in (the Claude Code process), for example exported in the shell profile that starts the session.
- The marker covers one command, once. The hook checks names, not payload bytes.

## Trust

`gh`, `aec` and the installation file all pass one trust check, at install and on every call: owned by root or the current user, no group or other write bit, and no write-granting ACL on the file or any directory above it (`ls -lde` on macOS, `getfacl` where present; an unreadable ACL means refuse). They are found only by the absolute paths in the installation file, or in a fixed system list. Never through `PATH`. A configured path that fails the check is not replaced by a fallback.

## Wiring it

Copy `scripts/gh-api-write-guard.py` to an owner-only location such as `~/.claude/hooks/gh-api-write-guard.py` (mode 0755, no group or other write), then wire it by hand into the user settings, `~/.claude/settings.json`, as a user-scope hook:

```
{"hooks": {"PreToolUse": [{"matcher": "Bash", "hooks": [{"type": "command", "command": "python3 ~/.claude/hooks/gh-api-write-guard.py", "timeout": 10}]}]}}
```

AEC users: the hand-installed user hooks guide in the AEC documentation (file `hand-installed-user-hooks.md`) describes hand-installing a user-scope hook. Then run the installer above if you want the one allowed create. The running version is what the hand-wired command itself reports: run the exact command the user settings call, with `--version`. A manifest or a skill directory is not evidence.

A machine counts as rolled out only when all hold: the settings' own command answers `--version` with the new hook version, the user settings call the installed copy, the installation file has all five values, and a create in the exact shape above, with a real open ask, is allowed.

## Tests

`pytest gh-api-write-guard/tests` (`guardlib.py` is the shared harness, `ported_rows.json` the earlier guard's rows):

- `test_rule_quoted_words.py`: an `xargs`, `eval`, `exec` or `source` word inside a reader's own arguments is data; where the shell would run it, it is refused.
- `test_review_round1.py`, `test_review_round2.py`: regression rows pinned from the adversarial review rounds, one test per finding.
- `test_rule_ported_table.py`: the earlier guard's refusal and allowance tables on synthetic names; the creates it allowed that this version refuses are pinned.
- `test_rule_ruleset_writes.py`: ruleset PUT, PATCH, DELETE, GraphQL, curl, wget and default-branch rows.
- `test_create_allowed.py`: the one allowed shape and every way off it.
- `test_trust_check.py`: ownership, mode bits, ACLs, symlinks, no fallback.
- `test_envelope.py`: the real stdin envelope with stub `doppler` and `gh`: zero sends for refused forms, exactly one for the allowed create.
- `test_real_parser.py`: quoting, chaining, heredocs, `gh alias`, computed program names and function definitions.
- `test_install_config.py`, `test_generic.py` (no maintainer vocabulary on any shipped file).
