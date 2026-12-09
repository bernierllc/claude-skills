#!/usr/bin/env python3
"""Run one build or test command inside a shared build slot, so parallel side sessions take turns.

  build_slot.py run [--config CFG] [--lock-dir DIR] [--slots N] [--wait-minutes M] [--label TEXT] [--kind K]
                    [--expect-minutes E [--max-minutes M]] [--log FILE]
                    [--gate SHELL_CMD] [--abort-at-pressure-level N [--abort-after-seconds S]
                    [--abort-grace-seconds S]] -- COMMAND [ARG...]
  build_slot.py status [--config CFG] [--lock-dir DIR] [--json]  (slots, then waiters in turn order)
  build_slot.py waits [--config CFG] [--lock-dir DIR] [--last N]

--config reads the Crew Chief config's `builds` block (lock_dir, max_concurrent_builds,
lock_wait_minutes, gate_command, abort_at_pressure_level, abort_after_seconds,
abort_grace_seconds); a flag given on the command line wins over the config. Passing --config is
the way to use a gate command: nothing has to be quoted inline.

Slots. A slot is the file DIR/slot-<i>.lock, held with an exclusive kernel lock (flock) for as long
as this script runs its command. Taking a lock is atomic, and the kernel frees it when this script
exits however it exits, so a crashed holder never leaves a slot stuck. The file also records the
command's process group. If this script is killed but its build keeps running, the next taker gets
the lock, finds that process group still alive, and treats the slot as held until it ends: one
build at a time holds even after a crash. A normal finish clears the record.

Kinds (12/06/2026, run 6's W-3). --kind names what a run is (e.g. macos-test). At most one run of
a kind holds a slot at once, whatever the slot count: a run whose kind another slot already runs
waits as if no slot were free, keeping its place in the line, and says which run holds the kind. The
kind is checked and recorded under DIR/kinds.lock, so two runs cannot both pass at once. A run with
no --kind is never held back by kind. Two runs of different kinds share slots as before.

Turns. Waiters are served in the order they asked. Each run writes a ticket in DIR/queue/ (its
arrival time, pid and label) and holds an exclusive lock on it while it waits. A waiter may take a
free slot only while fewer than N live tickets are older than its own (N = the slot count, so with
one slot only the oldest waiter may take it). A ticket whose lock is free belongs to a waiter that
has exited, however it exited, so it is ignored and removed: a crashed waiter never blocks the line,
and a reused pid cannot hold one open. A waiter keeps its ticket through gate retries, so a failing
gate does not send it to the back, and removes it when its build starts, or on timeout. Waiters
running an older copy of this script write no ticket and can still take a free slot out of turn.
Before 11/29/2026 the first waiter to poll after a release won, and a session that asked first
waited its full lock_wait and got exit 75 while later arrivals built ahead of it.

Gate. With a gate command, the gate runs after a slot is taken. If it fails (memory pressure, busy
CPU, full disk, a build outside the slots), the slot is freed and the gate retried every
GATE_RETRY_SECONDS until it passes or the wait runs out. A gate that exits 2, 126 or 127 is broken,
not failing: the script stops at once with exit 77 and runs nothing.

Abort (off unless --abort-at-pressure-level is set). While the command runs, memory pressure is
read every WATCH_SECONDS. If it stays at or above the level for --abort-after-seconds, the command's
whole process group gets SIGTERM, then SIGKILL after --abort-grace-seconds. Nothing else is ever
signalled. A reading below the level resets the count; an unreadable reading leaves the build
running and is said once, and the watch keeps reading (it says so again when a reading returns).

Time limit (12/02/2026, run 4's proposals 1 and 2). --expect-minutes is the
side session's own estimate for this step; it is stored in the slot, so `status` and
`timer_check.py --quick` can compare the hold with it. --max-minutes is a hard limit: when the
command has run that long, its whole process group gets SIGTERM, then SIGKILL after
--abort-grace-seconds, the slot is freed, and the run exits 78 with the outcome "timed-out", which
is neither a pass nor a fail. Without --max-minutes, an estimate sets the limit at
builds.overrun_factor (default 3) times the estimate; --max-minutes 0 turns the limit off. With
neither flag nothing is limited, as before. --log names the file the command writes, so a reader
can see when it last wrote. *Why:* a negative control estimated at 5 to 7 minutes hung for 62
minutes, and nothing in the slot knew how long it should have taken.

A gate that passes while saying it could not take a reading (machine_gate.py prints
"... unmeasured" on stderr) is reported here as "gate passed without measuring: ..." and kept
in the wait record, so the side session can put it in its READY note.

Exit codes: the command's own code (128+N if signal N ended it); 75 when no slot came free or the
gate never passed in time; 76 when the build was stopped under memory pressure; 77 when the gate
command is broken; 78 when the command passed its time limit and was stopped; 2 for usage or config
errors. Nothing runs on 75, 77 or 2. A command that itself exits 75, 76, 77 or 78 passes that code
through; the "build_slot:" lines on stderr say which happened.

Waits. Every run appends one JSON line to DIR/waits.jsonl: its label, when it asked, how many
waiters were ahead of it then, how long it waited for a slot and how long for the gate, how many gate checks failed and the last reason given,
which slot it took, the outcome (ran, timeout, gate-broken, aborted, timed-out, interrupted), any
reading the gate could not take, the estimate and limit when given, and the build's exit code and
length. A wrapper ended by a signal it can catch
(SIGINT, SIGTERM, SIGHUP) records "interrupted", whether it was waiting or building; a SIGKILL
leaves no record. `waits` prints the last N records (default 20), one per line, with the waiters
ahead at the ask and the slot taken. A record that cannot be written is
reported on stderr and never stops a build.

Test hooks (environment): BUILD_SLOT_POLL_SECONDS (default 10), BUILD_SLOT_GATE_RETRY_SECONDS (30),
BUILD_SLOT_WATCH_SECONDS (15), BUILD_SLOT_PRESSURE_CMD (a shell command printing the level),
BUILD_SLOT_MINUTE_SECONDS (60: the length of one "minute" for --expect-minutes and --max-minutes).
The lock folder must be on a local disk: flock is not reliable on network filesystems.
"""
import argparse
import fcntl
import json
import os
import signal
import subprocess
import sys
import time

WAIT_TIMEOUT = 75
ABORTED = 76
GATE_BROKEN = 77
TIMED_OUT = 78
BROKEN_GATE_CODES = {2, 126, 127}
CAUGHT_SIGNALS = (signal.SIGINT, signal.SIGTERM, signal.SIGHUP)


class Interrupted(Exception):
    def __init__(self, signum):
        super().__init__(signum)
        self.signum = signum
POLL_SECONDS = float(os.environ.get("BUILD_SLOT_POLL_SECONDS", "10"))
GATE_RETRY_SECONDS = float(os.environ.get("BUILD_SLOT_GATE_RETRY_SECONDS", "30"))
WATCH_SECONDS = float(os.environ.get("BUILD_SLOT_WATCH_SECONDS", "15"))
MINUTE = float(os.environ.get("BUILD_SLOT_MINUTE_SECONDS", "60"))

DEFAULTS = {"lock_dir": "~/.claude/orchestrator-locks", "slots": 1, "wait_minutes": 60.0,
            "gate": "", "abort_at_pressure_level": 0, "abort_after_seconds": 60.0,
            "abort_grace_seconds": 30.0, "overrun_factor": 3.0}
CONFIG_KEYS = {"lock_dir": "lock_dir", "slots": "max_concurrent_builds",
               "wait_minutes": "lock_wait_minutes", "gate": "gate_command",
               "abort_at_pressure_level": "abort_at_pressure_level",
               "abort_after_seconds": "abort_after_seconds",
               "abort_grace_seconds": "abort_grace_seconds",
               "overrun_factor": "overrun_factor"}


def say(msg):
    print(f"build_slot: {msg}", file=sys.stderr, flush=True)


def group_alive(pgid):
    try:
        os.killpg(pgid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def read_record(fd):
    try:
        os.lseek(fd, 0, os.SEEK_SET)
        data = os.read(fd, 65536)
        return json.loads(data) if data.strip() else {}
    except (OSError, ValueError):
        return {}


def write_record(fd, record):
    os.ftruncate(fd, 0)
    os.lseek(fd, 0, os.SEEK_SET)
    os.write(fd, json.dumps(record).encode())


def slot_holder(path):
    """The record of a slot held by a live wrapper or by an orphaned build, else None."""
    try:
        fd = os.open(path, os.O_RDWR)
    except OSError:
        return None
    try:
        rec = read_record(fd)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return rec
        pgid = rec.get("pgid")
        return rec if pgid and group_alive(int(pgid)) else None
    finally:
        os.close(fd)


def kind_held_elsewhere(path, kind):
    """The label of another slot's run of this kind, or None."""
    lock_dir = os.path.dirname(path)
    for n in sorted(os.listdir(lock_dir)):
        other = os.path.join(lock_dir, n)
        if n.startswith("slot-") and n.endswith(".lock") and other != path:
            rec = slot_holder(other)
            if rec and rec.get("kind") == kind:
                return rec.get("label") or n[:-5]
    return None


def try_take(path, label, kind=None):
    """Return (an open, locked fd for this slot, None), or (None, why) if it is held (by a live
    wrapper, or by an orphaned build whose wrapper died) or, with a kind, another slot already runs
    that kind. The kind check and the record write happen under DIR/kinds.lock, so two runs of one
    kind cannot both pass it (run 6, W-3: two Mac test runs started 4 seconds apart in two slots)."""
    fd = os.open(path, os.O_RDWR | os.O_CREAT, 0o644)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        os.close(fd)
        return None, "held"
    orphan = read_record(fd).get("pgid")
    if orphan and group_alive(int(orphan)):
        os.close(fd)  # its wrapper died, but its build still runs: the slot is still held
        return None, "held"
    record = {"pid": os.getpid(), "label": label, "started": time.strftime("%Y-%m-%d %H:%M:%S"),
              "started_epoch": time.time()}
    if not kind:
        write_record(fd, record)
        return fd, None
    record["kind"] = kind
    kfd = os.open(os.path.join(os.path.dirname(path), "kinds.lock"), os.O_RDWR | os.O_CREAT, 0o644)
    try:
        fcntl.flock(kfd, fcntl.LOCK_EX)
        other = kind_held_elsewhere(path, kind)
        if other:
            write_record(fd, {})
            os.close(fd)
            return None, f"a {kind} run ({other}) holds another slot"
        write_record(fd, record)
        return fd, None
    finally:
        os.close(kfd)


def queue_dir(lock_dir):
    return os.path.join(lock_dir, "queue")


def enqueue(lock_dir, label, asked):
    """Write and lock this run's ticket. Returns (path, fd). The ticket is locked under a temporary
    name and only then renamed into place, so no reader ever sees it unlocked and removes it."""
    qdir = queue_dir(lock_dir)
    os.makedirs(qdir, exist_ok=True)
    name = f"{time.time_ns():020d}-{os.getpid()}"
    tmp = os.path.join(qdir, name + ".tmp")
    fd = os.open(tmp, os.O_RDWR | os.O_CREAT | os.O_EXCL, 0o644)
    fcntl.flock(fd, fcntl.LOCK_EX)
    os.write(fd, json.dumps({"pid": os.getpid(), "label": label, "asked": asked}).encode())
    path = os.path.join(qdir, name + ".json")
    os.rename(tmp, path)
    return path, fd


def dequeue(ticket):
    if not ticket:
        return
    path, fd = ticket
    try:
        os.remove(path)
    except FileNotFoundError:
        pass
    os.close(fd)


def live_tickets(lock_dir):
    """Live waiters' tickets, oldest first: [(path, record)]. A ticket whose lock can be taken
    belongs to a waiter that has exited; it is removed and left out."""
    qdir = queue_dir(lock_dir)
    try:
        names = sorted(n for n in os.listdir(qdir) if n.endswith(".json"))
    except FileNotFoundError:
        return []
    out = []
    for n in names:
        path = os.path.join(qdir, n)
        try:
            fd = os.open(path, os.O_RDONLY)
        except FileNotFoundError:
            continue
        try:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                out.append((path, read_record(fd)))
                continue
            try:
                os.remove(path)  # its waiter is gone
            except FileNotFoundError:
                pass
        finally:
            os.close(fd)
    return out


def ahead_of(lock_dir, ticket):
    if not ticket:
        return 0
    mine = os.path.basename(ticket[0])
    return sum(1 for path, _ in live_tickets(lock_dir) if os.path.basename(path) < mine)


def acquire(lock_dir, slots, deadline, label, ticket=None, kind=None):
    os.makedirs(lock_dir, exist_ok=True)
    waited_since = time.time()
    said = None
    while True:
        ahead = ahead_of(lock_dir, ticket)
        blocked = None
        if ahead < slots:
            for i in range(1, slots + 1):
                fd, why = try_take(os.path.join(lock_dir, f"slot-{i}.lock"), label, kind)
                if fd is not None:
                    waited = time.time() - waited_since
                    say(f"took slot-{i} after waiting {int(waited)} s")
                    return fd, i, waited
                if why != "held":
                    blocked = why
                    break
        if time.time() >= deadline:
            return None, None, time.time() - waited_since
        left = round(max(deadline - time.time(), 0) / 60, 1)
        line = (f"a slot is free, but {blocked}; waiting up to {left} min" if blocked else
                f"all {slots} slot(s) busy; {ahead} waiter(s) ahead of this one; waiting up to {left} min")
        if (ahead, blocked) != said:
            say(line)
            said = (ahead, blocked)
        time.sleep(POLL_SECONDS)


def release(fd):
    try:
        write_record(fd, {})
    except OSError:
        pass
    os.close(fd)


def run_gate(gate):
    """Return ('pass' | 'fail' | 'broken', the gate's reasons)."""
    try:
        r = subprocess.run(gate, shell=True, capture_output=True, text=True, timeout=120)
    except subprocess.TimeoutExpired:
        say("gate timed out; treating as not passed")
        return "fail", "gate timed out"
    if r.returncode == 0:
        # A pass can still carry readings the gate could not take (finding 27, 11/30/2026):
        # machine_gate.py notes them as "unmeasured" and passes; keep them so they are reported.
        return "pass", "; ".join(line.strip() for line in (r.stdout + r.stderr).splitlines()
                                 if "unmeasured" in line)
    reasons = "; ".join(line.strip() for line in (r.stdout + r.stderr).splitlines() if line.strip())
    if r.returncode in BROKEN_GATE_CODES:
        say(f"gate command is broken (exit {r.returncode}): {reasons or 'no output'}")
        return "broken", reasons
    say(f"gate not passed (exit {r.returncode}): {reasons or 'no reason given'}")
    return "fail", reasons


def log_wait(lock_dir, record):
    """Append one run's wait record to <lock_dir>/waits.jsonl; never fail the build over it."""
    try:
        with open(os.path.join(lock_dir, "waits.jsonl"), "a") as f:
            f.write(json.dumps(record) + "\n")
    except OSError as e:
        say(f"could not record the wait: {e}")


# sysctl lives in /usr/sbin, which a side session's PATH may lack; the bare name raised ENOENT and
# the build ran without the abort watch (11/29/2026, finding 21).
SYSCTL = "/usr/sbin/sysctl" if os.path.exists("/usr/sbin/sysctl") else "sysctl"


def pressure_level():
    cmd = os.environ.get("BUILD_SLOT_PRESSURE_CMD")
    try:
        if cmd:
            s = subprocess.run(cmd, shell=True, capture_output=True, text=True, timeout=10).stdout
        else:
            s = subprocess.run([SYSCTL, "-n", "kern.memorystatus_vm_pressure_level"],
                               capture_output=True, text=True, timeout=10).stdout
        return int(s.strip())
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return None


def stop_group(child, opts, signal_group):
    signal_group(signal.SIGTERM)
    try:
        child.wait(timeout=opts["abort_grace_seconds"])
    except subprocess.TimeoutExpired:
        signal_group(signal.SIGKILL)
        child.wait()


def watch(child, opts, signal_group, limit_s=None):
    """Wait for the command, watching memory pressure (when the abort is on) and the time limit
    (when one is set). Returns (exit code, "aborted" | "timed-out" | None)."""
    high_since = None
    unreadable_said = False
    started = time.time()
    while True:
        try:
            return child.wait(timeout=WATCH_SECONDS), None
        except subprocess.TimeoutExpired:
            pass
        if limit_s is not None and time.time() - started >= limit_s:
            say(f"time limit reached after {round((time.time() - started) / MINUTE, 1)} min "
                f"(limit {round(limit_s / MINUTE, 1)} min); stopping this run (SIGTERM, then SIGKILL "
                f"after {opts['abort_grace_seconds']:g} s)")
            stop_group(child, opts, signal_group)
            say(f"timed out; exit {TIMED_OUT}. This is neither a pass nor a fail: record it as "
                "\"timed out\", and do not rerun it unchanged")
            return TIMED_OUT, "timed-out"
        if not opts["abort_at_pressure_level"]:
            continue
        level = pressure_level()
        if level is None:
            if not unreadable_said:
                say("memory pressure unreadable; the abort watch keeps trying, but cannot stop "
                    "this build while the reading fails")
                unreadable_said = True
            continue
        if unreadable_said:
            say(f"memory pressure readable again (level {level}); the abort watch is on")
            unreadable_said = False
        if level < opts["abort_at_pressure_level"]:
            if high_since is not None:
                say(f"memory pressure back to {level}; carrying on")
            high_since = None
            continue
        now = time.time()
        if high_since is None:
            high_since = now
            say(f"memory pressure at {level}; stopping the build if it lasts {opts['abort_after_seconds']:g} s")
            continue
        if now - high_since < opts["abort_after_seconds"]:
            continue
        say(f"memory pressure at {level} for {int(now - high_since)} s; stopping this build "
            f"(SIGTERM, then SIGKILL after {opts['abort_grace_seconds']:g} s)")
        stop_group(child, opts, signal_group)
        say(f"build stopped under memory pressure; exit {ABORTED}. Rerun it through the slot: "
            "the gate holds it until pressure is normal")
        return ABORTED, "aborted"


def limit_minutes(args, opts):
    """The run's time limit in minutes, or None for no limit."""
    if args.max_minutes is not None:
        return args.max_minutes if args.max_minutes > 0 else None
    if args.expect_minutes:
        return float(opts["overrun_factor"]) * args.expect_minutes
    return None


def options(args):
    cfg = {}
    if args.config:
        try:
            with open(os.path.expanduser(args.config), encoding="utf-8") as f:
                cfg = json.load(f).get("builds") or {}
        except (OSError, ValueError) as e:
            raise SystemExit(f"build_slot: cannot read --config: {e}")
    opts = {}
    for key, default in DEFAULTS.items():
        given = getattr(args, key, None)
        from_cfg = cfg.get(CONFIG_KEYS[key])
        opts[key] = given if given is not None else (from_cfg if from_cfg is not None else default)
    opts["lock_dir"] = os.path.expanduser(opts["lock_dir"])
    opts["slots"] = int(opts["slots"])
    opts["overrun_factor"] = float(opts["overrun_factor"])
    if opts["slots"] < 1:
        raise SystemExit("build_slot: slots must be at least 1")
    return opts


def run(args):
    if not args.command:
        say("no command given after --")
        return 2
    try:
        opts = options(args)
    except SystemExit as e:
        print(e, file=sys.stderr)
        return 2
    asked = time.time()
    deadline = asked + float(opts["wait_minutes"]) * 60
    asked_text = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(asked))
    rec = {"label": args.label, "asked": asked_text, "ahead_at_ask": 0,
           "slot_wait_s": 0.0, "gate_wait_s": 0.0, "gate_fails": 0, "gate_reason": "", "slot": None}
    if args.expect_minutes is not None and args.expect_minutes <= 0:
        say("--expect-minutes must be more than 0")
        return 2
    limit = limit_minutes(args, opts)
    if args.expect_minutes:
        rec["expect_min"] = args.expect_minutes
    if limit:
        rec["max_min"] = round(limit, 2)

    def finish(outcome, **extra):
        rec.update({"slot_wait_s": round(rec["slot_wait_s"], 1),
                    "gate_wait_s": round(rec["gate_wait_s"], 1), "outcome": outcome, **extra})
        say(f"waited {rec['slot_wait_s']} s for a slot and {rec['gate_wait_s']} s for the gate"
            + (f" ({rec['gate_fails']} failed check(s); last: {rec['gate_reason']})"
               if rec["gate_fails"] else ""))
        log_wait(opts["lock_dir"], rec)

    os.makedirs(opts["lock_dir"], exist_ok=True)

    def interrupt_wait(signum, _frame):
        raise Interrupted(signum)

    for signum in CAUGHT_SIGNALS:
        signal.signal(signum, interrupt_wait)
    ticket = None
    try:
        ticket = enqueue(opts["lock_dir"], args.label, asked_text)
        rec["ahead_at_ask"] = ahead_of(opts["lock_dir"], ticket)
        while True:
            fd, slot_no, waited = acquire(opts["lock_dir"], opts["slots"], deadline, args.label, ticket,
                                          args.kind)
            rec["slot_wait_s"] += waited
            if fd is None:
                say(f"no slot free (or gate not passed) within {opts['wait_minutes']} min; nothing was run")
                finish("timeout")
                return WAIT_TIMEOUT
            rec["slot"] = slot_no
            if not opts["gate"]:
                break
            gate_started = time.time()
            verdict, reasons = run_gate(opts["gate"])
            if verdict == "pass":
                rec["gate_wait_s"] += time.time() - gate_started
                if reasons:
                    rec["gate_unmeasured"] = reasons
                    say(f"gate passed without measuring: {reasons}; record this in your READY note")
                break
            release(fd)  # the ticket stays: a failing gate keeps this run's place in the line
            if verdict == "broken":
                rec["gate_reason"] = reasons
                say(f"nothing was run; fix the gate command (exit {GATE_BROKEN})")
                finish("gate-broken")
                return GATE_BROKEN
            rec["gate_fails"] += 1
            rec["gate_reason"] = reasons or "no reason given"
            if time.time() + GATE_RETRY_SECONDS >= deadline:
                rec["gate_wait_s"] += time.time() - gate_started
                say(f"gate still not passed near the end of {opts['wait_minutes']} min; nothing was run")
                finish("timeout")
                return WAIT_TIMEOUT
            time.sleep(GATE_RETRY_SECONDS)
            rec["gate_wait_s"] += time.time() - gate_started
    except Interrupted as e:
        # Finding 28 / R1-c (11/30/2026): an interrupted run left no record, so slot answers
        # undercounted. A held slot (fd) is a kernel lock and goes with this process.
        say(f"interrupted by signal {e.signum} while waiting; nothing was run")
        finish("interrupted", signal=e.signum)
        return 128 + e.signum
    finally:
        dequeue(ticket)  # the build starts now (or nothing runs): the next waiter is first

    child = None
    stopped_by = []

    def signal_group(signum):
        try:
            os.killpg(child.pid, signum)
        except (ProcessLookupError, PermissionError):
            pass

    def forward(signum, _frame):
        stopped_by.append(signum)
        if child and child.poll() is None:
            signal_group(signum)

    for signum in CAUGHT_SIGNALS:
        signal.signal(signum, forward)
    try:
        # Its own process group, so a stop reaches its helpers. The lock fd is not passed on, so a
        # long-lived helper that outlives the build cannot hold the slot by holding the fd.
        child = subprocess.Popen(args.command, start_new_session=True)
        record = read_record(fd)
        record["pgid"] = child.pid
        record["started_epoch"] = time.time()
        if args.expect_minutes:
            record["expect_min"] = args.expect_minutes
        if limit:
            record["max_min"] = round(limit, 2)
        if args.log:
            record["log"] = os.path.abspath(os.path.expanduser(args.log))
        write_record(fd, record)
        build_started = time.time()
        if limit:
            say(f"running with a time limit of {round(limit, 1)} min"
                + (f" ({opts['overrun_factor']:g} x the estimate of {args.expect_minutes:g} min)"
                   if args.max_minutes is None else ""))
        if opts["abort_at_pressure_level"] or limit:
            code, stopped = watch(child, opts, signal_group, limit * MINUTE if limit else None)
        else:
            code, stopped = child.wait(), None
        code = 128 - code if code < 0 else code
        outcome = stopped or ("interrupted" if stopped_by else "ran")
        extra = {"signal": stopped_by[0]} if stopped_by and not stopped else {}
        finish(outcome, exit=code, build_s=round(time.time() - build_started, 1), **extra)
        return code
    finally:
        release(fd)
        say(f"freed slot-{slot_no}")


def group_cpu_seconds(pgid):
    """Total CPU time of the processes in a process group, or None when ps cannot say. A test host
    an IDE launches outside the group is not counted; the log's last write covers that case."""
    try:
        out = subprocess.run(["ps", "-A", "-o", "pgid=,time="], capture_output=True, text=True,
                             timeout=10).stdout
    except (OSError, subprocess.TimeoutExpired):
        return None
    total, found = 0.0, False
    for line in out.splitlines():
        parts = line.split()
        if len(parts) != 2 or parts[0] != str(pgid):
            continue
        found = True
        clock = parts[1]
        days = 0
        if "-" in clock:
            d, clock = clock.split("-", 1)
            days = int(d)
        secs = 0.0
        for piece in clock.split(":"):
            secs = secs * 60 + float(piece)
        total += days * 86400 + secs
    return round(total, 1) if found else None


def slot_reports(lock_dir, factor):
    """One dict per slot: its state, and for a held one the label, how long it has been held, the
    estimate and limit it was given, the group's CPU time and the log's last write."""
    try:
        names = sorted(n for n in os.listdir(lock_dir) if n.startswith("slot-") and n.endswith(".lock"))
    except FileNotFoundError:
        names = []
    out = []
    for n in names:
        fd = os.open(os.path.join(lock_dir, n), os.O_RDWR)
        try:
            rec = read_record(fd)
            held_by = None
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                held_by = "wrapper"
            pgid = rec.get("pgid")
            if held_by is None and pgid and group_alive(int(pgid)):
                held_by = "orphan"
        finally:
            os.close(fd)
        r = {"slot": n[:-5], "state": "held" if held_by == "wrapper" else
             ("orphan" if held_by == "orphan" else "free")}
        if held_by:
            r.update({k: rec.get(k) for k in ("label", "kind", "pid", "pgid", "started", "expect_min",
                                             "max_min", "log")})
            since = rec.get("started_epoch")
            r["held_min"] = round((time.time() - since) / MINUTE, 1) if since else None
            exp = rec.get("expect_min")
            r["over"] = bool(exp and r["held_min"] is not None and r["held_min"] > factor * exp)
            r["cpu_s"] = group_cpu_seconds(pgid) if pgid else None
            log = rec.get("log")
            if log:
                try:
                    r["log_quiet_min"] = round((time.time() - os.stat(log).st_mtime) / MINUTE, 1)
                except OSError:
                    r["log_quiet_min"] = None
        out.append(r)
    return out


def describe(r, factor):
    """One readable line for a held slot."""
    parts = [f"label={r.get('label')}"] + ([f"kind={r['kind']}"] if r.get("kind") else []) + [
        f"pid={r.get('pid')}", f"started={r.get('started')}"]
    if r.get("held_min") is not None:
        parts.append(f"held={r['held_min']}min")
    if r.get("expect_min"):
        parts.append(f"expect={r['expect_min']:g}min")
    if r.get("max_min"):
        parts.append(f"limit={r['max_min']:g}min")
    if r.get("cpu_s") is not None:
        parts.append(f"cpu={r['cpu_s']}s")
    if r.get("log"):
        q = r.get("log_quiet_min")
        parts.append(f"log quiet {q}min" if q is not None else "log unreadable")
    text = " ".join(parts)
    if r.get("over"):
        text += f" OVER {factor:g}x THE ESTIMATE: suspected hang, inspect it"
    return text


def status(args):
    try:
        opts = options(args)
    except SystemExit as e:
        print(e, file=sys.stderr)
        return 2
    lock_dir = opts["lock_dir"]
    factor = opts["overrun_factor"]
    reports = slot_reports(lock_dir, factor)
    waiting = live_tickets(lock_dir)
    if args.json:
        print(json.dumps({"overrun_factor": factor, "slots": reports, "waiting": [
            {"label": t.get("label"), "pid": t.get("pid"), "asked": t.get("asked")}
            for _, t in waiting]}))
        return 0
    if not reports:
        print("no slots")
    for r in reports:
        if r["state"] == "held":
            print(f"{r['slot']}: held {describe(r, factor)}")
        elif r["state"] == "orphan":
            print(f"{r['slot']}: held by an orphaned build pgid={r.get('pgid')} {describe(r, factor)}")
        else:
            print(f"{r['slot']}: free")
    if not waiting:
        print("waiting: none")
    for pos, (path, t) in enumerate(waiting, 1):
        arrived = int(os.path.basename(path).split("-")[0]) / 1e9
        print(f"waiting {pos}: label={t.get('label') or '-'} pid={t.get('pid')} "
              f"waited={int(time.time() - arrived)}s asked={t.get('asked')}")
    return 0


def waits(args):
    try:
        opts = options(args)
    except SystemExit as e:
        print(e, file=sys.stderr)
        return 2
    try:
        with open(os.path.join(opts["lock_dir"], "waits.jsonl")) as f:
            lines = f.read().splitlines()
    except FileNotFoundError:
        print("no waits recorded")
        return 0
    for line in lines[-max(args.last, 1):]:
        try:
            r = json.loads(line)
        except ValueError:
            continue
        print(f"{r.get('asked')} label={r.get('label') or '-'} ahead_at_ask={r.get('ahead_at_ask')} "
              f"slot={r.get('slot')} slot_wait={r.get('slot_wait_s')}s "
              f"gate_wait={r.get('gate_wait_s')}s gate_fails={r.get('gate_fails')} "
              f"outcome={r.get('outcome')}" + (f" exit={r['exit']} build={r.get('build_s')}s" if "exit" in r else "")
              + (f" last_gate_reason={r['gate_reason']!r}" if r.get("gate_reason") else "")
              + (f" gate_unmeasured={r['gate_unmeasured']!r}" if r.get("gate_unmeasured") else "")
              + (f" expect={r['expect_min']:g}min" if r.get("expect_min") else "")
              + (f" limit={r['max_min']:g}min" if r.get("max_min") else "")
              + (f" signal={r['signal']}" if r.get("signal") else ""))
    return 0


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    s = sub.add_parser("status")
    w = sub.add_parser("waits")
    w.add_argument("--last", type=int, default=20)
    s.add_argument("--json", action="store_true", help="print the slots and waiters as JSON")
    for sp in (r, s, w):
        sp.add_argument("--config")
        sp.add_argument("--lock-dir")
    r.add_argument("--slots", type=int)
    r.add_argument("--wait-minutes", type=float)
    r.add_argument("--label", default="")
    r.add_argument("--kind", help="what the run is, e.g. macos-test; at most one run of a kind holds "
                                  "a slot at once, however many slots there are")
    r.add_argument("--expect-minutes", type=float,
                   help="your own estimate for this step; stored so a reader can compare the hold "
                   "with it, and sets the limit at builds.overrun_factor (default 3) times it")
    r.add_argument("--max-minutes", type=float,
                   help="stop the command after this long (exit 78, \"timed out\"); 0 turns the "
                   "limit off. Default: overrun_factor x --expect-minutes, or none")
    r.add_argument("--log", help="the file the command writes, so a reader sees its last write")
    r.add_argument("--gate", help="shell command that must exit 0 after a slot is taken; prefer "
                   "--config with builds.gate_command, which needs no quoting")
    r.add_argument("--abort-at-pressure-level", type=int,
                   help="stop the build if memory pressure stays at or above this level "
                   "(macOS: 4 = critical); 0 turns the watch off (default)")
    r.add_argument("--abort-after-seconds", type=float)
    r.add_argument("--abort-grace-seconds", type=float)
    r.add_argument("command", nargs=argparse.REMAINDER)
    args = p.parse_args()
    if args.cmd == "run":
        if args.command and args.command[0] == "--":
            args.command = args.command[1:]
        return run(args)
    if args.cmd == "waits":
        return waits(args)
    return status(args)


if __name__ == "__main__":
    sys.exit(main())
