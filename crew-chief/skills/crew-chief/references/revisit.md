# Revisit (after 2 to 3 runs)

Promote, change or retire this skill on evidence. At the revisit, check:
- Did any READY note fail re-measurement? Which step caught it?
- Did any row collide with another writer despite step 2?
- Did away mode ever need a decision it could not defer? What happened?
- Was any tool in "Where it runs" missing or failing, and did the run stop or degrade as the table
  says?
- How long did side sessions wait for build slots and for the gate (which limit held them:
  `build_slot.py waits` lists each run's record), and
  did any build collide or hit memory pressure anyway? Did the load watch stop new rows? Was any
  build stopped under critical pressure (exit 76), and did its rerun pass? Set
  `max_parallel_builders`, `max_concurrent_builds`, the gate limits and the abort timing from that.
- Did any side session stall (hung, ended without a note, gone)? Did step 4a's timer catch it, how
  long after it stopped, and did a successor finish the row? Set the `limits` defaults from that.
- Was the model pick wrong for any row (a build that needed a design pass, or the reverse)? Did
  any side session's own rule check still disagree with the coordinator's pick, and what did
  following the rule cost compared with `models`?
- How many morning-file lines did the user answer without needing more context?
- Did the status-cell, time-stamp and code-before-claim checks fire again?
- What baselines and context figures (tokens) did READY notes report per round, and did the
  successor trigger or a "handoff: context" note fire? Did a successor redo work the note should have
  carried? Set `successor_after_takeover_tokens` and `successor_hard_ceiling_tokens` from those
  numbers (250,000 comes from the 11/15-18/2026 cost measurement; 650,000 was the user's choice on
  11/25/2026, not from a run of this skill).
- Did the coordinator thresholds hold (`coordinator_successor_after_takeover_tokens` 500,000,
  `coordinator_successor_hard_ceiling_tokens` 850,000, chosen 11/25/2026)? What did a coordinator
  reply cost above 250,000 tokens of context (cost rule R2), how much work did each coordinator do
  between its baseline and its handoff, and did loading reference files on demand lower the
  baseline?
- Did the weekly pace check or the running-session cap ever hold a start, and was that right? Set
  `pace_margin_pct` and `max_running_sessions` from that.
- Which rows were marked routed, and did any ordinary row stop for re-tiering? Did a round cap or a
  moved release target ever hold a round?
- How many starts became cards ("Starts the app refuses"), and how long did each wait for a click?
  Did step 0's away-mode warning change what the user queued?
- Did a successor coordinator resume from the run-state file without asking the user what the file
  already held? Was any stale card clicked, or withdrawn by its predecessor?
- How many cards were cancelled by a typed message, and was any waiting decision lost anyway?
- How many bug-echo cards were asked, how many scans ran, and what did each find? Did the user
  still have to ask for one?
- How many files did side sessions ask for, and how many did the file watch find first? Did either
  ever find two rows on one file, and what did the user choose?
- Did a successor that resumed from files (the exception at the top of this file) drift from the
  procedure, or resume something the earlier yes did not cover? How often did it stop for the typed
  command, and was each stop right?

- Rules added 11/27/2026: did any brief fail `measure_ready.py brief`, and was it rebuilt from the
  template? Did a run limit reach the user, and what did the user choose? Did a carry-forward file
  keep successor baselines flat along a chunked row? Did any card sit open while side sessions ran,
  and did the timer's checks keep firing? Did the coordinator's "Context readings" table show it
  handing off at its point? Was any kept worktree removed after an archive, or held by a live brief?

- Rules added 11/30/2026: did any run-state check (`measure_ready.py run-state`) fail, and what was
  missing? Did a limit ask, and did its reason let the user answer at once? Did a row reach
  `max_successors_without_landing`? Did a hand-off land at a clean boundary with its carry-on block,
  and were its cards withdrawn? Did an app restart happen, and did a scheduled wake resume the run?
  How far behind was the main checkout at each landing, and was it fast-forwarded? Did any gate pass
  without measuring, or any build slot run end "interrupted"? Did a send's reply get recorded? Did
  the morning file agree with the run-state file when the user opened it?

Record the answers in `../revisits/<date>.md` before changing the skill.
