# carry-on

![Version](https://img.shields.io/github/v/tag/Terryc21/carry-on?label=version&cacheSeconds=3600) ![Last commit](https://img.shields.io/github/last-commit/Terryc21/carry-on?cacheSeconds=3600) ![Stars](https://img.shields.io/github/stars/Terryc21/carry-on?style=flat&cacheSeconds=3600) ![Issues](https://img.shields.io/github/issues/Terryc21/carry-on?cacheSeconds=3600) ![License](https://img.shields.io/github/license/Terryc21/carry-on?cacheSeconds=3600) ![Claude Code Skill](https://img.shields.io/badge/Claude%20Code-Skill-blueviolet)

A Claude Code skill for handing a coding session off without leaving work behind.

When a session closes with work still open, that work ends up where nobody looks: uncommitted files
in a git worktree, commits on a branch the server never received, a question still waiting for an
answer. It goes stale against a moving main branch, or a later session redoes it and the two collide.
Each of those items is usually one command away from being seen. carry-on runs the commands, checks
that every open item is recorded somewhere durable, and only then writes the handoff note.

It never commits, pushes, archives, deletes or discards anything. Those stay questions for you.

## What it does

1. **Refuses to hand off mid-motion:** while a background run the session started is still going,
   or a file is half-written. For a long run whose result lands in a file, you can choose to hand
   off anyway; the run is recorded as in flight and the next session owns it.
2. **Measures what is open** with `session_inventory.py` (read-only):
   - uncommitted files in the main checkout and in every `git worktree`, with build output counted
     separately;
   - stashes;
   - branches with commits not on main, and whether the **server** has them (`git ls-remote`, not
     cached remote refs);
   - build and test processes running on the machine;
   - optional: a review-status command and a status file of review items, listing the items whose
     next owner is the agent or the human;
   - optional: a release gate (ledgers checked by a verifier that prints JSON, plus any command that
     prints a value to compare);
   - optional: ledger table rows added, removed or changed since today's first backup;
   - coverage hints: whether each worktree or branch with open work is named in the plan, the
     continuation file or other files you list.
3. **Attributes each item** to this session, another live session, or nobody.
4. **Checks each item is carried:** by a line in the plan, a ledger row whose status was read just
   now, or a copy saved outside its worktree (a patch or bundle with a SHA-256, checked against the
   worktree's file list). New files are listed by the script, which names every folder it leaves out
   as build or tool output, so real work in a skipped folder is seen and kept with `--keep`.
5. **Prepends a short dated block** to your continuation file that points to the plan instead of
   restating it, then runs the file's lint if you have one.
6. **Names the next session** from a pattern such as `MyApp {number}{letter}` (3a, 3b ... 3z, 4a),
   and offers to start it with a brief written from the continuation block; you start it with one click.
   It starts fresh, and in a place where it can see any work you chose not to commit. Once it has
   started, it is detached from the old session, and the old session's title is marked
   "handed off → <next>".
7. **Asks you** about committing the session's own work first, then about anything that would close
   or remove something.
8. **Stands down.** The old session stops writing once the handoff is done, even when the new
   session's progress wakes it. If you take the work back, it adds a line to the continuation file
   saying so before its next edit.
9. **Keeps old sessions within reach.** A handed-off session is not archived at its handoff. It stays
   open through the next two handoffs and is offered for archiving at the third, by name, and only
   your approval archives it. Each offer carries a measured verdict: **Safe** (nothing uncommitted
   left uncarried, not used since its handoff, no open questions, nothing still attached to it) or
   **Hold**, with each reason and what would clear it. Only Safe sessions get an archive button.
10. **Gets things back.** Each handoff block lists the files the session made or found, any passages
    worth keeping (saved to a file), and the session's transcript file. Ask any later session for a
    path or passage from an earlier one; it looks in the blocks, then the transcript, then a search
    across sessions, archived ones included, without restoring anything.

## When to hand off

Every reply re-reads the whole conversation, so a session costs more per reply the longer it runs.
Whenever you run carry-on or ask it whether to hand off, it measures the session and recommends a
handoff past a set size, counted so that taking over does not use up the budget. It does not watch
the session between runs: a long session that never runs it can grow past both limits below. If you
coordinate many sessions, re-measure the coordinator itself at each item boundary.

**The baseline.** A new session first reads what it was handed: the brief, the newest continuation
block, the files they name. Its baseline is its first context reading (`get_usage`, in Claude Code's
desktop app) after those reads and before its first change, such as an edit, a build or a message.
The reading is recorded where the next session will find it, and every handoff block's measured line
carries it: baseline, work since baseline, and total. A session that never took one counts from 0 and
says so. It never estimates one.

**Two limits, whichever comes first.**

| Session | Hand off at the next item boundary past | Hand off mid-item past (absolute) |
|---|---|---|
| A plain session or a side session | baseline + 250,000 tokens (`successor_after_takeover_tokens`) | 650,000 tokens (`successor_hard_ceiling_tokens`) |
| A coordinator session that runs other sessions | baseline + 500,000 tokens (`coordinator_successor_after_takeover_tokens`) | 850,000 tokens (`coordinator_successor_hard_ceiling_tokens`) |

The first limit is measured from the baseline, so the work a session does is what counts. The second
is a fixed total, so a session that took a lot to take over still stops at the same size. Past the
first, the session finishes the item it is on and then hands off. Past the second, it finishes the
current step and hands off mid-item: the block says "handoff: context" and records where it stopped
and what it ruled out. The coordinator's ceiling of 850,000 leaves room to write the handoff before
the app compacts the conversation at 97% of a 1,000,000-token window.

For example, a session that takes over at 185,000 tokens hands off at an item boundary past 435,000.
One that takes over at 450,000 hands off at 650,000, because the ceiling comes first.

Pass the readings to the script and its report works out the point:

```bash
python3 ~/.claude/skills/carry-on/scripts/session_inventory.py --takeover-baseline 185000 --context 300000
python3 ~/.claude/skills/carry-on/scripts/session_inventory.py --coordinator --takeover-baseline 200000 --context 650000
```

**Older configs keep working.** Before 11/25/2026 there was one limit, `successor_at_context_tokens`,
counted from zero. A config that still has it has its value read as `successor_after_takeover_tokens`
(now counted from the baseline), and the report prints a "!" note asking you to rename the key. If
both keys are set, the new one wins. The coordinator keys never borrow the plain-session values.

## Install

```bash
git clone https://github.com/Terryc21/carry-on.git
ln -s "$PWD/carry-on/skills/carry-on" ~/.claude/skills/carry-on
```

Then add a config to each project (next section). It needs macOS or Linux, Python 3.9 or later, and
git. The script reads running processes with `ps`, and the skill's save-a-copy steps use `tar`,
`shasum` and `lsof` (or `/proc` on Linux). Windows has not been tested.

It runs in any Claude Code session: the terminal, an IDE extension, or the desktop app. A few steps
use the desktop app's session tools (starting the next session from a card, detaching it, marking the
old session, archiving); elsewhere those steps are skipped and the rest of the handoff runs as usual.
SKILL.md's "Where it runs" section lists them.

## Configure a project

Copy `skills/carry-on/config.example.json` to `.carry-on.json` (or `.claude/carry-on.json`) at the
project root and edit it. The script looks for `--config`, then `$CARRY_ON_CONFIG`, then those two
names walking up from the current directory. Relative paths resolve against the config file's folder;
`~` is expanded.

| Key | Required | What it is |
|---|---|---|
| `git_root` | yes | The repository root. |
| `subdir` | no | The project's folder inside the repo, when the repo holds more than the project. Used only for grouping file paths. |
| `main_branch`, `remote` | no | Default `main`, `origin`. |
| `agent_name`, `human_name`, `reviewer_names` | no | Names as they appear in your review status file's "Next owner" lines. |
| `session_title_pattern` | no | For example `"MyApp {number}{letter}"`. |
| `successor_after_takeover_tokens` | no | Work, in tokens, a session may do after its takeover baseline before the skill recommends handing off at the next item boundary. The baseline is the session's first context reading after it has read what its brief or handoff note said to read first. Default 250,000. |
| `successor_hard_ceiling_tokens` | no | Total context size past which the skill recommends handing off mid-item, at the next still point, without waiting for the item to finish. Absolute, not counted from the baseline; the session hands off at whichever point comes first. Default 650,000; it must be above `successor_after_takeover_tokens`. |
| `coordinator_successor_after_takeover_tokens`, `coordinator_successor_hard_ceiling_tokens` | no | The same two limits for a coordinator session, one that runs other sessions (the script's `--coordinator`). Defaults 500,000 and 850,000. They never fall back to the keys above. |
| `successor_at_context_tokens` | no | Deprecated (11/25/2026). Still read, as `successor_after_takeover_tokens`, when that key is absent; the report says so. Rename it. |
| `plan_glob` | no | The newest matching file is "the plan". |
| `continuation_file`, `continuation_lint` | no | The handoff note file, and a command (list of strings) that lints it. |
| `safe_copy_dir` | no | Where patches and bundles of uncarried work are saved. |
| `ledgers` | no | `dir`, `gate` (ledgers run through `verifier`), `diff` (ledgers diffed against `<name>.bak*` backups), `verifier`, `verifier_version_file`. The verifier is called as `verifier --file <ledger> --dir <dir>` and must print JSON with `ship_ready` and `this_open`, as [unforget](https://github.com/Terryc21/unforget)'s `verify_ledger.py` does. |
| `extra_gate_checks` | no | Each: `name`, `command`, `cwd`, `value_regex` (one capture group), `pass_value`, `show_lines_regex`. |
| `reviews` | no | `status_command` (run and its output shown as is; `status_format: "collabo"` parses the output of one private review tool, not yet published, so leave `status_format` unset), `status_file` (a markdown file with a `live_section` of `### item` entries carrying `- **Next owner:** …` lines). |
| `coverage_sources` | no | `{label: path}` files searched for worktree and branch names. |
| `processes` | no | `execs` (program names that count as a run; also found when started through a launcher, as in `python3 -m pytest`, `npx jest` or `uv run pytest`), `scripts` (substrings of a command line), `ignore`. |
| `area_depth2`, `untracked_noise_regex` | no | Grouping, and the pattern for untracked build or tool output. The report and the saved-copy list (`--untracked-list`) both use it. |
| `project_rules` | no | Short project-specific rules, printed at the top of every report. The skill follows them over its own defaults. |

## Use

In Claude Code: "hand off", "carry on in a new session", or `/carry-on`.

The script runs on its own too:

```bash
python3 ~/.claude/skills/carry-on/scripts/session_inventory.py          # summary
python3 ~/.claude/skills/carry-on/scripts/session_inventory.py --json   # for tools
python3 ~/.claude/skills/carry-on/scripts/session_inventory.py --no-gate
python3 ~/.claude/skills/carry-on/scripts/session_inventory.py --takeover-baseline <tokens> --context <tokens> [--coordinator]
python3 ~/.claude/skills/carry-on/scripts/session_inventory.py --untracked-list <worktree> --out <list> [--keep <folder>]
```

`--takeover-baseline` and `--context` take this session's context readings (the first after its
opening reads, and now); the report then prints the point it hands off at and which side of it the
session is on.

It always exits 0 once it has a valid config. Exit 2 means no config or a bad one, including a
mistake in an optional section, which the message names. It is a report, not a gate.
`--untracked-list` writes the new files to save and names what it left out; it exits 1 if git
cannot list the worktree.

## Tests

```bash
python3 -m unittest discover -s tests -v
```

Each test builds a throwaway git repository in a temporary folder. They cover the untracked-file
list a saved copy is built from, config validation, process matching, the leftover-branch split (only
a measured 0 is a leftover), the ledger backup baseline, and review-status parsing.

## What it cannot measure

- Which session a running process belongs to. The skill tells them apart by working directory.
- Half-written files. Only the session that was writing them knows.
- Gitignored files.
- Whether a detached worktree's HEAD is on the server (branches are checked; detached HEADs are
  checked against local main and cached remote refs only).
- Coverage hints are name mentions, not proof that the work is described.
- How long transcripts stay on disk. They outlive archiving but not deletion, and old ones are
  removed eventually, so anything needed for long belongs in a file the handoff block lists.

## More Claude Code skills

Other skills from the same author, each in its own repository.

**Working with Claude Code**
- [prompter](https://github.com/Terryc21/prompter): rewrites a prompt for clarity before it runs, and
  only when a rewrite would help.
- [unforget](https://github.com/Terryc21/unforget): one ledger per project for deferred work, so
  nothing you put off gets lost between releases.
- [inspect-before-install](https://github.com/Terryc21/inspect-before-install): audits a third-party
  repository before you run its install command.
- [skill-reviewer](https://github.com/Terryc21/skill-reviewer): candid reviews of Claude Code skills,
  with file and line citations and ranked actions.

**Finding bugs in Swift and SwiftUI apps**
- [time-bomb](https://github.com/Terryc21/time-bomb): finds code that breaks only on aged data.
- [ui-enhancer](https://github.com/Terryc21/ui-enhancer): a screen-by-screen SwiftUI review.
- [workflow-audit](https://github.com/Terryc21/workflow-audit): traces SwiftUI user flows for dead
  ends, broken promises and miswired data.
- [bug-prospector](https://github.com/Terryc21/bug-prospector): looks for the bugs that
  pattern-based auditors miss, such as broken assumptions, state-machine gaps and boundary conditions.
- [bug-echo](https://github.com/Terryc21/bug-echo): after you fix a bug, finds and rates other
  instances of the same defect, and fixes them only with your approval.
- [one-star-risk](https://github.com/Terryc21/one-star-risk): re-scores audit findings by how likely
  each one is to earn a one-star App Store review.
- [sitrep](https://github.com/Terryc21/sitrep): A to F grades for an iOS or Swift codebase across
  nine categories, reported once for engineers and once for the people who fund them.

**Learning**
- [tutorial-creator](https://github.com/Terryc21/tutorial-creator): annotated code-reading lessons
  built from your own codebase, with a quiz and a vocabulary you keep.
- [lexicon](https://github.com/Terryc21/lexicon): collects unfamiliar terms from what you read and
  work on into subject glossaries.

## Licence

Apache 2.0. See [LICENSE](LICENSE).

Terry Nyberg, [Coffee & Code LLC](https://stuffolio.app/). If carry-on has kept a session's work from
slipping through a handoff, [a coffee](https://buymeacoffee.com/stuffolio) is appreciated. Issue
reports about what worked or didn't are more useful.

[![Buy Me A Coffee](https://img.shields.io/badge/Buy%20Me%20A%20Coffee-FFDD00?style=flat&logo=buy-me-a-coffee&logoColor=black)](https://www.buymeacoffee.com/stuffolio)
