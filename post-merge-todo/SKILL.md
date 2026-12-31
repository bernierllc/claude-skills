---
name: post-merge-todo
description: Use to install or understand the PostToolUse hook that, after `gh pr merge` really merges a pull request in the agent's own session, hands the agent a short post-merge todo list (services page, tracker and activity log, post-deploy tester, cleanup) and logs one line per merge. Never blocks or fails a merge. The list is specific to the Nevar process.
version: 1.0.0
author: Bernier LLC
---

# Post-merge todo

An experiment: does a todo list at the moment of the merge get the follow-up work done? The list is
hard-coded in `TODOS` in `scripts/post-merge-todo.py` and is specific to the Nevar process.

## What it installs

One Claude Code entry in `.claude/settings.json`: `PostToolUse`, matcher `Bash`, `if`
`Bash(gh pr merge *)`. The script:

1. asks GitHub (`gh pr view`) whether the PR named by the command merged in the last 10 minutes;
2. if so, returns the todo list as `hookSpecificOutput.additionalContext` (plain exit-0 stdout never
   reaches the model);
3. appends one line to `.otto/post-merge-todo.jsonl` in the primary checkout of the session's project:
   `{"ts", "repo", "pr", "todos": [ids]}`. Nothing from the command is logged. A `.otto/` it creates
   ignores itself; if `.otto/` already exists, make sure the repo ignores it.

It always exits 0 and only reads from GitHub. The `grep '^{'` in the command drops the update notice
`aec` can print to stdout, which would otherwise break the JSON.

## Install and remove

Needs `aec` on `PATH` and an authenticated `gh`.

```
aec install skill post-merge-todo
```

To remove it, delete the `pmt-post-merge-todo` entry from `.claude/settings.json`.

## What it does not see

- Merges not made by `gh pr merge` in this session: the web UI, `gh api`, another tool, another session.
- `--auto` or merge-queue merges that land after the command returns, and background Bash commands.
- A PR number held in a shell variable (`gh pr merge "$PR"`).
- `gh pr merge` with no PR argument when the command also leaves the branch (`--delete-branch`).
- A command that exits non-zero after merging (Claude Code then fires `PostToolUseFailure`, not `PostToolUse`).

If no list appears after a merge, `claude --debug` shows the hook's stderr.

Count merges from GitHub, not from this log, when measuring how many it missed.

## Test

`python3 -B -m unittest discover -s tests` from this directory. CI runs it through
`scripts/test_skill_selftests.py`.

<!-- feedback-loop:begin -->
## Feedback

If the `feedback-loop` skill is installed, use it to improve this skill over time:

- When this skill's own instructions cause rework, a wrong default, a missed case or a needless
  pause, log it as it happens: subject `skill:post-merge-todo`, with the phase or section at fault and the
  concrete fix to these instructions.
- At the end of a run, check `skill:post-merge-todo`; if a review is due, make the feedback-loop offer.

If `feedback-loop` is not installed, ignore this section.
<!-- feedback-loop:end -->
