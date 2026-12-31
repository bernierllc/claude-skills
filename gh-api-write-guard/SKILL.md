---
name: gh-api-write-guard
description: Use when installing or changing the PreToolUse hook that stops an agent's honest or accidental changes to GitHub objects an administrator owns (repository and organization rulesets, branch protection, environments, the default branch) through gh api, gh repo edit, curl or wget, when switching on its one allowed write (creating a branch ruleset under a verified ask), or when a command was just refused with a gh-api-write-guard message. Ships the hook, the installation-file writer and its tests.
version: 1.1.0
---

# gh-api-write-guard

A Claude Code `PreToolUse` hook on `Bash`, in `scripts/gh-api-write-guard.py`. Exit 2 blocks the call and stderr says why. `scripts/gh-api-write-guard.py --version` prints the hook version.

## What it refuses

- Any change, when the hook can read the call, to GitHub objects an administrator owns: ruleset paths, branch protection, environments (except a secret set or delete), every `orgs/` and `organizations/` path, GraphQL mutations on branch protection, rulesets and environments (other GraphQL mutations, `updateOrganization` included, are not refused).
- **PUT, PATCH and DELETE of a ruleset** through `gh api`, `curl` and `wget`, GitHub Enterprise `api/v3/` URLs included, when the hook can read the call. The forms under "Not closed" below get past it.
- **Default-branch changes**, when the hook can read the call (see "Not closed" below): a repository PATCH that sets `default_branch` or whose body cannot be inspected, and `gh repo edit --default-branch`, also in their `curl` and `wget` forms.
- `curl` and `wget` writes of any method to a rulesets URL, and GraphQL writes through them that name a ruleset mutation or whose body cannot be read.

The `curl` and `wget` check judges a write by its destination, so, except as under "Known limits" below, it over-refuses on purpose: any write whose command text holds a GitHub-named host or URL (even inside a body bound for another service), any write whose text contains `rulesets`, and any host written in a way the hook cannot read (computed, globbed, percent-encoded or non-ASCII) is refused, and so is any URL path that could be rewritten before it is sent (a percent escape, a dot segment, a doubled slash) or built with curl `--variable` or `--expand-url`. A computed value anywhere but the last path segment is refused too (it could expand to `repos/o/r`), so `/items/$ID/comments` on a local API needs the literal URL; a computed last segment after a literal prefix, such as a webhook token, stays open. A body value shaped like `user@host.tld/repos/o/r`, or a file operand shaped like `repos/o/r` (for example `-o repos/o/r`), is refused as well, because the hook does not know which options take a file. A dotless host such as `localhost` with an API-shaped path that holds a percent escape or a doubled slash (`localhost/api/items/%7Eme`) is refused too, and so is a file or format operand whose first part is computed or escaped and whose rest reads as an API path (`-o "$OUT/api/resp.json"`, `-w '%{http_code}/api/x'`).

Known limits of that check: a computed last segment that expands to `../repos/o/r/...` on a GitHub Enterprise host with a literal prefix; a host named only in a `Host:` header, `--resolve` or `--connect-to`; a GitHub Enterprise host whose name lacks `github` (for example `*.ghe.com`); a URL built entirely at run time, including a computed host with a short literal path (`"$BASE/r"`), which is not judged; URLs read from a file (`curl --url @file`, `wget -i`); and other clients, scripts or `curl -K` config files.

`gh alias` is judged when the alias is set, because it runs later under a name the hook never sees: `gh alias import`, a shell alias (`!` or `--shell`), an expansion the hook cannot read, and an expansion that is or can be completed into an `api` call or a `repo edit` are all refused. A program name computed at run time (`$g`) is treated as possibly `gh` for `alias` and `repo edit --default-branch`, and on a line that defines a function `gh` arguments are not taken as data. Unquoted variables assigned on the same line are expanded for the `alias` and `repo edit` checks. Quoted ones are filled in for `eval` and for the first argument after `-c` (or after `-c --`) of `sh`, `bash`, `zsh`, `dash` or `ksh`, and only when every variable in that text is assigned on the line. When `gh repo edit` is written literally, an argument computed at run time is refused unless it is the quoted value of a text flag such as `--description`, or joined to a literal long flag with `=` and quoted. A line that names `gh` and assigns more, or longer, values than the hook expands is refused. A line the hook cannot parse that holds the word `alias` or `repo edit` is refused, whatever program it names. Hook input that is not valid JSON is refused. These refusals do not cover every spelling: `bash <<< 'gh alias import x.yml'` and `gh alias --clobber=true set z api` are still allowed.

Not closed, among others: a default-branch change or a `gh alias import` behind an extra unset variable (`eval "$C" "$x"`), a `gh alias set` behind one in `bash -c "$C $x"` or `sh -c`, a computed `repo` or `edit` word, options between `-c` and the script, a here-string, heredoc or pipe into a shell, flags before the subcommand, brace expansion, a branch rename through the API, a `gh api` PATCH of a repository on a line the hook cannot parse (`D=${1:-$(pwd)}; gh api -X PATCH repos/o/r --input "$D/b.json"`), and other expansion forms.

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
