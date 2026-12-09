# Build slots, the gate and the abort

Read when a side session reports a slot exit (75, 76, 77) or the user asks how builds are held
(SKILL.md step 3). The coordinator never builds; side sessions run every build through
`scripts/build_slot.py` as their brief says.

- **Build slots on the machine.** The brief makes every build or test run go through
  `scripts/build_slot.py` beside this file, with `max_concurrent_builds` slots (default 1) in
  `lock_dir` (default `~/.claude/orchestrator-locks`, shared by every project on the machine, since
  builds compete for the same CPU and memory). Sessions edit and read in parallel; only builds take
  turns, in the order they asked (`build_slot.py status` lists the line). Slots are kernel locks: a crashed holder never leaves one stuck, and a build whose
  wrapper was killed still holds its slot until the build itself ends. Side sessions start the
  slot command in the background (it can outlast a foreground command's time limit) and pass
  `--config`, so the gate needs no quoting; a broken gate exits 77 at once.
- **Kinds.** Each run names its kind (`--kind macos-test`, `ios-build`; the brief asks for it), and
  at most one run of a kind holds a slot at once, however many slots there are. With more than one
  slot, two test runs on one platform would otherwise run together (run 6, W-3). A waiting run of a
  busy kind keeps its place in the line and says which run holds the kind; `status` shows each
  slot's kind. A run with no kind is never held back by one.
- **An enforced gate.** With `builds.gate_command` set, the slot script runs it after taking a slot
  and frees the slot and waits until it passes, so no build starts on a machine under memory
  pressure, with a busy CPU, a nearly full disk, or a build already running outside the slots (the
  user's own, another session's). `<skill dir>/scripts/machine_gate.py check` is a ready gate (config.md shows a filled-in one); the config
  passes the limits. Without a gate command the brief's prose checks are all there is: say so in
  step 0.
- **A build that stops itself under critical memory pressure** (opt-in: `builds.abort_at_pressure_level`,
  e.g. 4; 0 or missing turns it off). The slot script watches pressure while its own build runs;
  if it stays at or above that level for `abort_after_seconds` (default 60), it stops that build
  (polite signal, then a forced one after `abort_grace_seconds`, default 30), frees the slot and
  exits 76. It signals only the build it started. This is the one way a build ends early, and
  this session still never ends a process itself.
