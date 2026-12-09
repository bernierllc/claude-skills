# Changelog

## 0.2.1 (12/07/2026)

- The hand-off limits no longer claim to keep a session clear of auto-compaction (11/30/2026).
  SKILL.md said the coordinator ceiling of 850,000 left room to write the handoff before compaction
  at 97% of a 1,000,000-token window. Measured, the app compacted 21 sessions (28 compactions,
  11/27-30/2026) at 205,000 to 702,000 tokens, not at the 97% `get_usage` reports. No limit or
  behavior in the script changes; the text now says neither limit prevents a compaction, to plan for
  one at any point past about 200,000, to keep the state a successor needs on disk, and that a
  compacted session hands off. Before, a session planned to hand off at 650,000 or 850,000 and could
  be compacted first, losing detail with no handoff block.
- The report gives a **break-even line**, advice only (12/06/2026, the user's request in the
  Crew Chief 1.0.2 work): with `--takeover-baseline` and `--context`, how many replies a fresh
  session needs to pay back its takeover (takeover / (context - takeover), the takeover taken from
  this session's own baseline); with `--replies-left N`, what starting fresh would save or cost. It
  names its limits (context growth left out; cached re-reads not measured) and never moves the
  hand-off points. In `--json` as `handoff.break_even`.
- The coordinator skill that bundles carry-on is now Crew Chief (named Orchestrator until
  12/06/2026); a code comment and `--coordinator`'s help text say so.

## 0.2.0 (11/28/2026)

First public release.

- The repository holds carry-on only. An early, provisional copy of an orchestrator skill that lived
  here (`skills/orchestrator/` and its tests) is removed; it is maintained in its own repository now.
  Its earlier changes stay in this repository's git history.
- README: platforms are stated (macOS or Linux), the hand-off limits are said to be checked when the
  skill runs or is asked, not continuously, and the link to the unpublished orchestrator is removed.
- SKILL.md: the archive and "get something back" procedures moved to `references/archive.md` and
  `references/get-back.md`, loaded when those steps run; internal rule labels are replaced by the
  reasons they stood for.

- carry-on: hand-off limits are counted from a **takeover baseline** (the user's decision, 11/25/2026).
  A session's baseline is its first `get_usage` reading after it has read what its brief or handoff
  note says to read first, and before its first change. It hands off at an item boundary past
  baseline + `successor_after_takeover_tokens` (default 250,000), or mid-item past the absolute
  `successor_hard_ceiling_tokens` (default now 650,000, was 400,000), whichever comes first. An
  orchestrator coordinator has its own pair, `coordinator_successor_after_takeover_tokens` (500,000)
  and `coordinator_successor_hard_ceiling_tokens` (850,000), which never fall back to the worker keys.
  The block's measured line now carries baseline, work since baseline, total and the hand-off point,
  and the next session's brief tells it to take its own baseline. The script takes
  `--takeover-baseline`, `--context` and `--coordinator`, prints both roles' limits and this session's
  point, and checks each ceiling is above its after-takeover figure. Its JSON replaces the two
  top-level `successor_*` fields with a `handoff` object. `successor_at_context_tokens` is deprecated:
  still read, as `successor_after_takeover_tokens`, with a "!" note in the report. Before, a fresh
  coordinator spent 184,000 to 208,000 tokens on its opening reads, so a 250,000 line counted from zero
  left it 40,000 to 65,000 tokens of work, and one review round needed seven sessions. The README
  has a new section, "When to hand off", with both roles' limits.

- carry-on: a hard ceiling, `successor_hard_ceiling_tokens` (config; default 400,000, the
  orchestrator's key and default). Past it, the skill recommends handing off mid-item at the next
  still point instead of waiting for the item to finish; the block says "handoff: context" and names
  the step reached, and its Dead ends section carries what was ruled out. The script checks the
  ceiling is above `successor_at_context_tokens` and prints both. Before, a long hunt that never
  reached an item boundary could grow without limit, since the 250,000 line waits for one.

- carry-on: a required **Dead ends** section in every handoff block: each approach tried and dropped,
  what ruled it out, and what would reopen it, or "None this session". Before, a block carried
  conclusions only, so a successor could retry a path its predecessor had already closed, most of
  all when a long hunt handed off mid-item.
- carry-on: hand off past `successor_at_context_tokens` (config; default 250,000, the orchestrator's
  key and default), at the next item boundary, since every reply re-reads the whole conversation. The skill measures this session with
  `get_usage` and writes its context size and the week's "all models" use and reset in the
  block's new measured line; the script validates the key and prints the value in use. A ready
  review round whose item's target release moved is named with both targets and offered for holding
  or retiring; the skill never retires a round itself. Before, a session could run to 500,000
  tokens or more with nothing suggesting a handoff, and a round could sit ready for an item already
  moved to a later release.
- carry-on: the RUNNING list finds a test run whose launcher option takes a value before the
  program: `python3 -W ignore -m pytest`, `uv run --with coverage pytest`,
  `node --require ts-node/register …/jest.js`. Before, the option's value was taken for the program
  and the run was missed (review finding 4, rechecked 11/23/2026).
- carry-on: check (c) says how a new file counts as saved: the recipe's two counts match, or it sits
  under a folder the "left out" line names.

- Step 3's saved copy no longer drops new files silently. The untracked list now comes from
  `session_inventory.py --untracked-list`, which filters with the project's `untracked_noise_regex`
  (the same pattern as the report) and prints a "left out" line naming each skipped folder; `--keep`
  saves a skipped folder. Before, a filter written into SKILL.md left out every new file under
  `.claude/`, `build/` or `dist/`, and the count check passed because both counts used the filtered
  list (reproduced: a new `.claude/commands/` file was missing from the tarball, counts 2 = 2).
- A mistake in an optional config section (`ledgers.verifier` and `gate` without `dir`, a
  `value_regex` with no capture group, a command given as a string, an invalid regex) is reported as
  a bad config, exit 2. Before, the first two crashed with a traceback partway through the run.
- The RUNNING list finds test runs started through a launcher: `python3 -m pytest`,
  `python3 -m unittest`, `npx jest`, `uv run pytest`. Before, only the command's first word was
  checked. `unittest` is in the default list.
- First tests: `tests/test_session_inventory.py`, 27 tests on throwaway git repositories.
- Step 4's transcript finder now searches for the header as a transcript stores it (JSON-escaped,
  `\"` for each quote, non-ASCII kept). The raw header, which contains the session name in quotes,
  never matched, so every handoff would have left the transcript line out. Retested with a header
  holding quotes and `·`: one match, the writing session; the raw form matched none.
- The archive "Still in use" check now has a snippet that counts only what a person wrote after the
  handoff. Tool results, loaded skill text and app notices are also logged as user records (153 of
  187 in one transcript) and would have marked every candidate Hold.
- Step 0 no longer says step 7 might offer to archive the handing-off session; it never does.
- README: the `status_format: "collabo"` option is described as a parser for one private, unpublished
  review tool, to be left unset. Before, it read as an option any reader could use.
- New "Where it runs" section: which steps need the desktop app's session tools (starting the next
  session from a card, detaching it, marking the old session, archiving, transcript search) and what
  happens elsewhere. A missing desktop-only tool skips its step; it never stops a handoff. The
  archive section and its step 7 choice are marked desktop app only.
- The sample archive offer uses "MyApp 12c" and "MyApp 12b" instead of one real project's sessions.
- A handed-off session is no longer offered for archiving at its own handoff. It stays open through
  the next two handoffs and is offered at the third, by title; only the user's words naming it archive
  it. Before, step 7 offered "archive this session" at once, which is when the least is known about
  what the next session will need from it, and in the desktop app it also archived the next session
  whenever that one was idle.
- Each archive offer shows a verdict measured during the handoff, Safe or Hold, with its reasons:
  uncommitted work nothing carries, use after its handoff, unanswered questions, sessions still
  attached. Hold sessions get no archive button; the user can still name one to archive it. A closing
  note says that archiving can be undone and transcripts stay searchable, but not forever.
- At handoff, the next session is detached once started, so it is not archived with the old one and
  no longer wakes it; the old session's title is marked "handed off → <next>".
- A session running in an app-made worktree never starts the next session in that worktree.
- The continuation block gains "Made or found this session" (full paths), an optional kept-passages
  file for prose, accepted decisions or evidence that exist only in the conversation, and the
  session's transcript path, found by searching for the block's own header line.
- New section, "Getting something back from an earlier session": continuation blocks, then the
  session itself if open, then its transcript, then a search across sessions (archived ones
  included), and restoring a session only to continue it.
- What archiving does is now stated, from the desktop app's tool descriptions, in the new "When a
  handed-off session is archived" section, replacing step 7's "not measured" note.
- The handoff now ends by offering to start the next session (step 6, and the first option of
  step 7's question), with a brief written from the continuation block. Before, step 6 said "If the
  user wants it now, offer it", which gave no trigger, so handoffs ended without one.
- New step 8: after the handoff, the old session stands down. It answers, relays and runs the closing
  actions the user names, but it no longer edits, even when the next session's turns wake it. Taking
  the work back needs the user's words and a one-line block in the continuation file saying the
  handoff was taken back.
- Step 7 now asks about committing the session's own uncommitted work first. Step 3 marks those rows
  `uncommitted`: a saved copy protects them but does not commit them.
- Step 6 says how to start the next session: fresh, and either in this checkout or with the saved
  copy named in its brief, so it is never started where it cannot see uncommitted work.
- Step 5: a lint error the handoff block caused, if it cannot be fixed, blocks steps 6 and 7.
- Step 0: the user may choose to hand off around a long run whose result lands in a file; the run is
  carried as `in flight`. Subagents and workflows still have to finish first.

## 0.1.0 (11/12/2026)

First version. `session_inventory.py` (read-only inventory of open work, configured per project by
`.carry-on.json`) and the `carry-on` skill (refuse mid-motion, measure, attribute, check each item is
carried, prepend a continuation block, lint, name the next session, ask before closing anything).
