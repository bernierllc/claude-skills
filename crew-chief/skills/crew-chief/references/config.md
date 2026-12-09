# The project config

One JSON file per project, `.claude/crew-chief.json` (or `.crew-chief.json`), found by walking
up from the working directory, never above the home folder, and outside it never above the project's
git root (a worktree's is its main checkout's) (`scripts/find_config.py`). The config decides commands the
coordinator runs, so it uses only a file that is not a link and that you own, in folders up to the
project that are yours alone, with no one else able to write any of them; any other is skipped and named. In each folder the
earlier names still count, after the current ones: `.claude/session-herder.json` and `.session-herder.json`
(used briefly on 12/06/2026), then `.claude/orchestrator.json` and `.orchestrator.json` (until 1.0.1). The slot lock folder keeps its old default, `~/.claude/orchestrator-locks`, so runs under any of
the names share the same slots. `config.example.json` beside SKILL.md is a filled-in example. Keys
starting with `_` are comments and are ignored.

**Null or missing.** A field marked *optional* below may be null or left out; the step that uses it
then does what the last column says, and the coordinator names every skipped step in step 0's
restatement. A *required* field that is missing stops the run at setup, with a line naming it.

**Paths** may start with `~`. **Placeholders** are filled in by the coordinator before a command
runs or a path is used:

| Placeholder | Becomes | Used in |
|---|---|---|
| `{date}` | Today, `YYYY-MM-DD` | `morning_file`, `ledgers.backup_pattern` |
| `{session}` | This (coordinating) session's short name | `morning_file` |
| `{number}`, `{letter}` | The next session's number and letter | `session_title_pattern` |
| `{project}` | The config's `project` | `coordinator_title_pattern` |
| `{n}` | The coordinator's number: one more than the highest in use | `coordinator_title_pattern` |
| `{ledger}` | The ledger file being backed up or verified | `ledgers.backup_pattern`, `ledgers.verifier` |
| `{slug}` | A short word naming the change, e.g. the row id | `ledgers.backup_pattern` |
| `{handoff}` | The handoff path from a READY note | `review.fingerprint_command`, `review.standing_authorize_command`, `review.reply_command` |
| `{fingerprint}` | The fingerprint line recomputed just before the send | `review.standing_authorize_command` |

**Not in this file: messages between sessions.** Side sessions report through Claude Code's own
`crossSessionInbound` setting, not through this config. A coordinator that skips permission prompts
has messages from prompting side sessions held, and the desktop app drops a held message after five
minutes; the README's Install section says how to set it to `"accept"`.

## Fields

Types: *string*, *number*, *list of strings*, *argv* (a list of strings run without a shell: the
first is the program, so a single string would be run as one program name), *shell string* (one
string run by a shell, quoting and all). A default applies when the field is missing or null.

| Field | Type | Required? | Default | Used in | What it is | If null or missing |
|---|---|---|---|---|---|---|
| `project` | string | required | none | everywhere | The project's name, used in reports | Stop |
| `git_root` | string (path) | required | none | step 1 | The repository root | Stop |
| `main_branch`, `remote` | string | required | none | step 1 | Where the base commit is measured (`git ls-remote <remote> <main_branch>`) | Stop |
| `user_name` | string | optional | "you" | morning file, questions | How to address the user | Default |
| `reviewer_names` | list of strings | optional | [] | step 7 | Names used for reviewer sends | Sends listed without a name |
| `session_title_pattern` | string | required | none | step 3 | Side-session titles, e.g. `MyApp {number}{letter}`. The next title: read every live and archived title with `list_sessions`, take the highest number and letter, and count up one letter (after z, number plus one and back to a). A side session's short name is its title's filled-in part | Stop |
| `coordinator_title_pattern` | string | optional | `"{project} Crew-Chief R{n}"` | steps 0, 0a, 8 | The coordinating session's own title; side sessions keep `session_title_pattern`. `{n}` is one more than the highest number in any title that fits the pattern: every live and archived title from `list_sessions`, plus this session's own. Compare numbers, not text (R10 comes after R9); with none in use, 1. Every coordinator takes the next number, so a successor (hand-off) coordinator follows its predecessor: R7, then R8. The skill calls itself Crew Chief; this pattern decides only the titles, so a project spells its role word as it likes. Titles already given, and file names and paths, are never renamed | Default |
| `notes_dir` | string | required | none | steps 2, 3, 4a, 5 | Where READY notes go: an absolute path, or `"app"` for the shared notes folder the desktop app gives this group of sessions (its path appears in this session's instructions; read it from there, and if it is not given, use an absolute path instead). Either way, the full path goes into the run-state file at step 0a and into every brief, so a successor coordinator never has to work it out | Stop |
| `morning_file` | string (path) | required in away mode | none | step 7 | The away-mode decision file | Away mode refuses to start |
| `standing_permissions_source` | string (path) | required in away mode | none | steps 0, 8 | The user's written permission to start the approved rows and successors while away, and any standing landing approval (step 7) with its verbatim words | Away mode refuses to start; in present mode each start or successor is a question |
| `carry_on_config` | string (path) | optional | none | steps 8, end | carry-on's config, for still points and this session's own handoff | Hand off by hand, said in the report |
| `cards_while_side_sessions_run` | string | optional | `"start_or_send"` | present mode | `"start_or_send"`: while a side session runs, only a start or a send is a card, other questions go in text, so no open card holds a READY note or a timer check. `"always"`: every question is a card, and READY notes and timer checks wait while one is open (SKILL.md, "While side sessions run, a card stops the run") | Default |
| `fast_forward_main_checkout` | true/false | optional | false | step 6 | After each landing, fast-forward the project's main checkout (`git merge --ff-only`) when it has no commit the remote lacks and no uncommitted change to a file the landing touched. Off: each landing line only says how far behind it is | Off |
| `hooks_expected` | string | optional | none | steps 0, 0a | Text a project hook prints at session start (in a hook note this session can see). Present: "project hooks: active"; absent: "not loaded". A project whose `.claude/` folder sits below the git root loses its hooks in worktree sessions (the app reads settings from the worktree's top), so a coordinator and side sessions started in worktrees run without them; fix that in the project (a settings file at the git root) or accept it | Step 0 says "project hooks: unknown" |
| `test_patterns` | object: `definition` and `skip`, each a list of regular expressions | optional | Swift (`@Test`, `func test…`, `XCTSkip`, `.disabled`), Python (`def test…`, `pytest.mark.skip`, `unittest.skip`) and JavaScript (`it(`, `test(`, `.skip(`, `xit(`) | step 5 | What `measure_ready.py check` reads as a test definition and as a skip marker, to WARN when a row removes one or adds the other. Either key replaces its default list | The defaults |
| `likelihood_levels` | list of strings | optional | Probable, Likely, Unlikely, Rare, Improbable, uncertain, n/a | brief, step 5, step 7 | The words a likelihood may use; set it only when the user's own scale differs from `references/likelihood.md` | The default scale |
| `models.build`, `models.design` | string | optional | none | step 2 | Models used only when the user has no model-routing rule | Ask (away mode: do not start the row) |
| `successor_after_takeover_tokens` | number | optional | 250000 | brief, step 8 | Work, in tokens, a side session may do after its takeover baseline (its first `get_usage` reading after the brief's opening reads, before its first change). Past baseline + this, the next round goes to a successor, and the side session writes its READY note at the next still point instead of starting a new phase | Default |
| `successor_hard_ceiling_tokens` | number | optional | 650000 | brief, step 8 | Absolute context size at which a side session stops mid-row with a "handoff: context" note. It wins when it comes before baseline + `successor_after_takeover_tokens`. Must be above that figure | Default |
| `coordinator_successor_after_takeover_tokens` | number | optional | 500000 | step 8 | The same figure for the coordinator, counted from the baseline it records in its run-state file. Never falls back to `successor_after_takeover_tokens`. Not tuned yet (12/01/2026): a coordinator at 400k pays about 2.5 times per wake what one at 160k pays, so a lower figure may save usage when wakes are frequent; measure wakes per hour with the side sessions' chained test jobs in place before changing it | Default |
| `coordinator_successor_hard_ceiling_tokens` | number | optional | 850000 | step 8 | Absolute context size at which the coordinator starts nothing new and hands off at the next still point. It does not keep the session clear of auto-compaction, which the app has done far below the window (step 8). Never falls back to `successor_hard_ceiling_tokens` | Default |
| `checkpoint_from_tokens` | number | optional | 200000 | brief, step 8 | Absolute context size from which a side session keeps its checkpoint file current before each step, and the coordinator brings its run-state file up to date before each step, so an auto-compaction loses at most the step in progress. Set it below the lowest compaction the app has shown | Default |
| `carry_summary_max_lines` | number | optional | 40 | step 8 | Most lines in a carry-forward file's "Takeover summary" section, which a successor reads instead of the whole file (`measure_ready.py carry`) | Default |
| `standby_successor` | true/false | optional | true | step 0, step 8 | Offer, on the "Before you leave" card, to start a row's next successor before the user leaves, waiting idle for a `go:` message, so an overnight READY note does not wait for a click | Not offered |
| `test_scope` | string | optional | none | brief, step 3 | The project's rule for how much to test per chunk and per round, copied into each brief's "Test scope" line word for word; `measure_ready.py brief --config` fails a brief without it | The project's own rule, quoted by the coordinator; not checked |
| `brief_rules` | list of `{name, forbid, rule}` | optional | [] | brief, step 3 | Wording a brief must not contain: `forbid` is a regular expression (case ignored), `rule` the standing rule it would break. `measure_ready.py brief --config` fails a brief that matches one | Not checked |
| `successor_at_context_tokens` | number | deprecated | none | step 0 | The absolute trigger before 11/25/2026. Still read, as `successor_after_takeover_tokens`, when that key is absent (now counted from the baseline); step 0 says so. Ignored when the new key is set | Nothing |
| `successor_at_context_pct` | number | retired | none | step 0 | Replaced by token fields on 11/22/2026. Ignored if present; step 0 says so | Nothing |
| `builds.max_parallel_builders` | number | optional | 3 | step 3 | Build rows running at once, inside `limits.max_running_sessions` | Default |
| `builds.max_concurrent_builds` | number | optional | 1 | step 3, slot | Build slots on the machine. With a gate that refuses while any build process runs (`--no-process xcodebuild`), more than 1 has no effect: the gate holds every second build. Runs of one kind (`--kind`, e.g. `macos-test`) never hold two slots at once | Default |
| `builds.lock_dir` | string (path, local disk) | optional | `~/.claude/orchestrator-locks` | slot | Folder of slot lock files, shared by every project on the machine | Default |
| `builds.lock_wait_minutes` | number | optional | 60 | slot | How long a build waits for a slot and a passing gate | Default |
| `builds.gate_command` | shell string | optional | none | slot | Must exit 0 before a build starts; exit 2, 126 or 127 means the gate itself is broken (slot exits 77). `scripts/machine_gate.py check ...` is a ready gate | Only the brief's prose checks (`build_gate`); said in step 0 |
| `builds.watch_disks` | list of strings (paths) | optional | [] | step 4a | Disks the load watch reads | No disk watch |
| `builds.abort_at_pressure_level` | number | optional | 0 (off) | slot | Memory-pressure level that stops a running build (macOS: 4 = critical) | Off |
| `builds.abort_after_seconds`, `builds.abort_grace_seconds` | number | optional | 60, 30 | slot | How long pressure must hold before the stop, and the wait between the polite and the forced stop | Defaults |
| `builds.overrun_factor` | number | optional | 3 | slot, steps 4, 4a | A run given `--expect-minutes` is stopped at this many times its estimate (exit 78, "timed out"), and a held slot past it is a suspected hang at every timer firing and wake. Added 12/02/2026 after a negative control estimated at 5 to 7 minutes held the slot for 62 minutes | Default |
| `limits.check_interval_minutes` | number | optional | 30 | step 4a | Timer between stall and load checks. When every running side session has said how long its current step takes, the timer waits that long plus 5 minutes instead, never longer than `limits.stall_minutes` | Default |
| `limits.stall_minutes` | number | optional | 60 | step 4a | No activity for this long means hung | Default |
| `limits.max_attempts_per_row` | number | optional | 2 | step 4a | Sessions per row, the first included | Default |
| `limits.max_corrected_notes` | number | optional | 2 | steps 4a, 5 | Corrections a READY note may get | Default |
| `limits.max_sessions_per_run` | number | optional | 16 | step 4a | Side sessions per run, successors included; archiving never lowers the count. Reaching it stops starts and asks the user whether to continue, and to what new limit, saying why it was reached. Raised from 8 on 11/30/2026: every raise in two days was for planned successors on one chunked row. The "Before you leave" card offers the room left under it as the away budget's default number | Default |
| `limits.max_successors_without_landing` | number | optional | 3 | step 4a | Successors on one row since its last landing (a context hand-off counts; a landing resets it). Reaching it stops starts and asks, naming the row and its last landing: the limit that catches a row that loops | Default |
| `limits.max_running_sessions` | number | optional | 3 | steps 3, 4a | Side sessions working at once, of every kind (build, design, read-only, successors); the rest queue | Default |
| `limits.max_rows_per_batch` | number | optional | 3 | steps 2, 3 | Most small ordinary rows one side session may work in turn (step 2.6); 1 turns batching off | Default |
| `limits.max_run_hours` | number | optional | 10 | step 4a | Run length before new starts stop; reaching it asks the user whether to continue, and to what new limit. The "Before you leave" card offers the hours left under it as the away budget's default time | Default |
| `limits.pace_margin_pct` | number | optional | 10 | step 4a | Points by which the week's plan usage may run ahead of the week's elapsed share before new starts pause | Default |
| `limits.stop_starting_at_plan_pct` | number | optional | 90 | step 4a | Plan usage that stops new starts (the backstop behind the pace check) | Default |
| `limits.stop_at_pressure_level` | number | optional | 4 | step 4a | Memory pressure that pauses new rows | Default |
| `limits.max_booted_simulators` | number | optional | 2 | step 4a | Booted simulators before owners are asked to shut theirs | Default |
| `ledgers.dir` | string (path) | optional | none | steps 0, 1, 6 | Folder holding the ledgers | No ledger: rows only from the user; step 6.1 records nothing (the morning file carries the text) |
| `ledgers.files` | list of strings | optional | [] | steps 0, 1, 6 | Ledger file names in `ledgers.dir` the run reads and writes | As above |
| `ledgers.backup_pattern` | string | required with ledgers | none | step 6.1 | Backup name before any ledger edit (`{ledger}`, `{date}`, `{slug}`) | Stop before the first ledger write |
| `ledgers.verifier` | argv | optional | none | steps 1, 6.1 | Checks a ledger (`{ledger}`) and prints JSON | Skip the gate reading and the after-write check; say so |
| `ledgers.status_cell_budget` | object `{soft, hard}` of numbers | optional | none | step 6.1 | Character limits for a status cell | No length check; say so |
| `ledgers.release_blocking_marker` | string | optional | none | steps 0, 6.1 | Text marking a release-blocking row, e.g. `🚢 THIS` | No row treated as release-blocking |
| `review.skill` | string | optional | none | brief, steps 5, 6.2, 7 | The review skill side sessions prepare rounds with | No review rounds: no fingerprint, no review log, no sends |
| `review.status_command` | argv | optional | none | step 1 | Prints the review state | Skip that reading |
| `review.fingerprint_command` | argv | optional | none | step 5 | Prints a handoff's fingerprint (`{handoff}`) as its last line | Fingerprint check skipped, said in the record |
| `review.edit_command` | argv | optional | none | step 6.2 | The review skill's own tool for editing its log | Step 6.2 skipped; never hand-edit instead |
| `review.standing_authorize_command` | argv | optional | none | step 7 | The review skill's own standing-send authorization (`{handoff}`, `{fingerprint}`); it refuses unless the review skill holds a standing approval covering that round | No standing sends: every send is a card |
| `review.reply_command` | argv | optional | none | step 7 | The review skill's own tool for recording a reviewer's reply after a send (`{handoff}`) | The reply is not recorded; each send's report says so |
| `review.status_file` | string (path) | optional | none | step 2 | The review log, checked for a live entry on the row | Ownership uses sessions and ledger only |
| `board.url` | string | optional | none | step 6.3 | The status board | Board refresh skipped |
| `board.build_command` | argv | optional | none | step 6.3 | Rebuilds the board's data | Board refresh skipped |
| `board.upload` | string (plain words) | optional | none | step 6.3 | Upload steps the coordinator follows by hand | Board refresh skipped |
| `build_gate` | list of strings (plain words) | optional | [] | brief | Gate checks written out, used only when `builds.gate_command` is missing | No gate at all; said in step 0 |
| `processes` | list of strings | optional | [] | steps 4a, 5 | Exact process names to look for when re-measuring | Stray-process reading skipped |
| `single_writer_files` | list of strings (repo-relative paths or globs) | optional | [] | steps 2, 4a, 5 | Files every row edits, shared only by mechanical merge; `measure_ready.py overlap` reports two rows changing one as INFO, not FAIL | None |
| `worktree_setup` | list of strings (plain words) | optional | [] | brief | Steps a fresh worktree needs before it can build | None |
| `project_rules` | list of strings | optional | [] | setup, brief | Rules the coordinator and every side session follow | None |

## A filled-in gate

`builds.gate_command` is one shell string, so paths with spaces need their own quotes inside it.
Use the skill's absolute installed path. A macOS example (memory pressure normal, CPU at least
15% idle, no other xcodebuild, at least 15 GB free on the system disk, under 90% used on a build
disk):

```json
"gate_command": "python3 -I \"/path/to/skills/crew-chief/scripts/machine_gate.py\" check --max-pressure-level 1 --min-cpu-idle 15 --no-process xcodebuild --disk \"/:15G\" --disk \"/Volumes/Build Disk:90\""
```

Side sessions never type this string: they pass `--config` to `build_slot.py`, which reads it.
