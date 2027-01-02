---
name: gh-api-write-guard
description: Use when installing or changing the PreToolUse hook aimed at an agent's honest or accidental changes to GitHub objects an administrator owns (repository rulesets, branch protection, environments, the default branch, and anything under an orgs/, organizations/ or enterprises/ path) through gh api, gh repo edit, curl or wget (it refuses the forms it can read; some get past), when switching on its one allowed write (creating a branch ruleset under a verified ask), or when a command was just refused with a gh-api-write-guard message. Ships the hook, the installation-file writer and its tests.
version: 1.2.0
---

# gh-api-write-guard

A Claude Code `PreToolUse` hook on `Bash`, in `scripts/gh-api-write-guard.py`. Exit 2 blocks the call and stderr says why. The line is parsed by `scripts/parable.py` (the MIT-licensed [Parable](https://github.com/ldayton/Parable) shell parser, v0.1.0, unmodified apart from a licence header), which must sit beside the hook. `scripts/gh_api_write_guard_v110.py`, the released 1.1.0 hook byte for byte, also sits beside it: a line the new checks allow is judged again by 1.1.0, so the hook refuses whatever either refuses. That keeps 1.1.0's false positives. A line the hook cannot finish judging within 7 seconds is refused, whatever it contains. `scripts/gh-api-write-guard.py --version` prints the hook version.

Vendored parser: `src/parable.py` of https://github.com/ldayton/Parable at commit `5b23c838111f1c9c2cb3ef5f1e8170ebc2ce9abe` (the same bytes as tag `v0.1.0`), with the MIT license text in the file's header. SHA-256 of `scripts/parable.py`: `cf768550f4e60afe94a5dd19cb7f2005ed22bf7fa071c58f4cfe5bb1ab85051e`. The tests fail if the file and this line differ.

## What it refuses

Known exceptions are in "Known limits".

- A change to a ruleset, branch protection, an environment, or an object under an `orgs/`, `organizations/` or `enterprises/` path, when the hook can read the call.
- A default-branch change, when the hook can read the call.
- A `gh alias` definition that could make such a change later, when the hook can read the call.
- A `curl` or `wget` write to a GitHub host, or to a destination that could be one of the above, when the hook can read the call. It over-refuses on purpose.

## Known limits

These pass, or can pass. They are classes, not a complete list; the open list, with examples, is in `plans/2026-12-31-gh-api-write-guard-fail-closed.md` in the skill's source repository. They apply to ruleset creation too.

- Allowed by design: an environment secret set or delete, the one ruleset create below, and a quoted computed value of a `gh repo edit` text flag such as `--description`.
- Commands built at run time: expansion forms, brace expansion, values set while the line runs, computed or split words.
- Words or scripts fed in indirectly: `xargs` into `gh repo edit`, `eval` or `sh -c` with extra variables, options between `-c` and the script, a here-string, heredoc or pipe into a shell.
- Other spellings and commands: flags before the subcommand, a branch rename through the API, `gh variable` and `gh secret` with `--org` and `gh variable` with `--env`, GraphQL mutations other than branch protection, ruleset and environment ones (`updateOrganization`), lines the hook cannot parse.
- `curl` and `wget` destinations the hook does not see: a globbed host using `*` or `?`, a non-ASCII path, a GitHub URL after other text in a word, a URL built at run time, a computed last segment, a host named only in `Host:`, `--resolve` or `--connect-to`, a GitHub Enterprise host without `github` in its name, URLs read from a file, `curl -K`.
- Organization and enterprise objects reached by other path roots: `teams/`, `scim/`, `admin/` and `enterprise/`.
- Other clients and scripts.
- Hook input that is valid JSON of an unexpected shape.
- False refusal: a `<#` or `>#` (`ls <#x`) never finishes parsing, so the command is refused after 7 seconds, though 1.1.0 allowed it. Put a space and a file name after the redirect, or drop it.
- The simplest heredoc shape passes 1.1.0 and 1.2.0: `cat <<E`, then `$(gh repo edit --default-branch dev)`, then `E`, each on its own line.
- Substitutions inside an unquoted heredoc body. The two shapes below pass 1.1.0 and 1.2.0, and bash 3.2 and 5 both run the command:

  ```bash
  x=$(cat <<E
  `gh repo edit --default-branch dev`
  E
  )
  ```

  ```bash
  cat <<E
  $(( '$(gh repo edit --default-branch dev)' ))
  E
  ```

Known false positives: a line that mentions `eval`, `source`, `xargs`, `parallel` or `exec` and `api` can be refused, in prose (`echo "do not source the api docs"`) or as a real command (`source .env && curl https://api.example.com/x`).

Scope: it is aimed at honest and accidental writes; some get past ("Known limits"). Obfuscated spellings, and a process that holds an administrator credential, are out of scope; the real control is credential permissions. A same-user process can also replace the hook.

## The one allowed write: create a branch ruleset

A create adds a ruleset and cannot remove or weaken a check in an existing one. It is **off by default**. It is switched on only by an installation file the user owns, outside any repository:

```
python3 <skill dir>/install_config.py --doppler-project <project> --doppler-config <config> \
  --owner <owner> --ask-repository <owner>/<repo> --authority-key <key> [--gh-path /abs/gh] [--aec-path /abs/aec]
python3 <skill dir>/install_config.py --remove      # creation off again
```

`<skill dir>` is the installed skill directory (the one holding this file). Run the writer from there: it loads the hook from `scripts/` beside itself, so a copy of the hook alone cannot run it.

The file is `~/.config/gh-api-write-guard/install.json`, mode 0600. With a missing, untrusted, unreadable or malformed file the hook allows no create that it reads; "Known limits" says what it does not read. The hook reads the home directory from the account database, never from `$HOME`.

With the file in place, a create passes only in exactly this single-command shape:

```
doppler run --only-secrets GH_TOKEN -p <project> -c <config> -- gh api -X POST repos/<owner>/<repo>/rulesets --input <file>  # ask: <issue URL>
```

- `<project>`, `<config>`, `<owner>` equal the installation values; the payload file says `"target": "branch"`; no `-f`/`-F`, no stdin payload, no `--hostname`, no environment assignment, no chaining.
- The ask URL is a direct URL of an open issue labelled `ask` in the configured ask repository (not a comment URL), and its text holds a whole line `ruleset: <owner>/<repo> <payload-file-name>`.
- `aec authority check <authority key> --actor $AEC_ACTOR --gate ask_complete=pass --gate poa_rules_hold=pass` exits 0. The `aec` authority policy entry for the key must list those two gates under `requires`: `aec` ignores a gate the entry does not name, so a key without them proves nothing. `AEC_ACTOR` is the actor name that entry authorizes, and it must be set in the environment the hook runs in (the Claude Code process), for example exported in the shell profile that starts the session.
- The marker covers one command, once. The hook checks names, not payload bytes.

## Trust

`gh`, `aec` and the installation file all pass one trust check on every call. At install the writer checks the installation file, and checks `gh` and `aec` only when `--gh-path` or `--aec-path` is given. The check is: owned by root or the current user, no group or other write bit, and no write-granting ACL on the file or any directory above it (`ls -lde` on macOS, `getfacl` where present; an unreadable ACL means refuse). A configured `gh` or `aec` path inside a git working tree or the working directory is also refused; the one exception is that a `.git` at `/opt/homebrew` or `/usr/local` itself does not count. They are found only by the absolute paths in the installation file, or in a fixed system list. Never through `PATH`. A configured path that fails the check is not replaced by a fallback.

## Wiring it

Copy all three of `scripts/gh-api-write-guard.py`, `scripts/parable.py` and `scripts/gh_api_write_guard_v110.py` into the same owner-only directory, such as `~/.claude/hooks/` (no group or other write on any of them; the hook mode 0755), then wire it by hand into the user settings (upgrading from 1.1.0 or earlier: copy `parable.py` and `gh_api_write_guard_v110.py` first and the hook last, because the new hook without them, or with either one changed, refuses every command it is asked about, including the `cp` that would add them), `~/.claude/settings.json`, as a user-scope hook:

```
{"hooks": {"PreToolUse": [{"matcher": "Bash", "hooks": [{"type": "command", "command": "python3 ~/.claude/hooks/gh-api-write-guard.py", "timeout": 10}]}]}}
```

AEC users: the hand-installed user hooks guide in the AEC documentation (file `hand-installed-user-hooks.md`) describes hand-installing a user-scope hook. Then run the installer above if you want the one allowed create. The running version is what the hand-wired command itself reports: run the exact command the user settings call, with `--version`. A manifest or a skill directory is not evidence.

To uninstall the hook, delete its `PreToolUse` entry from the user settings first, then delete `gh-api-write-guard.py`, `parable.py` and `gh_api_write_guard_v110.py` from the hooks directory. That order matters: a settings entry pointing at a missing script makes `python3` exit 2, which blocks every Bash call. `install_config.py --remove` only turns ruleset creation off and leaves the hook running.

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
- `test_real_parser.py`: quoting, chaining, heredocs, `gh alias`, computed program names, function definitions, the installed copy, a missing parser and the time limit.
- `test_install_config.py`, `test_generic.py` (no maintainer vocabulary on any shipped file).
