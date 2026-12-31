---
name: gh-api-write-guard
description: Use when installing or changing the PreToolUse hook that stops an agent from changing GitHub objects an administrator owns (repository and organization rulesets, branch protection, environments, the default branch) through gh api, gh repo edit, curl or wget, when switching on its one allowed write (creating a branch ruleset under a verified ask), or when a command was just refused with a gh-api-write-guard message. Ships the hook, the installation-file writer and its tests.
version: 1.2.4
---

# gh-api-write-guard

A Claude Code `PreToolUse` hook on `Bash`, in `scripts/gh-api-write-guard.py`. Exit 2 blocks the call and stderr says why. `scripts/gh-api-write-guard.py --version` prints the hook version.

## What it refuses

- Any change to GitHub objects an administrator owns: ruleset paths, branch protection, environments (except a secret set or delete), every `orgs/` path, GraphQL mutations on those objects.
- **Every PUT, PATCH and DELETE of a ruleset**, through `gh api`, `curl` and `wget`, whatever else is on the line. An agent cannot change or remove an existing ruleset.
- **Default-branch changes**: a repository PATCH that sets `default_branch` or whose body cannot be inspected, and `gh repo edit --default-branch`, also in their `curl` and `wget` forms.
- `curl` and `wget` writes of any method to a rulesets URL, and GraphQL writes through them that name a ruleset mutation or whose body cannot be read.

The `curl` and `wget` check judges a write by its destination, so it over-refuses on purpose: any write whose command text holds a GitHub-named host or URL (even inside a body bound for another service), any write whose text contains `rulesets`, and any host written in a way the hook cannot read (computed, globbed, percent-encoded or non-ASCII) is refused, and so is any URL path that could be rewritten before it is sent (a percent escape, a dot segment, a doubled slash) or built with curl `--variable` or `--expand-url`. A computed value anywhere but the last path segment is refused too (it could expand to `repos/o/r`), so `/items/$ID/comments` on a local API needs the literal URL; a computed last segment after a literal prefix, such as a webhook token, stays open. A body value shaped like `user@host.tld/repos/o/r`, or a file operand shaped like `repos/o/r` (for example `-o repos/o/r`), is refused as well, because the hook does not know which options take a file. A dotless host such as `localhost` with an API-shaped path that holds a percent escape or a doubled slash (`localhost/api/items/%7Eme`) is refused too, and so is a file or format operand whose first part is computed or escaped and whose rest reads as an API path (`-o "$OUT/api/resp.json"`, `-w '%{http_code}/api/x'`).

Known limits of that check: a computed last segment that expands to `../repos/o/r/...` on a GitHub Enterprise host with a literal prefix; a host named only in a `Host:` header, `--resolve` or `--connect-to`; a GitHub Enterprise host whose name lacks `github` (for example `*.ghe.com`); a URL built entirely at run time, including a computed host with a short literal path (`"$BASE/r"`), which is not judged; URLs read from a file (`curl --url @file`, `wget -i`); and other clients, scripts or `curl -K` config files.

`gh alias` is judged when the alias is set, because it runs later under a name the hook never sees: `gh alias import`, a shell alias (`!` or `--shell`), an expansion the hook cannot read, and an expansion that is or can be completed into an `api` call or a `repo edit` are all refused. A program name computed at run time (`$g`) is treated as possibly `gh` for `alias` and `repo edit --default-branch`, and on a line that defines a function `gh` arguments are not taken as data. Unquoted variables assigned on the same line are expanded for the `alias` and `repo edit` checks. Quoted ones are filled in for `eval` and for the first argument after `-c` (or after `-c --`) of `sh`, `bash`, `zsh`, `dash` or `ksh`, and only when every variable in that text is assigned on the line. When `gh repo edit` is written literally, an argument computed at run time is refused unless it is the quoted value of a text flag such as `--description`, or joined to a literal long flag with `=` and quoted. Not closed: an extra unset variable in the nested text (`eval "$C" "$x"`), a computed `repo` or `edit` word, options between `-c` and the script, a here-string or heredoc or pipe into a shell, and other expansion forms. These and other known bypasses are listed in `plans/2026-12-31-gh-api-write-guard-fail-closed.md`. A commit message is not data when `git commit -e` will open it in an editor. Hook input that is not valid JSON is refused too.

**Each command is judged on what it can run, not on the whole line.** A line is split into its commands, and each is checked alone, so a harmless command beside a protected-path word no longer taints its neighbours. These shapes are therefore allowed even when their text names a protected path: the body of a `cat` or `tee` heredoc (data, not code); a message for `git commit` or `gh issue|pr create|comment|edit|review`, fed from stdin (`-F -`, `--body-file -`) or as `"$(cat <<'EOF' ...)"`, or for `git commit` as a literal `-m` value (`git -C` and `gh -R` are read past; none of this applies on a line that defines a function); the arguments of `echo` and `printf` when nothing consumes their output (no pipe, no process substitution); and `xargs -I{}` whose command is a literal read. Everything that can reach a shell stays refused, and judging turns strict for the whole line when a command runs a file (`sh`, `bash`, `source`, `.`, `./x`, an interpreter given a script) or the line holds process substitution (`<(...)`, `>(...)`): then no heredoc or `echo` is treated as inert, and a write-then-run sequence is refused. The same strict judging applies, by default-deny, when the line writes a file (a redirect to a path including `&>` and `>&`, or `tee`) and any command on the line is not a plain reader or has a computed program name. Readers are `cat`, `grep`, `jq`, `echo`, `rm`, `mkdir` and similar (not `rg` or `sort`: `rg --pre` and GNU `sort --compress-program` run programs), `sed` only for a plain substitution (`s/a/b/` with flags `g I i M m p` or digits) or a `p` print script (`p`, `2,4p`, `$p`, `/text/p`), never with `-e`, `-f`, `-l` or any long option (GNU `sed` accepts unique prefixes such as `--fi`), since GNU `sed` can run text through `e`, `1e`, `s///e` or a script file, `gh` only for `issue view|list|comment`, `pr view|list|diff|checks|status` and `run view|list` without `--editor`, `--web` or their short forms, `doppler secrets get`, and `export` or `unset` of `GH_TOKEN` or `GITHUB_TOKEN`. A reader is a bare name (or `/bin/` or `/usr/bin/` copy): `/tmp/true` is a file the line may have written. `git` and `codex` are never readers after a write (an external diff program, a textconv setting, `$EDITOR` or a hook can run a file the line wrote, and `gh pr checkout` runs hooks). A prefix assignment (`PATH=/tmp cat`) or a bare assignment of a variable that steers execution (`PATH`, `EDITOR`, `GIT_*`, `GH_*` except `GH_TOKEN`, `LD_*`, and similar) makes the line strict; a plain loop variable (`r=${p%%:*}`) does not. Anything else (`sh`, `env`, `cp`, `mv`, `make`, `ed`, an interpreter, a path such as `./x`) makes the line strict whether or not it names the file, because it could run what the line wrote. A computed file name needs no special case for the same reason. Text printed inside `$(...)` or backticks is never treated as inert, since the shell runs it. A command that follows an allowed `xargs -I` is still checked. Known over-refusals: an interpreter reading a heredoc after the line wrote a file, `git` or `codex` after a write (write the file in one call and run them in the next), `echo ... || true` or a here-string that names a protected path.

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

- `test_review_round1.py`, `test_review_round2.py`: regression rows pinned from the adversarial review rounds, one test per finding.
- `test_rule_ported_table.py`: the earlier guard's refusal and allowance tables on synthetic names; the creates it allowed that this version refuses are pinned.
- `test_rule_ruleset_writes.py`: ruleset PUT, PATCH, DELETE, GraphQL, curl, wget and default-branch rows.
- `test_create_allowed.py`: the one allowed shape and every way off it.
- `test_trust_check.py`: ownership, mode bits, ACLs, symlinks, no fallback.
- `test_envelope.py`: the real stdin envelope with stub `doppler` and `gh`: zero sends for refused forms, exactly one for the allowed create.
- `test_e2_scope.py`: per-command judging, allowed data heredocs, `echo`/`printf` and `xargs -I`, and the strict-mode shapes that stay refused.
- `test_real_parser.py`: quoting, chaining, heredocs, message text, `gh alias`, computed program names, function definitions, and the false positives of 1.2.0.
- `test_install_config.py`, `test_generic.py` (no maintainer vocabulary on any shipped file).
