# destructive-guard: a written threat model, and the shell parser as its own unit

Status: planned, priority P2. Origin: PR https://github.com/bernierllc/claude-skills/pull/188, six Codex-high review rounds, 2026-12-03. This is the design reset (option b) that #188 committed to in its body before round 6 ran.

## What happened

#188 adds `destructive-guard`, a PreToolUse hook that blocks destructive shell commands (`rm -rf` outside scratch, `git reset --hard`, force pushes, prod database and deploy commands). Every review round found more shell spellings that reach a blocked command without matching a rule:

| Round | Example findings |
|---|---|
| 1 to 4 | wrappers (`command`, `env`, `nice`), `eval`, `bash -c`, git aliases, brace and glob expansion, variables built from pieces |
| 5 | brace expansion after `--`, a quoted builtin name `r'ead'`, `npx supabase@latest`, `git -c include.path=...`, `bash -c -- '<cmd>'`, `builtin eval` |
| 6 | backslash-newline inside a word (`git reset \<newline>--hard`), option clusters around `-c` (`bash -Eec`, `bash -cO extglob`) |

Each was fixed where every rule reads it (one tool-name helper, one `shell_script()` helper, continuation joining through the vendored `join_continuations`), so the fixes are not per-spelling patches. But the class does not end: the guard reads Bash text with a Python model of Bash, and each round finds a place where the model and Bash disagree.

## The threat model (what the guard is for)

The guard stops an agent's **accidental** destructive command: the agent meant to clean a build directory and typed a path that resolves to a project, or ran `git reset --hard` on a branch with unpushed work, or deployed to production from a staging session. Those commands are written plainly, because the agent is not hiding them.

It is **not** a sandbox against a deliberately obfuscated command. An agent that wants to delete a directory can write a Python script, call a binary the guard does not know, or build the command at run time. No text-level guard stops that; the controls for it are filesystem permissions, backups, branch protection and the server-side rulesets.

Consequences, written into the skill's `SKILL.md` under "What it does not do":

1. A finding that needs a spelling an agent would only write to evade the guard (quote-split command names, backslash-newline inside a flag, option clusters nobody types) is out of scope unless it is also something an agent writes by accident. Review findings of that kind are answered `not-a-finding: obfuscation, out of the threat model (plans/2026-12-03-destructive-guard-parser-split-threat-model.md)`.
2. The guard still fails closed where it cannot parse: unbalanced quotes, unknown wrappers with operands, dynamic command names. Failing closed is cheap and stays.
3. Every plain spelling of a guarded command (the forms in the tests today) stays blocked, pinned by the existing suite and `mutation_check.py`.

## The parser split

The guard's shell reading (`segments`, `strip_comments_and_heredocs`, `join_continuations`, `UNHIDE`) is vendored from `pr-merge-flow/scripts/pr-guard.py`, and the guard adds its own layer on top (`shell_script`, `tool_name`, wrapper unwrapping, variable tracking). Two guards with two Bash models drift.

Steps:

1. **Threat model in `SKILL.md`** (above), and the not-a-finding rule in the review brief the guard's author uses. Small; lands first.
2. **One shell reader for both guards.** The tokenizer-first plan (`plans/2026-11-21-tokenizer-first-merge-guard.md`, amended by `plans/2026-11-22-pr-guard-fail-closed-tokenizer.md`) already owns a shared tokenizer for pr-guard and merge-guard. destructive-guard joins it as a third consumer instead of carrying its own layer: the shared reader returns command words after continuation joining, quote removal and wrapper unwrapping, and each guard decides on those words only. This step is done when `destructive-guard.py` no longer imports `vendored_pr_guard.py` and has no regex over raw command text.
3. **Parity table.** Every case in today's destructive-guard tests runs against the shared reader; no case that blocks today may pass. Same shape as the parity table in `plans/2026-11-28-merge-guard-allow-one-merge-shape.md`.

## What already exists

- `plans/pr-guard-shell-parsing-design.md` (issue #124): the root-cause write-up for pr-guard's parsing regressions.
- `plans/2026-11-21-tokenizer-first-merge-guard.md`: the shared tokenizer this plan joins.
- `plans/2026-11-28-merge-guard-allow-one-merge-shape.md`: the same reset for merge-guard (allowlist instead of enumerating writes).

## Not in scope

- Re-reviewing #188 for more spellings. #188 ships with round 6's fixes; findings after it are judged against the threat model above.
- An allowlist for destructive-guard. Unlike merge-guard, the set of allowed commands is everything an agent runs, so a deny list with fail-closed parsing is the right shape here.
