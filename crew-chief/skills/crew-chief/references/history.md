# Why the rules are as they are

Evidence behind the rules in `../SKILL.md`, from the runs that produced them. SKILL.md keeps a
one-line reason beside each rule; the full account is here. Not read during a run.

## The resume exception (11/23/2026)

*Why:* every coordinator handoff stalled at "please type /orchestrator" until the user noticed, while
side sessions waited, though step 0a's resume adds no new consent: the earlier yes already covers
the inherited rows. The user chose reading the files over dropping the flag, injecting the skill
through a hook, or starting the successor's brief with the command (11/23/2026).

## When to use it (cost rules R1, R2)

*Why:* the 11/15-18/2026 cost measurement tied spend to how many long sessions ran at once
and how large each one grew (cost rules R1 and R2, adopted 11/20/2026).

## Reference files on demand

*Why on demand:* everything a coordinator reads before its first change is part of its takeover
baseline, and fresh coordinators measured 183,847 to 208,249 tokens there (11/23-25/2026); a file a
step never reaches costs on every reply for the rest of the session (cost rule R2).

## A queued row's card waits for room (11/25/2026)

*Why:* on 11/25/2026 a card proposed while three rows ran
  was clicked before any finished, and four ran against a cap of three.

## Starts the app refuses (11/20-22/2026)

*Why:* on 11/20/2026 two starts the user approved inside a notification-driven turn were refused and
became cards; that night the coordinator started two builders early, five against a cap of three,
because it could not start them later; on 11/22/2026 two successors waited all night as cards while
away mode's standing permission promised a start.

## How questions reach the user (11/20-21/2026)

*Why:* in the second run (11/20 to 11/21/2026) a side session's send question sat open for hours while
the coordinator listed it only as "your click there, whenever you like", and the user found it. Links
and cards mixed into long replies hid what needed the user and where, and every answer meant leaving
the coordinator's session and finding the way back. The user chose "everything here" after comparing it
with a top block plus split view, and with relaying questions while sends stayed in the side sessions;
the user then added the "Discuss in <session>" option, keeping the send click in the coordinator.

## A side session with an open question (11/21/2026)

*Why:* in the same run a "superseded, don't send" message never reached a side session while its send
question was open; the user answered the stale question and the side session sent a duplicate (it
failed harmlessly). The user approved this rule on 11/21/2026.

## When a card is lost (11/23/2026)

*Why:* on 11/23/2026 four card sets were cancelled by incoming messages, each needing a re-ask later;
a batch of four questions meant one interruption dropped all four.

## The run-state file (11/20-23/2026)

*Why:* across five coordinator handoffs on 11/20-23/2026: a successor could not withdraw its
predecessor's successor card (a duplicate start waited one click away); a detached side session
could no longer find its coordinator through `linked: true` and had to be re-pointed by message; a
coordinator put a new READY path in its predecessor's folder, and live notes in older folders blocked
an archive; and a successor coordinator restated the whole step 0 for a set the user had already
approved.

## Batching small rows (11/25-26/2026)

*Why:* on 11/25/2026 three small ordinary rows each spent 183,000 to 209,000 tokens taking over
   and 37,000 to 65,000 doing the work; one session for all three would have taken over once.

## Release scope direction (11/25/2026)

*Why:* on 11/25/2026 a row promoted into
  the release had its send held, and the user's answer to the scope question was "send".

## Stand the old session down (11/22/2026)

*Why:* on 11/22/2026 a resent decision woke a stopped session, which resumed editing while its
successor was being briefed on the same worktree; the successor caught it only by the fingerprint.

## Hand-off limits (11/15-25/2026)

*Why tokens, not a percent:* the retired `successor_at_context_pct` (60) meant 600,000 tokens on a
1M window, a guess no run had measured. The 11/15-18/2026 measurement found 57% of re-read input
above 400,000 tokens; every reply costs more as a session grows (cost rule R2, adopted 11/20/2026),
which is why the ceilings stay absolute. *Why a baseline:* fresh coordinators measured 183,847 to
208,249 tokens right after taking over (three coordinators, 11/23-25/2026), so a 250,000 line counted
from zero left 40,000 to 65,000 tokens of work, and one review round needed seven sessions; the user
chose to count from the baseline on 11/25/2026. The coordinator's 850,000 ceiling was meant to leave
room to write the handoff before auto-compaction at 97% of a 1,000,000-token window; that premise
was wrong (finding 23, below).

**Finding 23 (measured 11/30/2026): the app auto-compacts far below the window.** Across 81
transcripts over 1 MB from 11/27 to 11/30/2026, 28 auto-compactions in 21 sessions came at 205,103 to
702,463 tokens (median about 430,000) of a 1,000,000-token window, every one `trigger:auto` and
`precomputed:true`, none near the 97% `get_usage` reports; one side session read 374,066 and was
compacted at 375,221 a minute later. Cause not known. The user kept the hand-off ceilings and chose
checkpoints (`checkpoint_from_tokens`, 200,000): past it, each session writes its state to disk
before each step, so a compaction loses at most the step in progress. A plain lower ceiling was set
aside: a takeover alone measures about 165,000, so a ceiling below the lowest compaction would leave
about 40,000 tokens of work per session. Re-measure: grep `"compactMetadata"` in the session
transcripts under `~/.claude/projects` and read each `preTokens`.

## Checks from earlier runs

Each of these happened in a real run of this skill (the first on 11/19-20/2026, later ones as dated); each
is a step above, listed here with its evidence.

| Check | Why |
|---|---|
| Times from file stamps, not note text | A note said it finished at 02:10; its file was stamped 02:01 |
| Status-cell length measured before writing | A ledger cell went over its 1600-character hard budget twice |
| Read code before stating a gate | The coordinator stated a gate from memory that the code contradicted |
| One line or none for "still waiting" turns | Lesson the run itself recorded; the notes read for this draft do not show the turns, so the cost is unmeasured |
| Follow-ups go to the session that has the context | It already holds the row's files, evidence and reasoning |
| Name your own stray processes before blaming another session | A side session read its own 73 orphaned test-runtime processes as another session's run; the coordinator found it |
| Every question asked in the coordinator's session; the coordinator sends reviews after the user's click there (second run) | A side session's send question sat open for hours while the coordinator reported it as "whenever you like"; each answer meant leaving the coordinator's session and finding the way back |
| Clear a side session's open question before messaging it (second run) | A "superseded, don't send" message never reached a side session while its send question was open; the user answered the stale question and the side session sent a duplicate (failed harmlessly) |
| A start in a turn the user did not start is a card, never an early start (11/20-22/2026) | Starts approved in notification-driven turns were refused; one coordinator started builders early, over the cap, to get around it; two successors waited all night as cards |
| A run-state file, and a short resume form of step 0 (11/20-23/2026) | Five coordinator handoffs lost the coordinator's own id, folder and cards: a predecessor's card could not be withdrawn, detached side sessions lost their coordinator, a READY path went to the wrong folder |
| Stand a session down before starting its successor (11/22/2026) | A queued message woke a stopped session, which resumed editing while its successor was being briefed on the same worktree |
| One card per gating decision; nothing asked lives only on a card (11/22-23/2026) | Typed messages cancelled four card sets of up to four questions each; a typed "send it" could not authorize a send, so a second card was needed |
| A row's file set is checked again at each wake, not only when rows are chosen (11/23/2026) | One side session edited a test outside its files (11/21) and another added a file its brief allowed (11/21); neither collided, but only the side sessions themselves checked, and step 5 compared a worktree with its own note, not with its brief |
| The coordinator offers the sibling scan when a fix becomes final (11/22/2026) | Three fixes landed and no session offered bug-echo: the side sessions could not ask, and no step owned it. The user had to ask; the scan then found 2 bugs and about 40 watch sites |

## Standing send approval (11/29/2026)

*Why:* in the month before, the user's review skill recorded more than a hundred rounds sent to the
reviewer and only a handful prepared but not sent, some of them superseded rather than declined. The
user said they had rarely withheld a send. The per-round card was mostly a wait, overnight above
all. The request came from a run's coordinator on 11/29/2026. Its first half (landings) was built at
once; this half waited until the review skill itself gained a bounded standing-send path, reviewed
and accepted by the reviewer before it was adopted, because this skill must never send by a route
the review skill does not provide. So the record, its limits and its revocation all live in the
review skill; this skill only checks what the card path checks and calls that path.

## A restart drops the timer (11/29/2026)

*Why:* in a run on 11/29/2026, the app's sessions restarted at midday. The coordinator's 30-minute
timer was gone, a side session's iOS test run was interrupted, and the side session waited idle once
its own monitor expired. Nothing noticed for about an hour, until the user asked for status. The
timer rule assumed a background command always fires. Now every turn starts by checking that the
timer's process is alive, and a lost timer means re-measuring every running side session before
starting a new one; briefs tell side sessions the same about their own background runs.

## Two coordinators after a card-started hand-off (11/29/2026)

*Why:* in a run on 11/29/2026, a coordinator wrote its HANDOFF block and proposed its successor as a
card. The user clicked it a couple of minutes later, and the successor took over cleanly. Nothing told
the predecessor. Its timer fired and a READY note arrived, and for about nine minutes both
coordinators acted on it: two cards for the same landing decision (the user answered both the same
way) and two landing relays to the side session, which landed once and ignored the second. The
predecessor found its successor by itself, stood down and logged the slip in the user's error log.
The fix works from both sides: the predecessor checks for a successor before acting on any event
after its HANDOFF block, and the successor stands the predecessor down by id before re-pointing
anyone.

## Standing landing approval (11/29/2026)

*Why:* in a run on 11/28-29/2026, 22 chunks of one build row took about 69 hours, and about 28 of those
were chunks waiting for a per-landing card, mostly overnight while the user slept. The user picked
"Land chunks that touch only this module" as a standing approval on a card, and the coordinator could not honor
it: the shared Never list allowed a commit only on the user's word for that specific change. Its
offer of the approval was itself logged as a slip (the user's error log). The exception is
bounded so it cannot widen silently: it must name the row, the phase and the paths, every landing
re-measures the full set of conditions, any failure falls back to a card, and reviewer sends, tags,
deploys, ledger status and flags stay outside it. The request came from the run's coordinator on
11/29/2026; the user chose to build it in the skill lane, held until their word.

## Fixes from the 11/27/2026 revisit

All from the first run on bundle `257f40f` (two coordinators, 11/26 06:58 to 11/27 ~13:00);
answers and evidence in `../revisits/2026-11-27.md`. The user approved each fix on 11/27/2026.

| Rule | Evidence |
|---|---|
| Every brief built from the template and checked with `measure_ready.py brief` (step 3) | 11 of 12 briefs written on `257f40f` were copied from older briefs and lacked the READY-by-SendMessage paragraph the template had gained on 11/26 (finding 1) |
| A run limit reached asks the user (step 4a) | The run started 11 side sessions against a limit of 8 and ran about 26 hours against 10; no card or morning-file line said so (finding 4) |
| A row worked in chunks keeps one carry-forward file (step 8) | Five successors on one row each read every earlier READY note: baselines rose from 306,754 to 463,051 tokens, and the work each could do under the 650,000 ceiling fell from about 190,000 to about 96,000 (finding 5) |
| Archiving names the kept worktree; the approval covers removing it (step 8) | Eight archived sessions kept their worktrees (8.6 GB for one); the coordinator removed each with `discard_kept_worktree`, a step the skill did not name (finding 9) |
| While side sessions run, only starts and sends are cards | A card open from about 09:10 to 16:20 held a READY note written at 09:30 and every 30-minute timer check behind it; whether the note's message was queued or lost is uncertain (finding 2) |
| The coordinator reads its own context at every timer firing and READY note, into a "Context readings" table | Orc 1y's last self-reading was 244,424 (11/26 evening); its baseline 178,473 put its hand-off point at 678,473 and its ceiling at 850,000, and it ran past both and was compacted (the user's error log, entry 495). Orc 1z kept such a table and stayed in bounds (finding 3) |
| `measure_ready.py overlap`: an entry ending in `/` covers its folder | A row that owned `Sources/Module/` and `--ignore ".claude/"` matched nothing, a false FAIL; the coordinator measured by hand (finding 6) |
| A side session that compacts hands off with "handoff: context" (brief) | One side session compacted at about 522,000 and treated its baseline as void on its own (finding 7) |
| A card that depends on a landing waits for it | A successor card was clicked before the chunk it built on had landed; its brief's own base check caught it (finding 8) |
| Search live briefs for a path before recommending its removal | The coordinator removed a scratch worktree its own successor brief offered; the successor stopped on the missing path (the user's error log, entry 487; finding 10) |
| Step 0's scope-first recommendation does not apply to a row the user named | A routed row outside the release, named by the user, got a "start the round" recommendation against the rule; the user chose to go ahead (finding 11) |
| "Do this task here" on a start card: ask once, then start | The coordinator improvised the same answer twice (11/25, 11/27) (finding 12) |

## Fixes from the 11/29-30 overnight run (findings 19 to 22)

From the Stuffolio coordinators' run on bundle `438d131` (11/29 19:11 to 11/30 04:3x). The user
said "fix all now" on 11/30/2026.

| Rule | Evidence |
|---|---|
| The brief check compares the brief's Never list with SKILL.md's current shared list (finding 19) | 3 of the run's last 5 briefs were built partly from an earlier brief, against step 3; one of those sources lacked a template line, and nothing compared the copied Never list with SKILL.md |
| `BRIEF_REQUIRED` carries the restart line (finding 20) | `25583d9` added the line to the template but not to the check, against the template's own header; a brief without it passed 2/0 |
| `/usr/sbin/sysctl` in `build_slot.py` and `machine_gate.py` (finding 21) | With PATH=/usr/bin:/bin the bare name raised ENOENT and the slot printed "memory pressure unreadable; the build runs without the abort watch"; one side session's two slot runs showed that line (whether its PATH was the cause was not measured) |
| A quiet test run is not a stuck one: never end it for being quiet; report after 60 minutes (finding 22) | A side session's own monitor ended two of its iOS test runs after 10 quiet minutes, about 40 minutes lost; another side session's iOS run was silent 21 minutes and passed |

## Fixes from the revisit of 11/30/2026 (two counted runs on `3796b3f`)

From two runs of one app's coordinators on bundle `3796b3f` (11/30/2026, 06:08 to 20:23), plus the
findings queued since 11/27. The user decided all 40 items by card on 11/30/2026: "Accept all 7
(Recommended)", "Accept all 22 (Recommended)", and "Fold x-3 into this batch, defer the other two".
Answers: `../revisits/2026-11-30.md`.

| Rule | Evidence |
|---|---|
| Run-state times come from `date` or a file stamp; "~" only for an event not seen (2) | "~" times drifted up to about 1h40m; three drifts in one window, an "away since 08:4x" against 08:24 |
| Run-state sections are rewritten, headed "as of" before a hand-off, and checked by `measure_ready.py run-state` (5) | Side-session, card and waiting sections kept old states below HANDOFF blocks in four coordinators; one live file missed three sessions and two cards |
| Session limits: `max_successors_without_landing` per row, a higher run count, and every ask says why (29, 15) | Five raises in two days (26, 28, 30, 32, 33), all for planned successors on one chunked row that kept landing, each granted at once; one coordinator lowered its count when archiving and reached 15 of 12 |
| Step 0 states the mode and how to switch it (30) | A bare /orchestrator typed to mean away mode left the run present; the first away stretch did not count |
| After an app restart, a scheduled wake when the app offers one; a morning-file line for what it interrupted (31) | A restart at 09:12 killed the timer and a side session's build; the run stalled 3 hours until a typed line |
| Away mode warns about its own hand-off and parked sessions; parked sessions wait idle (32) | A context hand-off and the coordinator's own hand-off card waited 3h31m for a click; a parked session grew 335,307 to 398,419 with nothing built |
| Hash-list FAIL says how entries resolve (1) | Two notes' lists had entries relative to an evidence subfolder: all "missing" while `shasum -c` gave 18/18 OK |
| Hand off at the last clean boundary, on a reading, never skipping carry-on (3) | Four coordinators handed off 80k to 240k early, one on an estimate; one skipped carry-on "for lack of budget" |
| `cards_while_side_sessions_run` (6, with 4) | The user chose "Always cards" on 11/28 against the start-or-send rule |
| Landings report the main checkout's lag; opt-in fast-forward (7) | The main checkout was 11, then 31 commits behind; checks run there read old code |
| A hand-off withdraws its own unclicked cards (9) | A card for one row stayed clickable while the successor proposed a second |
| A predecessor is archived only once its inherited workers are archived or detached (10) | `archive_session` also archives idle children; one coordinator caught it at the moment of archiving |
| Worktrees are measured read-only; new files via `git diff --no-index` (11) | `git add -N` was run in a worker's worktree twice in two days |
| A send's approving option carries no "(Recommended)" (12) | The review skill refused the suffixed option; the user clicked twice |
| A send's reply is recorded through `review.reply_command` (13) | The review status kept "reply not recorded" after the row landed |
| Step 0 reports whether project hooks are loaded (14) | Worktree sessions showed 0 hook outputs against 66 and 11 in main-checkout sessions |
| The morning file is rewritten, with an "as of" line (24) | "Nothing landed" after a landing; "Running: 9w" after it stood down |
| A compaction gets its own Context readings row (25) | A 396,662 compaction appeared nowhere in the file |
| Promised cards become "To do at landing" lines (26) | A bug-echo card promised "when its fix lands" never came; three candidates waited behind a limit raise |
| A gate that passes unmeasured says so; the abort-watch message is accurate (27, R1-b) | "CPU idle unmeasured" passed twice in a day without a word; "runs without the abort watch" was printed while the watch kept trying |
| `waits` prints `ahead_at_ask` and `slot`; interrupted runs leave a record (28, R1-c) | Both fields were recorded but not printed; an interrupted build left no record |
| Chunks per session planned from the last chunk's measured cost (R1-a) | Three of three builders did one chunk (184k to 233k tokens) against briefs planning two or three |
| The READY note names when its checkpoint was first written; the timer looks for STEP lines (R1-d) | A checkpoint first written at 396,228 against a 200,000 figure; two STEP lines in 6.5 hours above the figure |
| Short names are given at start and never move (R1-e) | One row was "10a", "10b", then "10c"; the user's typed name pointed at the wrong session |
| Background runs use the tool's tracked mode, never a shell `&` (R1-h) | Two side sessions started runs with `&`; nothing reported their end |
| A brief's base is the remote's main at start (R2-A) | A landing before the click made a card's pinned base stale; the card was withdrawn and rebuilt |
| Discards are asked with archives before the user leaves (R2-B) | 17.7 GB of kept worktrees waited for the morning |
| In a turn the user did not start, the start cards are the question (R2-D) | "Start both (Recommended)" could start nothing; two more cards followed |
| Away mode offers read-only rows before the user leaves (X-3) | A run idled 21:56 to 04:09 after one decision point; the app refuses starts once the user is gone, so the fill must start before |

## Fixes from run 3 (12/01/2026, evidence only, on `d6f9f01`)

Run 3 ran from 11/30/2026 9:41 PM on bundle `d6f9f01`. The user decided by card on 12/01/2026 that it
does not count toward the release gate ("Evidence only; confirm revised") and that its findings be
built into the next bundle, confirmed by the next coordinator's run on it. The always-on design and
its four decisions: the user chose every recommended option by card on 12/01/2026 6:13 AM (turns off
on the user's word, an off-ramp, or a limit; a yes/no card for a new task; the status line on every
reply; a card for a session that cannot prove it belongs).

| Rule | Evidence |
|---|---|
| A bundle change under a running side session: check its brief, send the missing lines by message, never restart it (R3-1) | The run moved to `d6f9f01` while a builder ran on a brief built at `3796b3f`; that brief failed the new check on three lines, and the coordinator relayed them by message, which the skill neither asked for nor forbade |
| Away mode ends only on the user's word that they are back (R3-2) | On 11/30/2026 a one-line instruction typed during away mode switched to present; the user went back to bed, and a decision card held the coordinator for six hours instead of going to the morning file |
| On until turned off; cards instead of "type /orchestrator" after the first; a status line on every reply (R3-3 A) | Before 11/23/2026 every hand-off stalled at "please type /orchestrator"; on 11/30/2026 a bare `/orchestrator` meant to start away mode left the run in present mode; on 12/01/2026 one was typed into the watcher session by mistake. The user, 12/01/2026: "I think most users would think that once invoked, orc would run throughtout a session, and successor sessions." |
| Off-ramps on the costly cards, with measured cost, once per kind; the away budget (R3-3 B) | A coordinator re-read about 355,000 tokens per turn, a single chunk cost a builder about 188,000, a takeover 160,000 to 250,000; nothing prompted a user to turn it off at a cheap point |
| Side sessions chain a round's test steps into one tracked job and say how long it takes (C1) | Notices of a side session's ended turns, not messages it sent, woke the coordinator: 28 of 37 logged wake-ups across three coordinators (a floor: unlogged wakes are missed); one builder ended four waiting turns in 25 minutes for one round |
| A routine wake gets one line and one command (C2) | Every progress line of one coordinator ended "Timer alive; Orchestrator checked": several commands per wake, their output re-read on every later reply |
| One script for the timer's checks, a five-line summary (C3) | Each firing ran about eight separate checks (run-state, files, load, stall, slots, disks, simulators, bundle) |
| The coordinator hand-off figure is left unchanged until wakes per hour are measured with the chained jobs in place (C4) | A coordinator at 408,610 tokens pays about 2.5 times per wake what one at 160,000 does, but no reading yet of how often it wakes once side sessions chain their tests |
| The timer is set from the side sessions' own estimates (C5) | A 40-minute run cost two firings (at 30 and 60 minutes) where one at 45 would do |
| A landed row's chain worktrees are checked with `discard-check` and offered for discard (R3-4) | One project reached 79 worktrees; about 44 older ones held 2 to 34 uncommitted edits each; an audit of 72 found 36 safe to discard (38.6 GB) and 36 holding work found nowhere else, though most of their rows had landed |
| A destructive step the user asks a side session for directly runs the coordinator's checks first, skipping and naming what fails (R3-5) | On 12/01/2026 6:28 AM the user told the worktree audit session "Discard the 36 safe ones"; it removed them before the coordinator's owner check arrived, and 24 were working folders of sessions not yet archived (no data lost; branches kept) |

## Proposals from run 4 (12/02/2026, built in a copy, not yet confirmed)

Run 4's coordinator sent seven proposals to the skill lane on 12/02/2026 on the user's word ("Send to
Skill lane"). The user chose to have them built in a copy of `b230650` while run 4 finished on that
bundle ("Build in a copy now"), and asked for an eighth: a standby successor started before the user
leaves. A later run on the bundle that carries them confirms them.

| Rule | Evidence |
|---|---|
| `build_slot.py --expect-minutes` stores the estimate and stops a run at `builds.overrun_factor` times it, exit 78 "timed out" (proposal 1) | A negative control estimated at 5 to 7 minutes hung for 62 minutes; nothing in the slot knew how long it should take |
| The timer's builds line, and every wake's `--quick`, flag a slot held past the factor times its estimate (proposal 2) | A timer firing saw the slot held for 44 minutes and did not flag it (Stuffolio E-555); the side session, waiting on its run, never woke to make its own 60-minute check |
| Two attempts per break-the-fix check, then carried forward (proposal 3) | About 103 minutes of slot time went to five attempts on one check: three breaks that did not build (Stuffolio E-554), the hang, and one pass with the fix broken |
| `measure_ready.py brief --config` checks the brief's test wording against config `test_scope` and `brief_rules` (proposal 4) | Five briefs ordered both platforms' full suites per chunk against the project's rule of full suites once per round (Stuffolio E-553) |
| `break_check.py`: one way to run a break-the-fix check (exact-once apply, build first, one-test trial, limited runs, restore with a hash check) (proposal 5) | Each builder wrote its own control script; one applied a break that did not compile three times before a build showed it |
| A carry-forward file starts with a short takeover summary that successors read instead of the whole file (proposal 6) | Takeover reading cost 190,000 to 280,000 tokens per session, so each session carried one chunk where two would fit |
| Times come from `date`; `measure_ready.py run-state` fails a placeholder time (proposal 7) | One run-state file held fifteen typed placeholders such as "04:4x", some ahead of the real time |
| A standby successor started before the user leaves, sent `go:` when its predecessor's note arrives (the user's request) | The app refuses a start in a turn the user did not start: a READY note arrived at 11:57 PM and the next chunk's card waited 4 hours 22 minutes for the user's click |
| The timer's firing runs `timer_check.py --fired` (R4-1) | At two firings the check read the timer that had just ended by design as "timer GONE" and prescribed the lost-timer path; the coordinator had to see through it each time |
| `measure_ready.py check` fails a READY note without the "Other worktrees I made" row (R4-2) | Three of five notes on `b230650` left the row out, gave the fact in prose, and passed |
