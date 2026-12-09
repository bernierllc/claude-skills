# The morning file (away mode)

One dated file per run, at the config's `morning_file` path. It is the first thing the user reads,
so it holds only what waits on them, each item with a recommendation. Keep it current: at each
landing, send and READY note, rewrite the lines it changes (a "Nothing landed" line, a "Running"
line, a count) and the "as of" line, never only append below them; never leave it for the end of the
night. *Why:* a file read first in the morning still said "Nothing landed" after a landing
(11/30/2026).

```markdown
# Morning decisions, <MM/DD/YYYY> (<coordinator session>)

As of <MM/DD/YYYY HH:MM, from `date`>.

<Only when the away budget turned Crew Chief off (SKILL.md step 4a, "The away budget"):
"Crew Chief turned itself off at <h:mm AM/PM>: <the time you set was reached | <N> side sessions
were started, the number you set>. Side sessions finished their current step first; nothing is
running. Your progress is saved; re-enter /crew-chief to pick it back up.">

Everything below waits on you. <What was not done overnight: nothing committed, sent, pushed.>
<Measured baseline: remote main at <commit>, so every base is current | which bases moved.>
<Fingerprints recomputed at <time from the measurement> and matching their READY notes | which did
not.> Board: <url>

## 0. Questions open in other sessions right now (checked <MM/DD/YYYY HH:MM>)

Measured from each side session's latest turns (`list_events`), not from the plan. One line per
session: its link and the exact question it is asking, nothing else. When the user returns, each
line also becomes a card in the coordinator's session (SKILL.md, "How questions reach the user").
"None" when none is open.

## 0a. Cards to click, in this order (and cards not to click)

Every card showing for a start the app refused overnight ("Starts the app refuses"): successors, and
queued rows that got a card once the caps had room. One line each with the card's session title, its
row, why it waits, and what clicking it starts. A queued row with no card yet goes under "Rows not
started", with the row it waits behind; so does a row or successor whose card waits on a landing
not yet re-measured ("waits on <row>'s landing"). Then every
card still showing that must not be clicked (superseded, or a predecessor's not yet withdrawn), with
the reason. Then each kept worktree waiting for a discard approval (an archive approved before you
left keeps its worktree until then), with its size. "None" when there are none.

## 1. Decisions (answer these first; sends wait on some)

Likelihood written level first, as in the READY notes (`references/likelihood.md`).

| # | Item | Question | Likelihood | Recommended |
|---|---|---|---|---|

A run limit reached overnight is a decision here (SKILL.md step 4a, "Run limits"): which limit, its
reading and when it was reached, "Continue to <new limit>?", and the rows waiting on it.

## 2. Reviewer sends, in this order

When you return, the coordinator asks each one in its own session, in this order; your click there
authorizes it and the coordinator sends it. <Stack and landing order.>

| Order | Item | Waits on | Fingerprint |
|---|---|---|---|

If a decision above changes a handoff, its fingerprint is recomputed before the send question.

## 3. Other items waiting on you

Landing, device checks, merges, anything else only you can do. One bullet each, with its source note.

## What each ready item changes for the user (before/after)

One bullet per item.

## Rows not started, and why

Each with the decision or condition it waits on, including any run limit reached (which limit, and
when).

## Stalled or failed

One line per event, from step 4a: the row, the session, what happened (hung, ended without a note,
gone, failed start, too many corrected notes, verifier error, an app restart and what it
interrupted), the evidence (state, last activity,
worktree status), what was done (nudge, successor, backup restored, nothing), and what is left for
you. A hung session is listed here and never stopped by the coordinator.

## Side sessions

Nothing was archived overnight; each line below waits on your approval by name.

- **Recommended to archive:** each by title, with the four "finished" checks and carry-on's checks
  that passed, and anything it made or found you might want first (links, commands, paths). Name
  its worktree and size: approving the session also approves removing that worktree once it is
  re-checked.
- **Held:** each by title, with every failing check and what would clear it, including a path a
  live brief still names.
- **Kept on purpose:** each by title, with the row work still waiting on it (a review round, landing).
```
