#!/usr/bin/env python3
"""Run the coordinator's timer checks in one command and print a short summary (SKILL.md step 4a).

  timer_check.py --quick [--config CONFIG] [--pid-file FILE] [--expect-head COMMIT] [--skill-dir DIR]
  timer_check.py --run-state FILE --config CONFIG [--session ID ...] [--card TASK_ID ...]
                 [--row LABEL WORKTREE [OWNED ...] ...] [--stack A,B ...] [--ignore GLOB ...]
                 [--pid-file FILE] [--expect-head COMMIT] [--skill-dir DIR] [--verbose]

Every timer firing used to run about eight separate checks, and each one's output stayed in the
coordinator's conversation, re-read on every later reply (12/01/2026). This runs them together and
prints one line per area, so a firing adds five lines:

  run-state  measure_ready.py run-state: every started session and proposed card is in the file
  files      measure_ready.py overlap: no row changed a file outside its list, none shared
  machine    machine_gate.py report: memory pressure against limits.stop_at_pressure_level, each
             builds.watch_disks entry's use, booted simulators against limits.max_booted_simulators
  builds     build_slot.py status: slots held and requests waiting; FAIL when a slot has been held
             longer than builds.overrun_factor (default 3) times the estimate its side session gave
             (--expect-minutes), with the hold, the estimate, the run's CPU time and its log's last
             write: a suspected hang to inspect now, not at the next stall reading
  timer      the timer's pid file is alive (kill -0), or, with --fired, that the timer has ended as
             it should when it fires, and the skill bundle's commit equals the one
             the run-state file recorded (--expect-head), with no uncommitted change in the skill
             folder. A moved bundle is the user's to hear about at once (SKILL.md step 3)

A timer writes its pid as the file's first line and, as its last act, appends a line "fired"
(SKILL.md, "Check the timer at the start of every turn"). An ended timer whose file has that line
ended by design and reads PASS; one without it was stopped (an app restart) and reads "timer GONE".
--fired says the same for a timer started without the "fired" line: a timer that has just fired
has exited by design, and without either its pid reads as "timer GONE" and sends you down the
lost-timer path (R4-1, 12/01/2026: two firings in one run read that way; release review finding 6,
12/03/2026: the turn-start --quick check on the firing turn itself still did).

Each line starts PASS, FAIL or INFO (nothing to measure). --verbose also prints each check's own
output. --quick prints the timer line, the routine-wake check (SKILL.md step 4); with --config it
also prints the builds line, so every wake compares each held slot with its estimate. *Why:* on
12/02/2026 a negative control estimated at 5 to 7 minutes held the slot for 62 minutes, and a timer
firing that saw it held for 44 minutes did not flag it (run 4, proposal 2).
The stall check (list_sessions) and the context reading (get_usage) are app tools, not shell
commands, so the coordinator runs them beside this.

Exit 1 when any line is FAIL, else 0. Nothing here writes anything.
"""
import argparse
import json
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
PY = sys.executable
LINES = []


def line(kind, area, detail):
    LINES.append(kind)
    print(f"{kind:4} {area}: {detail}")


def run(args, timeout=120):
    try:
        r = subprocess.run(args, capture_output=True, text=True, timeout=timeout)
        return r.returncode, r.stdout, r.stderr
    except (OSError, subprocess.TimeoutExpired) as e:
        return None, "", str(e)


def script(name, *args):
    return run([PY, "-I", os.path.join(HERE, name), *args])


def timer_and_bundle(a):
    parts, failed = [], False
    if a.pid_file:
        lines = []
        try:
            with open(a.pid_file) as f:
                lines = [x.strip() for x in f.read().splitlines() if x.strip()]
            pid = int(lines[0])
            os.kill(pid, 0)
            if a.fired:
                parts.append(f"timer still running (pid {pid}) though it fired: stop it, then start "
                             "the next one")
            else:
                parts.append(f"timer alive (pid {pid})")
        except (OSError, ValueError, IndexError):
            if a.fired or "fired" in lines[1:]:
                # The timer's own last act writes "fired", so an ended timer that wrote it ended by
                # design, on this turn or any later one (release review finding 6, 12/03/2026: the
                # turn-start --quick check on a firing turn read the timer as lost).
                parts.append("timer fired and ended, as it should: start the next one")
            else:
                failed = True
                parts.append(f"timer GONE ({a.pid_file}): write \"timer lost\" and start a new one")
    else:
        parts.append("timer not checked (no --pid-file)")
    skill = a.skill_dir or os.path.dirname(HERE)
    code, out, err = run(["git", "--no-optional-locks", "-C", skill, "rev-parse", "--short", "HEAD"])
    head = out.strip() if code == 0 else None
    if head is None:
        parts.append("bundle unmeasured (the skill folder is not a git checkout)")
    else:
        _, dirty, _ = run(["git", "--no-optional-locks", "-C", skill, "status", "--porcelain", "--", "."])
        want = (a.expect_head or "").strip()
        if not want:
            parts.append(f"bundle {head} (no recorded commit to compare)")
        elif head.startswith(want) or want.startswith(head):
            parts.append(f"bundle {head}, as recorded")
        else:
            failed = True
            parts.append(f"bundle MOVED {want} -> {head}: tell the user, record it, check running briefs")
        if dirty.strip():
            failed = True
            parts.append("uncommitted changes in the skill folder: tell the user")
    line("FAIL" if failed else "PASS", "timer", "; ".join(parts))


def run_state(a):
    if not (a.session or a.card):
        line("INFO", "run-state", "no --session or --card given")
        return
    args = ["run-state", a.run_state]
    for s in a.session:
        args += ["--session", s]
    for c in a.card:
        args += ["--card", c]
    code, out, err = script("measure_ready.py", *args)
    verbose(a, out + err)
    fails = [l.split(":", 1)[1].strip() for l in out.splitlines() if l.startswith("FAIL")]
    if code == 0:
        line("PASS", "run-state", f"{len(a.session)} sessions and {len(a.card)} cards named")
    else:
        line("FAIL", "run-state", ("; ".join(fails) or (err or out).strip()[:200]) + ": add the missing lines now")


def files(a):
    if not a.row:
        line("INFO", "files", "no running rows given")
        return
    args = ["overlap", "--config", a.config]
    for r in a.row:
        args += ["--row", *r]
    for s in a.stack:
        args += ["--stack", s]
    for g in a.ignore:
        args += ["--ignore", g]
    code, out, err = script("measure_ready.py", *args)
    verbose(a, out + err)
    fails = [l[5:].strip() for l in out.splitlines() if l.startswith("FAIL")]
    if code == 0:
        line("PASS", "files", f"{len(a.row)} rows inside their files, none shared")
    elif code == 3:
        line("INFO", "files", "nothing measured")
    else:
        line("FAIL", "files", "; ".join(fails)[:400] or (err or out).strip()[:200])


def machine(a, cfg):
    limits = cfg.get("limits") or {}
    disks = (cfg.get("builds") or {}).get("watch_disks") or []
    canned = os.environ.get("TIMER_CHECK_MACHINE_JSON")  # tests only: a report to read instead
    if canned:
        with open(canned) as f:
            out = f.read()
        code = 0
    else:
        args = ["report"]
        for d in disks:
            args += ["--disk", os.path.expanduser(d)]
        code, out, err = script("machine_gate.py", *args)
    verbose(a, out)
    try:
        rep = json.loads(out) if code == 0 else None
    except ValueError:
        rep = None
    if rep is None:
        line("INFO", "machine", "machine_gate report failed; read it by hand")
        return
    problems, parts = [], []
    lvl, stop = rep.get("memory_pressure_level"), limits.get("stop_at_pressure_level", 4)
    if lvl is None:
        parts.append("pressure unmeasured")
    elif lvl >= stop:
        problems.append(f"memory pressure {lvl} (stop at {stop}): start no new rows")
    else:
        parts.append(f"pressure {lvl}")
    for d, pct in (rep.get("disk_used_pct") or {}).items():
        parts.append(f"{d} {pct}% used" if pct is not None else f"{d} unmeasured")
    sims, cap = rep.get("booted_simulator_count"), limits.get("max_booted_simulators", 2)
    if sims is None:
        parts.append("simulators unmeasured")
    elif sims > cap:
        problems.append(f"{sims} simulators booted (cap {cap}): ask their owners to shut them down")
    else:
        parts.append(f"{sims} of {cap} simulators")
    line("FAIL" if problems else "PASS", "machine", "; ".join(problems + parts))


def builds(a):
    code, out, err = script("build_slot.py", "status", "--json", "--config", a.config)
    verbose(a, out + err)
    try:
        rep = json.loads(out) if code == 0 else None
    except ValueError:
        rep = None
    if rep is None:
        line("INFO", "builds", f"build_slot status failed: {(err or out).strip()[:160]}")
        return
    factor = rep.get("overrun_factor") or 3
    held, over = [], []
    for r in rep.get("slots") or []:
        if r.get("state") == "free":
            continue
        text = f"{r['slot']} {r.get('label') or '-'}"
        if r.get("held_min") is not None:
            text += f" {r['held_min']:g} min"
            if r.get("expect_min"):
                text += f" of {r['expect_min']:g} expected"
        if r.get("state") == "orphan":
            text += " (orphaned build)"
        held.append(text)
        if r.get("over"):
            detail = [f"{r['slot']} {r.get('label') or '-'} held {r['held_min']:g} min, over "
                      f"{factor:g} x its {r['expect_min']:g}-min estimate"]
            detail.append(f"cpu {r['cpu_s']:g} s" if r.get("cpu_s") is not None else "cpu unmeasured")
            if r.get("log"):
                q = r.get("log_quiet_min")
                detail.append(f"log last written {q:g} min ago" if q is not None else "log unreadable")
            detail.append(f"pid {r.get('pid')}, group {r.get('pgid')}")
            over.append(", ".join(detail))
    waiting = len(rep.get("waiting") or [])
    if over:
        line("FAIL", "builds", "suspected hang: " + "; ".join(over) + ": inspect it now (process, "
             "CPU, log); ask its side session in one line")
    else:
        line("PASS" if held else "INFO", "builds", (("held: " + ", ".join(held)) if held else
                                                   "no slot held") + f"; {waiting} waiting")


def verbose(a, text):
    if a.verbose and text.strip():
        for l in text.rstrip().splitlines():
            print(f"     | {l}")


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--quick", action="store_true",
                   help="the timer and bundle line, plus the builds line when --config is given")
    p.add_argument("--run-state")
    p.add_argument("--config")
    p.add_argument("--session", action="append", default=[], metavar="ID")
    p.add_argument("--card", action="append", default=[], metavar="TASK_ID")
    p.add_argument("--row", action="append", nargs="+", default=[], metavar="ITEM")
    p.add_argument("--stack", action="append", default=[], metavar="A,B")
    p.add_argument("--ignore", action="append", default=[], metavar="GLOB")
    p.add_argument("--pid-file")
    p.add_argument("--fired", action="store_true",
                   help="the timer woke this turn: its process has ended by design, not been lost")
    p.add_argument("--expect-head", help="the bundle commit the run-state file records")
    p.add_argument("--skill-dir", help="default: the folder this script belongs to")
    p.add_argument("--verbose", action="store_true")
    a = p.parse_args()
    if a.quick:
        timer_and_bundle(a)
        if a.config:
            builds(a)
        return 1 if "FAIL" in LINES else 0
    if not (a.run_state and a.config):
        p.error("--run-state and --config are needed unless --quick")
    with open(os.path.expanduser(a.config), encoding="utf-8") as f:
        cfg = json.load(f)
    run_state(a)
    files(a)
    machine(a, cfg)
    builds(a)
    timer_and_bundle(a)
    return 1 if "FAIL" in LINES else 0


if __name__ == "__main__":
    sys.exit(main())
