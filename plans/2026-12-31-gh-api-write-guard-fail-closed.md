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

- Parameter expansion forms `${g:2}` and `${!n}` as the program when the words after it are computed too (`${g:2} $a $b`, `${!n} $a $b`). `${g:-gh}` and `${g/GH/gh}` in that shape are refused. With a literal tail (`${g:2} repo edit --default-branch main`, `${!n} alias set z api`, `${g:-gh} alias set z api`) the line is already refused.
- A split `alias` word after a prefix the lexer cannot parse: `D=${1:-$(pwd)}; gh al${x:-ias} set z api`. The unparsable-line refusal looks for the literal word.
- A shell reading a heredoc or a pipe: `bash <<'E'` or `cat <<E | bash` around `gh alias set`, `gh alias import` or `gh repo edit --default-branch`.
- Values set while the line runs, for example `read a b c <<< 'alias set z'; gh $a $b $c api`.
- One unset extra variable makes `_fill` return nothing, so `eval "$C" "$x"`, `bash -c "$C $x"` and `sh -c "$C $x"` lines can pass a protected write. Seen passing: `gh repo edit --default-branch`, `gh alias set` and `gh alias import` definitions, and `curl` or `wget` writes under `bash -c` or `sh -c`.
- A computed or split `repo` or `edit` word: `e=edit; gh repo "$e" "$f" dev`. `repo_edit_computed` reads the words as written, not expanded.
- A here-string into a shell: `bash <<< "$C"`.
- `xargs` feeding `gh repo edit` on a line without `api`: `echo --default-branch=dev | xargs gh repo edit o/r`, `printf -- '--default-branch=dev' | xargs gh repo edit`.
- A `curl` or `wget` host globbed with `*` or `?`: `curl -X PATCH https://*.github.com/orgs/o -d billing_email=a@b.c`, the `wget --method=PATCH` form, `curl -X DELETE https://*.github.com/organizations/1`. 1.0.1 allows these too.
- A non-ASCII path (a non-ASCII host is refused): `curl -X DELETE https://example.com/répos/o/r/issues/1`.
- `gh variable set --env` or `--org`, and `gh secret set --org` (finding 13).
- Organization and enterprise objects under other path roots: `gh api -X DELETE teams/1`, `-X DELETE scim/v2/organizations/o/Users/1`, `-X DELETE scim/v2/enterprises/e/Users/1`, `-X DELETE admin/organizations/o` and `-X PATCH enterprise/announcement -f announcement=x` (the last two are GitHub Enterprise Server).
- Valid JSON hook input whose `tool_input` is not an object (finding 7).
- Options between `-c` and the script: `bash -c -e "$C"`.
- `gh alias --clobber=true set z api` (flags before the subcommand, finding 5).
- A GitHub URL after other text in a `curl` or `wget` word: `curl -X DELETE https://example.com/hook -d 'see https://github.com/o/r'`, also `--data-raw` and `--body-data=`. Only the word's first token is inspected.
- A `curl` or `wget` URL the hook cannot see: `curl -X DELETE "$BASE/r"`, a computed last segment on a host that does not name `github`, a host only in `Host:`, `--resolve` or `--connect-to`, an Enterprise host without `github` in its name, `--url @file`, `wget -i`, `curl -K`.
- GraphQL mutations outside branch protection, rulesets and environments (finding 12), and other clients or scripts.

## 1.2.0 keeps 1.1.0's checks as a floor

Reviews of the real-parser change kept finding lines 1.2.0 allowed, 1.1.0 refused and bash runs. 1.2.0 therefore ships the 1.1.0 hook as `scripts/gh_api_write_guard_v110.py` and refuses whatever either refuses. The hand-written lexer is not removed, and its false positives remain. Removing the floor loosens the guard, so it needs its own approval and evidence that the parser path alone refuses everything bash runs that 1.1.0 refused. Owner: claude-skills project manager.

## Also open in 1.2.0: unquoted heredoc bodies

Both pass 1.1.0 and 1.2.0, and bash 3.2.57 and 5 both run the command (probed on 2027-01-01 with a stub `gh`).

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

Fix: read an unquoted heredoc body the way bash expands it, or refuse one that holds `$(` or a backtick on a line that could resolve to a protected `gh` command. Add both shapes as blocked rows.

## Known false positives

- `echo "do not source the api docs"` is refused as `source` feeding `gh api`.
- So is `source .env && curl https://api.example.com/x`, a real `source` beside an ordinary host.

1.1.0 added refusals; `gh-api-write-guard/tests` names the shapes. They close none of the classes above.

## Skill review findings (at e6293914)

Numbers are that review's. It reproduced 1, 2, 3, 5, 6 and 7 by judging command strings, and 4 with the `repo edit` form. The target dates were set by the author of PR 254 on 2026-12-31; the owner may re-date them.

| # | Finding | State | Owner | Target |
|---|---|---|---|---|
| 1 | The numeric `organizations/<id>` path was not protected. | fixed in PR 254 | PR 254 author | done |
| 2 | GitHub Enterprise `api/v3/` URLs passed, ruleset delete included. | fixed in PR 254 | PR 254 author | done |
| 3 | Brace expansion passes, ruleset delete included: `gh {api,-XDELETE} repos/o/r/rulesets/1`, `{gh,api} ...`, `gh {repo,edit} ...`. | open | claude-skills project manager thread | 2027-01-08 |
| 4 | A line the lexer cannot parse is allowed for default-branch changes: `D=${1:-$(pwd)}; gh api -X PATCH repos/o/r --input "$D/b.json"`. PR 254 refuses such a line when it holds the literal word `alias` or `repo edit`. | open | claude-skills project manager thread | 2027-01-08 |
| 5 | Flags before the subcommand skip two checks: `gh repo --default-branch=main edit o/r`, `gh alias --clobber=true set ...`. | open | claude-skills project manager thread | 2027-01-08 |
| 6 | Renaming the default branch passes: `gh api -X POST repos/o/r/branches/main/rename`. | open | claude-skills project manager thread | 2027-01-08 |
| 7 | By reading and probe: a `tool_input` that is not an object raises outside the `try`, so the hook does not block. | open | claude-skills project manager thread | 2027-01-08 |
| 8 | Other expansion forms pass (the list above). | open | claude-skills project manager thread | 2027-01-08 |
| 9 | Absolute claims in `SKILL.md` and the docstring, and no `gh alias` refusal in the docstring. | fixed in PR 254 | PR 254 author | done |
| 10 | The Tests list omitted `test_rule_quoted_words.py`. | fixed in PR 254 | PR 254 author | done |
| 11 | The real-parser plan's Outcome heading said 1.2.0. | fixed in PR 254 | PR 254 author | done |
| 12 | From the Cursor review of 1c00218: GraphQL organization mutations pass (`updateOrganization`, `deleteOrganization`). `SKILL.md` now says so. | open | claude-skills project manager thread | 2027-01-08 |
| 13 | Organization and environment variables and organization secrets pass through `gh variable set --env` or `--org` and `gh secret set --org`. 1.0.1 allows these too. | open | claude-skills project manager thread | 2027-01-08 |

From the earlier review at 9351406b: its computed flag name finding is closed in 1.1.0; the rest are rows above. Findings 4, 5, 6, 7, 12 and 13 are not closed by the literal-command fix; see "Correct fix".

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

Stop expanding. When a line could resolve to `gh api` (write), `gh alias set|import` or `gh repo edit`, require the program, the subcommand and every argument that could carry a method, path or flag to be literal, and refuse otherwise with a message that names the fix: write the literal command. A shell fed by a heredoc, a here-string or a pipe counts as non-literal, and an `xargs`-fed `gh repo edit` is refused. `curl` and `wget` are outside this rule: their rows above stay open, and today's refusals of them stay, for example `C='curl -X DELETE https://api.github.com/orgs/o'; bash -c "$C"`. Remove `readings`, `_assigned`, `_fill` or `shell_text` only once no `gh`, `curl` or `wget` refusal depends on it.

That rule is aimed only at commands built by expansion or fed indirectly. It does not fix finding 4: a line the lexer cannot parse, such as `D=${1:-$(pwd)}; gh api -X PATCH repos/o/r --input "$D/b.json"`, still passes unless unparseable lines get their own refusal. Nor does it fix literal commands: findings 5 (`gh repo --default-branch=main edit o/r`), 6, 12 and 13, the other organization and enterprise path roots, globbed hosts, a non-ASCII path, a GitHub URL after other text in a word, a destination the hook does not see (`Host:`, `--resolve`, `--connect-to`, URLs from a file, `curl -K`), other clients, or hook input of the wrong shape (finding 7). Each of those needs its own refusal rule or stays a documented limit.

## Design questions to settle first

1. What makes a line one that could resolve to gh: the word `gh` anywhere, a computed program name, or a shell reading stdin.
2. Which ordinary lines this would refuse (`"$PYTHON" script.py`, `bash <<E` setup scripts). Measure against recorded commands before choosing. The corpus measurement (2 h) is a script that runs once and then stays as a CI corpus check, like the 366-command differential against main, which today is run by hand and is not in CI.
3. Whether any computed value stays allowed, for example `--body "$x"` or a path segment in a GET.

## Affected surfaces

`gh-api-write-guard/scripts/gh-api-write-guard.py`, its tests, `SKILL.md`, the manifest. Installing the hook stays a separate approved step.
