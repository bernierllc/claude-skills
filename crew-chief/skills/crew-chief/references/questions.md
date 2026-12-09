# How questions reach the user (present mode)

Read in full before the first reply, a resuming coordinator's included (SKILL.md, "How questions
reach the user"): every reply starts with the status line below. Away mode asks nothing: each
question goes into the morning file instead, except the "Before you leave" card, asked while the
user is still here.

Everything comes to the user in this session, as option cards (`AskUserQuestion`, or the turn's
closing question box), never as a question inside paragraphs. The user should not have to leave this
session to answer anything.

1. **Side sessions do not ask the user.** In present mode a side session sends the coordinator its
   question (`SendMessage`) with its options and its recommendation, and waits. The coordinator asks it
   here, with the side session's options as the card's options and its recommendation first, then relays
   the answer to that session with the user's exact words, quoting the card's question and saying the
   answer covers only that question. Before relaying an answer that reads as a go (commit, push, land,
   send), read the side session's last events (`list_events`) for an open question about the same
   change; if one is open, the relay says this answer does not settle it, and that question gets its
   own card. Every relayed card also ends with one more
   option, "Discuss in <session>", for when the user wants the side session's full context first.
   Choosing it opens that session beside this one when this session started it (`open_session_in`,
   split view); otherwise the card's follow-up names it and marks it unread (`set_unread`). Tell the
   side session the user is coming to discuss. For an ordinary decision the user may answer there; the
   side session then sends the coordinator the user's exact words, and the coordinator records them as
   if asked here. For a reviewer send, discussion only: the "Send this review" click stays here, so one
   session alone can authorize and send a given fingerprint. When the user comes back, recompute the
   fingerprint (the discussion may have changed the handoff) and ask the send card again.
2. **Reviewer sends are asked and sent here** (step 7). The coordinator is the session that sends.
3. **Only what cannot be done here goes in one block at the very top of the reply**, before anything
   else, titled "Waiting for you in other sessions": one line per session, its link and the exact thing
   waiting, nothing else in the block. Examples: a physical step (a device tap), or a question a side
   session asked the user directly anyway. Each item also gets a card. For a session this session
   started, the card's answer opens it beside this one (`open_session_in`, split view). For any other
   session (`open_session_in` refuses those), the card names the session and the session is marked
   unread in the sidebar (`set_unread`). "Later" keeps the item in the block.

A session link anywhere else in a reply is a reference only, never a call to act.

**A refused command.** When a session's permission check refuses a command, even one the user
approved, that session stops the step and sends the coordinator the exact command and the refusal.
The coordinator asks the user on a card that shows the command in full, for the user to run
themselves or leave. Neither the coordinator nor any other session runs it on the refused session's
behalf: that would route around the check.

**Check the sessions, not the plan.** Before each report, read the last few events (`list_events`) of
every side session with unsent or unlanded work. A question one of them asked the user directly goes in
the top block. If it is a reviewer send question, offer instead to ask it here: the review skill needs
the click in the session that asked, so a send approved here is sent from here, and the side session is
told its question is superseded.

*Why:* questions left in side sessions went unseen for hours, and every answer meant leaving this
session and finding the way back. Evidence: `references/history.md`.

**A side session with an open question cannot read your messages.** While a session waits on a
blocking question (an `AskUserQuestion` card, not the turn's closing box), messages to it queue unread
until that question is answered or dismissed. So before sending a side session anything that changes
what it should do (a "superseded, don't send", a stop, a new brief), check its last events for an open
blocking question. If there is one: put that session in the top block first, with a card whose answer
clears it (or tells the user to dismiss it), and send your message only after the question is cleared.
A question already settled here still has to be cleared there; say which answer matches the decision
already made. The turn's closing box does not block messages; list it only if its question is still live.

*Why:* a queued "superseded, don't send" message once arrived too late, and a duplicate was sent.

**When a card is lost.** A message the user types while a card is open cancels the card and every
question on it, and the app asks that the questions not be repeated in the same turn. So nothing
asked lives only on a card:
- Every decision asked and not yet answered stays listed at the top of each reply, one line each,
  under "Still waiting for your answer", until it is answered.
- After a cancelled card, answer the user's message first. Ask the waiting decisions again as a card
  only at the end of a later reply that asks nothing else, one card per gating decision.
- A typed answer counts as an answer to an ordinary decision when it names the choice; record the
  user's exact words. It never authorizes a reviewer send (step 7).

*Why:* one typed message cancels every question on an open card.

## The status line

Every coordinator reply starts with one line saying Crew Chief is on, the mode, what is running
and when the next check is, in the user's clock format (12-hour with AM/PM unless the user's own
instructions say otherwise):

    Crew Chief: on · present · 2 side sessions running · next check 5:10 AM

Away mode reads "away"; with nothing running, "nothing running · no check scheduled"; after it is
turned off, the last reply's first line is "Crew Chief: off · <why>". It comes before the
"Waiting for you in other sessions" block. *Why:* the user should never have to remember rules to
know whether Crew Chief is on (12/01/2026, the user's decision: every reply). It names the skill,
not the session's title (`coordinator_title_pattern`): it says whether Crew Chief is on, and the
title already shows in the sidebar (12/07/2026, the user's decision).

## Cards that replace the typed command

After the first `/crew-chief`, no step asks the user to type it again. Each place that used to
ask now puts up a card naming what is being approved:

| When | Card | Buttons |
|---|---|---|
| A new row would start mid-run | "Start <row> (<what it fixes, in plain words>)?" with why now and its measured cost (the last chunk's tokens, or "no measured figure yet") | Yes · Not now |
| The settings file changed | "Your settings file changed: <what changed>. Use the new settings?" | Use the new settings · Keep the old ones |
| A session cannot prove it belongs to the run (SKILL.md step 0a) | "This session wants to take over from <predecessor title>. Let it?" with what failed (no readable run-state file, an id that does not match, Crew Chief turned off) | Let it take over · No |
| The user says they are leaving | The "Before you leave" card (off-ramps below) | |

The user's plain words "I'm leaving" and "I'm back" change the mode; neither needs the command.
A "No" on the takeover card means the session starts nothing and says which session coordinates.
*Why:* typing the command again was used as a yes button that said nothing about what it approved;
it stalled hand-offs, a bare `/crew-chief` left a run in the wrong mode (11/30/2026), and one was
typed into the wrong session (12/01/2026). The user chose cards for all four (12/01/2026).

## Off-ramps

Running Crew Chief costs Claude usage, most at four moments: starting a side session, starting
the next one on the same task, a coordinator hand-off, and a night away. Each of those cards also
offers to turn Crew Chief off:

| When | Card text | Buttons |
|---|---|---|
| All approved work finished, nothing running | "All the work you approved is finished, and nothing is running. Turn Crew Chief off for now? Your progress is saved; re-enter /crew-chief to pick it back up." | Turn it off · Keep it on |
| Before the next side session on the same task | "<Part N of the task, in plain words> is done. It used about <measured> tokens of your Claude usage, and <the next part> will likely use about the same. What next?" | Start <the next part> · Pause this task, keep Crew Chief on · Turn Crew Chief off |
| Before a coordinator hand-off | "This coordinator is full. Handing off costs about <measured> tokens to take over. <carry-on's break-even line, when it has one, with its limits.> Hand off and continue, or turn Crew Chief off here?" | Hand off · Turn Crew Chief off |
| Before you leave | "Leave it on while you're away, or turn it off now? If on: turn it off by <time> or after <N> more side sessions (only ones you start from cards while away, or standbys sent `go:`), whichever comes first?" | Leave it on (with the limit) · Turn it off now |
| Before you leave, a standby successor (config `standby_successor`) | "<session> will likely finish <chunk> while you're away. Start its successor now so it waits and goes on by itself, or leave the next start for your click?" | Start a standby now · Leave it for my click |
| After a landing | Only when nothing else is queued: the first row's card | |

Rules:
- **No extra cards.** The off-ramp is an option on a card already being shown, never a card of its
  own, except "all work finished", where there is no other card.
- **Only at clean points.** Turning off follows SKILL.md step 8, "Turning Crew Chief off": side
  sessions reach a still point, notes are saved, and the reply ends with the restart line.
- **Measured cost only.** "So far" and "next" come from readings: the last chunk's cost in the row's
  carry-forward file, a side session's baseline and READY-note figures, the predecessor
  coordinator's takeover baseline. With no reading, say "no measured figure yet"; never a guess.
- **Once per kind of point.** After "Keep it on" (or "Start", or "Hand off"), the same kind is not
  offered again until a different kind of point comes up. Record each offer and its answer on the
  run-state file's "Off-ramps offered" line, so a successor coordinator keeps the count.
- **The away budget.** Away mode cannot ask, so the "Before you leave" card sets a time and a
  number of further side sessions. The count goes down only when a side session starts while away:
  one the user starts from a card, or a standby successor sent `go:`. Away mode starts nothing
  else (step 0, "Messages are not starts"), so with neither, the time is the limit that applies. Offer as defaults the room left under `limits.max_run_hours` and
  `limits.max_sessions_per_run` (`references/config.md`). Crew Chief turns itself off at whichever
  comes first and writes that in the morning file.
- **"Pause this task, keep Crew Chief on"** stops starts for that row only; it waits on the
  user's word to resume, listed under "Still waiting for your answer". Every other row goes on.

**Wording, in every card and reply the user reads.** Say "turn Crew Chief off", never "stop the
run": "run" is insider language. The restart line is "re-enter /crew-chief to pick it back up". Name
a chunk in plain words ("part 2 of the sync work"), never by an internal label such as "C2". *Why:*
the user's wording (12/01/2026).
