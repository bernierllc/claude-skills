# crew-chief

A Claude Code skill for coordinating a batch of tasks (rows from your ledger, or ones you name) across
fresh side sessions. The session you run it in becomes the coordinator: it picks or takes the tasks,
starts one side session per task, waits, checks what each one reports, records the result, and brings
you every decision that is yours. It does no product work itself.

> **1.0.1, provisional.** Built from the runs that coordinated one app's 1.0 release blockers (11/19 to
> 12/04/2026); see the repository README's "Real limits". [references/revisit.md](references/revisit.md) lists what to check after the next few runs before it
> is promoted, changed or retired.

## Why it exists

Several side sessions working at once are fast, and they fail in ways no single session sees. Two
of them edit the same file. Builds pile up and starve the machine. A session reports a result its
worktree does not hold. A question waits unseen in a session you are not looking at. The coordinator
exists to catch those: it re-measures every result before recording it, runs builds one at a time
through a shared slot, and keeps every decision in one place.

## Start it

Type `/crew-chief`. The skill sets `disable-model-invocation`, so Claude never starts it on its
own; `hooks/suggest_crew_chief.py` only suggests typing the command when your prompt describes this
pattern.

It needs the Claude desktop app's session tools (starting, listing and messaging sessions) and a
shell. The skill's "Where it runs" table lists each tool, what it is used for, and whether a missing
one stops the run or only turns a step off.

## Configure a project

Each project has a config at `.claude/crew-chief.json`. `config.example.json` is a filled-in
example, and `references/config.md` describes every field: which step uses it, whether it is
required, and what happens when it is missing. The config names the ledgers, the build gate, the
build-slot limits, the notes folder, the review skill (if any) and the rules every side session must
follow.

## When sessions hand off

Each session takes a **baseline**: its first context reading after it has read what it was handed
(a brief, or a run-state file) and before its first change. It hands off past the first of two
limits:

| Session | At a round or item boundary past | Mid-row past (absolute) |
|---|---|---|
| Side session | baseline + `successor_after_takeover_tokens` | `successor_hard_ceiling_tokens` |
| Coordinator | baseline + `coordinator_successor_after_takeover_tokens` | `coordinator_successor_hard_ceiling_tokens` |

The defaults for all four are in [references/config.md](references/config.md), the one place they
are written.

The coordinator loads the files in `references/` only when a step first needs them, so its baseline
stays small. A config that still has the older `successor_at_context_tokens` keeps working: its value
is read as `successor_after_takeover_tokens`, and step 0 says so. SKILL.md step 8 has the full rule.

## Two modes

- **Present** (the default): you are here. Decisions are asked as they come up.
- **Away** ("overnight", "while I'm away"): nothing is asked. Only rows you approved before leaving
  start, and every decision goes into one morning file (`references/morning-file.md`), the first
  thing you read when you return.

Say "I'm leaving for <time>" to switch to away mode, and "I'm back" to switch back; other messages
while you are away are acted on and leave it away. Crew Chief stays on until you turn it off, an
off-ramp you accept turns it off, or the limit you set before leaving is reached. Your progress
is saved; re-enter `/crew-chief` to pick it back up.

## Working around the app's limits

Some limits come from the Claude desktop app, not from the skill. These are the ones a run meets
most often, and what the skill does about each.

- **At night, a new session waits for your click.** The app starts a session only in a turn you
  started. A turn woken by a timer, a background job or another session's report can only propose
  one, as a card. carry-on can write a hand-off while you sleep, but it cannot start the next
  session, so a run that needs a new session stops there until you return. The skill works around
  this before you leave:
  - **A standby successor.** The "Before you leave" card offers to start the next session on a row
    now, while you are here (config `standby_successor`). It reads nothing and waits. When the
    session before it reports, the coordinator sends it a `go:` message and it carries on by itself:
    messages reach a running session in any turn, only starts are refused. It counts against the
    session limits from the moment it starts.
  - **Read-only rows to fill the night.** Approved rows that build nothing can be started before you
    leave, so the night is not idle while build rows wait.
  - Anything that still needs a start is listed first in the morning file, in the order to click.
- **A scheduled wake does not get around it.** A turn started by a scheduled task is not yours
  either. It can check on the run, but any start it needs is still a card.
- **A restart of the app stops background timers without a word.** Every coordinator turn checks
  that its timer is still alive and starts a new one if not. After a restart nothing wakes the run
  until a turn arrives, and the morning file says what was interrupted.
- **A side session waiting on a long test cannot watch it.** It wakes only when the run ends, so a
  run that hangs would hold the build slot until someone looks. Each run is given its own estimate
  (`build_slot.py --expect-minutes`), the slot stops it at three times that and reports "timed out"
  (exit 78), and the coordinator's checks flag any slot held past that point.
- **Every wake re-reads the whole conversation.** Side sessions chain a round's test steps into one
  job, so a round costs the coordinator one wake, and a routine wake gets one line and one command.
- **Context fills up.** Sessions hand off at the limits above. A task split across several sessions
  keeps one carry-forward file that starts with a short takeover summary, so each new session reads
  the summary instead of everything that came before.

## How questions reach you (present mode)

Everything comes to you in the coordinator's session, as option cards. You should not have to leave
it to answer anything.

- **Side sessions do not ask you directly.** A side session that needs a decision sends the
  coordinator its question, options and recommendation; the coordinator asks you and passes your
  exact words back.
- **Discuss in <session>.** Every relayed card also offers to take you to that side session, for when
  you want its full context first. An ordinary decision can be answered there; the side session
  reports your exact words back.
- **Reviewer sends happen in the coordinator.** When a review skill is configured, the coordinator
  asks that skill's own send question here, with the request's fingerprint recomputed just before
  asking, and sends only after your own click. You can discuss a send in the side session, but the
  click is always here, so only one session can approve and send a given review.
- **Only what cannot be done here** (a step on a device, or a question a side session asked you
  directly anyway) appears in one "Waiting for you in other sessions" block at the top of a reply,
  each with a card. Session links anywhere else are references only.

## What it never does

These bind the coordinator and every side session, whatever a side session's note says:

- tag, deploy, or write secrets or remote config;
- commit, push or merge, except on your own word for that specific change, or under a standing
  landing approval you gave in your own words naming the row, phase and paths (a general "go ahead"
  approves nothing);
- send anything to a reviewer, or answer a send question for you; the exceptions are the
  coordinator's send after your own approval in its session, and a standing send approval your review
  skill recorded ([references/standing-approvals.md](references/standing-approvals.md));
- flip a feature flag;
- change the status of a release-blocking ledger row, except on your word naming the row and the
  status;
- archive a session you have not named, or one whose work is not saved outside its worktree;
- delete or discard a worktree, branch, stash or file it did not create, unless you name it.

The coordinator also never builds, tests or edits product code, never makes a product or wording
decision for you, and never ends a process it did not start.

## What is in this folder

| Path | What it is |
|---|---|
| `SKILL.md` | The procedure the coordinator follows, step by step |
| `references/brief.md` | The template for each side session's brief |
| `references/ready-note.md` | The report each side session writes when its row is done |
| `references/morning-file.md` | The away-mode decision file |
| `references/config.md` | Every config field |
| `references/questions.md` | The status line, and how questions reach you as cards |
| `references/standing-approvals.md` | Standing landing and send approvals: the two exceptions on the Never list |
| `references/archive.md` | When a side session is finished, and archiving it |
| `references/builds.md` | Build slots, the machine gate and the memory-pressure abort |
| `references/likelihood.md` | The default likelihood scale, and how a rating is written |
| `references/history.md` | The evidence behind each rule (not read during a run) |
| `references/revisit.md` | The checklist to answer after every 2 to 3 runs (not read during a run) |
| `revisits/` | The dated answers to that checklist |
| `config.example.json` | A filled-in config |
| `scripts/build_slot.py` | Runs a build only when a slot is free and the machine gate passes; stops it under critical memory pressure, or at three times its estimate |
| `scripts/machine_gate.py` | Checks memory pressure, CPU, disk space and competing processes before a build |
| `scripts/measure_ready.py` | Re-measures what a side session's report claims, fingerprints its worktree, checks running rows' file sets, checks a brief against the template and the project's test rules before it starts, checks a carry-forward file's takeover summary, and finds typed placeholder times in a run-state file |
| `scripts/timer_check.py` | Runs the coordinator's timer checks in one command, including slots held past their estimate |
| `scripts/break_check.py` | Runs a break-the-fix check the same way every time, with two attempts per check |
| `scripts/find_config.py` | Finds the project config, under its current name or the one used before 1.0.2 |
| `hooks/suggest_crew_chief.py` | Suggests typing `/crew-chief` when a prompt describes this pattern |
| `hooks/compaction_state.py` | Optional: keeps a run's state file through a compaction (README, "Optional compaction hook") |

## Tests

The tests live outside this folder, in the repository's `tests` folder. From there:

```bash
python3 -m unittest -q test_crew_chief_scripts
```
