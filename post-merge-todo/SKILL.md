---
name: post-merge-todo
description: Use to install or understand the PostToolUse hook that, after `gh pr merge` really merges a pull request from a Bash command in the agent's session, hands the agent a short post-merge todo list (verify deployment, update the tracker, cleanup) and logs one line per merge. Never blocks or fails a merge. The list is configurable.
version: 1.1.0
author: Bernier LLC
---

# Post-merge todo

An experiment: does a todo list at the moment of the merge get the follow-up work done? The default
list is neutral (verify deployment, update the linked issue or tracker, clean up the branch/worktree).
Set `POST_MERGE_TODOS` to a JSON array of strings or `{"id", "text"}` objects to use your own list.

## What it installs

One Claude Code entry in `.claude/settings.json`: `PostToolUse`, matcher `Bash`, `if`
`Bash(gh pr merge *)`. The script:

1. asks GitHub (`gh pr view`) whether a PR named by a `gh pr merge` in the command text merged in the last 10 minutes;
2. if so, returns the todo list as `hookSpecificOutput.additionalContext` (plain exit-0 stdout never
   reaches the model);
3. appends one line to `.otto/post-merge-todo.jsonl` in the primary checkout of the session's project:
   `{"ts", "repo", "pr", "todos": [ids]}`. Nothing from the command is logged. A `.otto/` it creates
   ignores itself; if `.otto/` already exists, make sure the repo ignores it.

The script always exits 0 and only reads from GitHub. The installed command passes only JSON lines to
stdout, because anything else `aec` prints there would break the hook JSON; the rest goes to stderr. If
`aec` itself fails (not on `PATH`, skill not installed) the command exits 1: Claude Code shows a
non-blocking hook error. It never exits 2.

The text of a command is not proof that it ran: `echo gh pr merge 7` is read as a merge, and produces a
list only if PR 7 really merged in the last 10 minutes.

## Install and remove

Needs `aec` on `PATH` and an authenticated `gh`.

Optionally set `POST_MERGE_TODO_SERVICES_URL` to your services page (for example in the `env` block of
`~/.claude/settings.json`) to prepend a services-page todo to the default list, or set
`POST_MERGE_TODOS='["Check the dashboard", "Tell the team"]'` for a fully custom list.

```
aec install skill post-merge-todo
```

To remove it, delete the `pmt-post-merge-todo` entry from `.claude/settings.json`.

## What it does not see

- Merges not made by `gh pr merge` in this session: the web UI, `gh api`, another tool, another session.
- `--auto` or merge-queue merges that land after the command returns, and background Bash commands.
- `gh -R owner/name pr merge` (the `if` filter does not match it) and merges inside a heredoc fed to a shell.
- A `<<WORD` inside a quoted string, with a later line that is just `WORD`: the lines between are skipped.
- A quoted argument made only of `;`, `&`, `|` or parentheses (`--body ";"`) is read as a separator.
- A PR number held in a shell variable (`gh pr merge "$PR"`).
- `gh pr merge` with no PR argument when the command also leaves the branch (`--delete-branch`).
- A command that exits non-zero after merging (Claude Code then fires `PostToolUseFailure`, not `PostToolUse`).

If no list appears after a merge, run with `claude --debug`: the debug log holds the hook's stderr.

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
