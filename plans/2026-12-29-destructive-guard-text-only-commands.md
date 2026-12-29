# destructive-guard: text-only commands must pass, and installed hooks must match the shipped guard

Status: in progress. Priority P1. Owner: the claude-skills project manager thread. Context: agent friction reported on the ACK log and in a measured replay of the guard refusals (575 destructive-guard rows, 498 of them the rule "this command can run railway and is not plain").

## What happened

An agent ran a commit, an issue comment, a read-only `gh` loop or a heredoc. None of them ran the Railway CLI. The installed hook refused each with "this command can run railway and is not plain", because the word appeared as text (a commit message, a file name, an issue body) or because shell syntax made the command hard to parse. The agent then rewrote the command into a script file. That cost a step each time and trained agents to route around the hook.

## Root cause

The hook installed on the agent machines is the December 24 build (73 KB, plain-command rule). The guard shipped in this repo is a later rewrite (about 1,460 lines, parser based) that does not apply that rule. Running the same commands through both entry points: the installed hook refuses a commit message that names the CLI; the shipped guard allows it and still blocks every real `railway up`, redeploy and production variable change in the fixtures. So the fix is not a new rule; the installed copy is stale and nothing flags the drift.

## Correct fix

1. Pin the behaviour in this repo: `destructive-guard/tests/test_text_only_commands.py` (12 text-only commands that must pass, 6 real invocations that must stay blocked; names are placeholders, rows come from the private replay).
2. Replace the installed hook with the shipped guard on each machine, through the release installer, only after the nevar-eea#44 template is filled and logged (this loosens an enforcement hook, so it is a measured experiment with a baseline of the current refusal count, a rollback copy and a stop rule).
3. Add a drift check: the installer or doctor compares the installed hook with the release digest and says so when they differ (rung 3 of the process rules).

## Done when

- The test is on main and green in CI.
- The refusal count for the "not plain" class, measured weekly from the guard log, falls by at least 90 percent on the machines that took the update, with no new real production mutation allowed.
- The drift check exists and fails on the Dec 24 build.
