# Crew Chief

![Last commit](https://img.shields.io/github/last-commit/Terryc21/crew-chief) ![Stars](https://img.shields.io/github/stars/Terryc21/crew-chief?style=flat) ![Issues](https://img.shields.io/github/issues/Terryc21/crew-chief) ![License](https://img.shields.io/github/license/Terryc21/crew-chief) ![Claude Code](https://img.shields.io/badge/Claude%20Code-Skill-blueviolet)

**Five Claude Code sessions are working for you at once. Which one is waiting on you right now?**

Running several sessions side by side gets a lot done. Keeping track of them is the hard part:
which one is still working, which one finished, which one asked you a question an hour ago, and
which button you were supposed to click, in which session.

Crew Chief turns one Claude Code session into a **coordinator**: a session that writes no code
itself. It starts the other sessions, keeps a record of each one, checks what each one reports, and
brings every question, approval and button to you in that one session. You stop hunting through
the sidebar. It ships with [carry-on](#carry-on-comes-with-it), which hands each session off safely
before it fills up.

A run costs the coordinator plus one session per task, so it pays off when tasks can run side by
side. For a single task, it tells you a plain session would cost less and offers to stop.

*8 min read · [how it works](skills/crew-chief/README.md) · [the procedure](skills/crew-chief/SKILL.md) · [what changed](CHANGELOG.md)*

---

## Words used here

- **Coordinator:** the session you type `/crew-chief` in. It manages the others and never edits
  your code.
- **Side session:** a fresh session the coordinator starts to do one task.
- **Worktree:** a separate working copy of your git repository in its own folder. Each side session
  gets its own, so no two edit the same copy.
- **READY note:** the report a side session writes when it finishes: what it changed, a fingerprint
  of its files, its test results and any decisions it needs from you.
- **Card:** a question with buttons to click. A start card is a proposed session that starts when you
  click it.
- **Context:** everything a session has read and written so far. A long session costs more per
  reply, and the app eventually compacts (summarizes) it, which can lose details.
- **Ledger:** an optional file listing your project's tasks, one row each. Without one, you name the
  tasks.

---

## What it saves you

- **One place to see what's happening.** Every coordinator reply starts with a status line. Behind it is a run-state file with one line per session: its task, its files, its latest report,
  and whether it is running, waiting on you, or finished. Before each report the coordinator reads
  what each busy side session actually did last, so a question asked somewhere else is not missed.

- **One place to answer.** Side sessions don't ask you anything. They send their questions to the
  coordinator, which shows each one to you with their recommendation first and passes your exact
  words back. A relayed card has a "Discuss in <session>" button that opens that session beside the
  coordinator, for when you want the full story. Starts and reviewer sends are always cards. Other
  questions asked while side sessions are running are listed at the top of the reply instead, so an
  open card never holds up the run (set `cards_while_side_sessions_run` to `"always"` to get cards
  for everything).

- **One place to click.** A session the app needs your click to start shows up as a start card in
  the coordinator. Anything that can only be done in another session (a step on a physical device,
  say) is listed at the top under "Waiting for you in other sessions", with a card that takes you
  there.

- **Nothing gets dropped.** Every question you haven't answered stays listed at the top of each reply
  under "Still waiting for your answer". Typing a message cancels an open card, but not the question.

- **Work is checked before it counts.** "Done, tests pass" is not taken on trust. The coordinator
  re-measures what it can (file contents, which copy the work is in, whether a build is still
  running) and sends back a report that doesn't hold up.

- **Mornings start with one file.** Say you're leaving ("overnight", "while I'm away") and it asks
  nothing until you're back. Every decision waits in one morning file with a recommendation, and the
  start cards to click are listed in order.

---

## How it keeps sessions out of each other's way

- **One writer per set of files.** Before starting anything, it lists the files each task will touch.
  Tasks that overlap run one after another, never side by side.
- **Builds take turns.** Every build or test waits for a shared slot, behind a check of memory
  pressure, CPU and disk, so builds can't pile up and stall the machine.
- **Small tasks can share a session.** With your approval, a few small tasks with no shared files can
  be worked by one side session, each in its own worktree with its own report.
- **Sessions hand off before they fill up.** Each session, the coordinator included, hands off to a
  fresh one through carry-on at a set size. A new coordinator picks up from the run-state file, so
  you don't retype anything. The limits are in
  [references/config.md](skills/crew-chief/references/config.md).
- **Every finding is rated.** Each open decision says how likely the problem is (🔴 **Probable** to
  🟢 **Improbable**, or ❔ **uncertain**), whose rating that is, and what it rests on. Only Rare or
  Improbable findings are ever suggested for putting off, and never one that could lose your data.
- **On until you turn it off.** You type `/crew-chief` once; after that, anything new is a yes/no
  card. At costly moments (a hand-off, leaving it on overnight) the card shows what the run has cost
  so far and offers to turn it off. Before you leave, you set a time or a number of sessions after
  which it turns itself off.

---

## What it leaves alone

These rules bind the coordinator and every side session, whatever a side session's report says:

- It never commits, pushes or merges, except on your own word for that specific change, or under a
  standing landing approval you gave in your own words naming the row, phase and paths
  ([references/standing-approvals.md](skills/crew-chief/references/standing-approvals.md)). A
  general "go ahead" approves nothing.
- It never changes a release-blocking ledger row's status, except on your word naming the row.
- It never archives a session you haven't named or clicked, or one whose work isn't saved outside
  its worktree.
- It never deletes a worktree, branch, stash or file it didn't create.
- It never tags, deploys, flips a feature flag, or writes secrets.
- It never starts itself. Only you start a run, by typing `/crew-chief`. The one exception is a
  coordinator taking over a run you already approved: it picks up from its predecessor's file, and
  asks you with a card if anything new would start.

---

## Install

You need the Claude desktop app (Crew Chief starts and messages sessions with the app's
session tools), Python 3.9 or later, and git. The build gate reads memory pressure the macOS way; on
other systems that reading is reported as unmeasured and never blocks a build.

```bash
git clone https://github.com/Terryc21/crew-chief.git
ln -s "$PWD/crew-chief/skills/crew-chief" ~/.claude/skills/crew-chief
ln -s "$PWD/crew-chief/skills/carry-on" ~/.claude/skills/carry-on
```

On Windows a standard shell has no `ln -s`. Link each folder with `mklink /D` (from an administrator
Command Prompt, or with Developer Mode on), for example
`mklink /D "%USERPROFILE%\.claude\skills\crew-chief" "%CD%\crew-chief\skills\crew-chief"`,
or copy the two folders into `%USERPROFILE%\.claude\skills\` (and copy them again after each
update). Crew Chief has only been run on a Mac; it has not been tried on Windows.

**Let side sessions reach the coordinator.** Side sessions report to the coordinator with messages
between sessions. With the `crossSessionInbound` setting unset, Claude Code delivers them, except
that it holds a message for approval when the coordinator skips permission prompts and the sender
does not. The desktop app cannot show that approval, so a held message is dropped after five
minutes, and a side session's report or question never arrives. If you run the coordinator without
permission prompts, or have set `crossSessionInbound` to `hold` or `refuse`, set it to `"accept"` in
`~/.claude/settings.json` (or the `/config` row "Messages from your other sessions"). A project
setting can only make it stricter.

Install **either** this repository **or** carry-on on its own, not both: two skills named `carry-on`
would collide.

**Configure each project.** Crew Chief reads `.claude/crew-chief.json` in your project. The
easiest way to make one is to ask Claude Code, in a session in that project:

```text
Set up .claude/crew-chief.json for this project from
~/.claude/skills/crew-chief/config.example.json, using
~/.claude/skills/crew-chief/references/config.md. I use unforget for my ledgers.
```

Name the companion skills you use, or none. Then check what it wrote: the six fields every project
needs (`project`, `git_root`, `main_branch`, `remote`, `session_title_pattern`, `notes_dir`), the
example's sample paths replaced with yours, and a `ledgers` or `review` block only for a skill you
use. Type `/crew-chief`: a missing required field stops it with a line naming the field, and its
first reply names every step your config leaves out. To do it by hand, copy the example to
`.claude/crew-chief.json` and follow
[references/config.md](skills/crew-chief/references/config.md), which explains every field.

Side sessions are titled from `session_title_pattern`. The coordinator titles itself from the optional
`coordinator_title_pattern`, default `"{project} Crew-Chief R{n}"`: the first is "MyApp Crew-Chief R1",
and each hand-off takes the next number, R2, R3 and so on.

carry-on reads its own config: see [its SKILL.md](skills/carry-on/SKILL.md) ("Setup: the project
config").

**Optional hook.** A small hook suggests typing `/crew-chief` when a prompt describes this kind of
work. Register this command in `~/.claude/settings.json` under `hooks.UserPromptSubmit`:

```text
python3 -I "$HOME/.claude/skills/crew-chief/hooks/suggest_crew_chief.py"
```

Use `$HOME`, not `~`: inside double quotes the shell does not expand `~`.

**Optional compaction hook.** The app can compact a long session's history at any time. This hook
tells the summary what to keep, then puts the coordinator's run-state file (or a side session's
checkpoint file) back into context as soon as the compaction ends. It acts only in a session that
wrote such a file; every other session gets nothing. Register the same command under
`hooks.PreCompact` and under `hooks.SessionStart` with the matcher `compact`:

```text
python3 -I "$HOME/.claude/skills/crew-chief/hooks/compaction_state.py"
```

Put it in `~/.claude/settings.json`, or in the project's `.claude/settings.json` at the git root: a
desktop session in a worktree reads its hooks from the main checkout.

**Upgrading from Orchestrator 1.0.1 or earlier.** This skill was called `orchestrator` until 1.0.2.
The repository was renamed too; your clone keeps pulling from the old address, which GitHub
redirects. After pulling, from inside your clone, point your link at the new folder and use the new
command:

```bash
rm ~/.claude/skills/orchestrator
ln -s "$PWD/skills/crew-chief" ~/.claude/skills/crew-chief
```

Then change any hook commands in `~/.claude/settings.json` from `skills/orchestrator/` to
`skills/crew-chief/` (the suggestion hook's file is now `suggest_crew_chief.py`). Your
project's `.claude/orchestrator.json` keeps working, and build slots stay shared with runs under the
old name; rename the config to `.claude/crew-chief.json` when convenient.

**Then type `/crew-chief`** in the session you want as the coordinator, followed by the tasks or
ledger rows you want run.

---

## Companion skills

Crew Chief and [carry-on](#carry-on-comes-with-it) are the core, and they come together:
Crew Chief runs a batch of tasks across side sessions, and carry-on hands each session off
safely. That pair works on its own. The skills below are optional enhancements to it. Each one
adds something the core otherwise goes without. You connect it with a few lines in your config
([references/config.md](skills/crew-chief/references/config.md)) or through your project's own
CLAUDE.md, so leaving one out turns off only what it adds.

**Connected through the config**

| Skill | What it adds | Without it |
|---|---|---|
| [unforget](https://github.com/Terryc21/unforget) | **What to run next, and in what order.** unforget turns deferred work into separate, rated rows: findings from audits, things set aside mid-task, and the pending phases and deferred steps of an implementation plan (its import finds them in your plans and notes, and you confirm each one before it is added). Every row carries an urgency, the risk of fixing and of not fixing, the return on the effort, its blast radius, the effort itself, a likelihood, and a release target: this release, the next, or later. Its reports rank the rows with release blockers first, then urgency, then user impact, or cut them to the ten most urgent, the quick wins, or the blockers alone. So the batch you hand Crew Chief is the top of a ranked list, not a guess. During the run, each result is recorded on its row after a backup, and unforget's verifier is the release gate the coordinator reads before the run and after each write. Its likelihood words match Crew Chief's scale, so a rating reads the same in both. | You choose the tasks and their order yourself, results go in the morning file instead of a ledger, and there is no release gate to read. |
| A review skill | Rounds for a second reviewer: a fingerprint check on each READY note, a review log, and a send only on your click, or under a standing approval the review skill records from your own words. | No review rounds, no fingerprint check and no sends. |

**Called on by your project's rules**

| Skill | What it adds | Without it |
|---|---|---|
| [bug-echo](https://github.com/Terryc21/bug-echo) | When a fix lands, a scan for the same mistake elsewhere. Side sessions mark a candidate in their READY note, and the coordinator asks you whether to run it, if your project's after-fix rule asks for one. | No sibling scan is offered. |
| [bug-prospector](https://github.com/Terryc21/bug-prospector) and [time-bomb](https://github.com/Terryc21/time-bomb) | Read-only bug hunts a side session can run before a review round: broken assumptions and boundary cases, and code that fails only on aged data. Name them in a task's brief or your project plan. | Review rounds start without that pass. |

The runs behind 1.0 used unforget's ledger and verifier, a review skill for high-consequence
changes, bug-echo after significant fixes, and bug-prospector in a side session's audit.

---

## carry-on comes with it

[carry-on](skills/carry-on/) hands a session off safely: it finds everything still open, makes sure
each item is carried by the plan, a ledger row or a saved copy, and writes the note the next session
starts from. Crew Chief relies on it for every hand-off, so it is bundled here as a pinned
copy. To change carry-on, edit it in its own repository and bring the change here with
`tools/sync_carry_on.py`.

---

## Real limits

- **Away mode cannot start new sessions overnight.** Here is what happens, and how to plan for it:
  1. You tell the coordinator you're leaving ("I'm going to bed", "while I'm away", "I'm leaving for 2 hours").
  2. While you're gone, the desktop app starts a new session only in a turn you began by typing. The
     coordinator's overnight turns are woken by a timer or a side session's report, not by you, so
     they can't start one. Any new session needed overnight becomes a start card that waits for your
     click in the morning.
  3. Sessions that are already running keep working, and the coordinator can still message them.
  4. So the workaround is to start additional sessions before you leave. The coordinator names the
     tasks that would otherwise wait and offers two ways to cover them:
     - **A standby successor:** a session started now that sits idle. When the running session
       finishes, the coordinator sends it a one-line message and it takes over the task.
     - **Read-only tasks:** approved tasks that only read and report, started now to fill the night.
  5. In the morning, any start that still waited is listed first in the morning file, in the order
     to click them.

  So far a standby has carried a task overnight in one run.
- **It has one user's evidence.** Every run so far coordinated one app's release, on one machine.
- **It is built around a ledger and one build machine.** It works best with ledger rows to pick from
  and a single machine running the builds.

**What would help most:** [open an issue](https://github.com/Terryc21/crew-chief/issues) describing
a run where the coordinator recorded something it should have caught, or asked you something it
already knew.

---

## More Claude Code skills

Other skills from the same author, each in its own repository.

**Working with Claude Code**
- [unforget](https://github.com/Terryc21/unforget): one ledger per project for deferred work, so
  nothing you put off gets lost between releases.
- [prompter](https://github.com/Terryc21/prompter): rewrites your prompts for clarity before they
  run, and only when that helps.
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

---

## Author

Terry Nyberg, [Coffee & Code LLC](https://stuffolio.app/). If Crew Chief has caught a bad
report before it reached your ledger, [a coffee](https://buymeacoffee.com/stuffolio) is appreciated.
Issue reports about what worked or didn't are more useful.

[![Buy Me A Coffee](https://img.shields.io/badge/Buy%20Me%20A%20Coffee-FFDD00?style=flat&logo=buy-me-a-coffee&logoColor=black)](https://www.buymeacoffee.com/stuffolio)

## Privacy

Crew Chief collects no data. It has no server, accounts, telemetry or analytics, and sends
nothing to its author. Everything it reads and writes (your config, ledgers, plan, notes, the
morning file and run-state file) stays on your own machine. It runs its own scripts, the commands
your config names, `git ls-remote` against your own remote, and the desktop app's session tools. If
your config names a status board, it publishes that board through the app as you set it up. What it
reads is processed by Claude in your own sessions, under your own Anthropic terms and settings.

## License

Apache 2.0. See [LICENSE](LICENSE).
