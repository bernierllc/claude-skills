#!/usr/bin/env python3
"""Run one break-the-fix check (a negative control) the same way every time, with an attempt budget.

  break_check.py run --id ID --attempts FILE --file PATH
                     (--find TEXT --replace TEXT | --patch FILE)
                     [--build SHELL_CMD] [--trial SHELL_CMD] --check SHELL_CMD
                     [--expect-minutes E] [--trial-minutes T] [--build-minutes B]
                     [--slot-config CFG | --lock-dir DIR] [--label TEXT] [--kind K]
  break_check.py status --attempts FILE [--id ID]

A break-the-fix check breaks a fix on purpose, runs the test that should catch it, and puts the fix
back. Builders used to write their own version each time. On 12/02/2026 one such check cost about
103 minutes of build-slot time over five attempts: three applied a change that did not build, one
hung for 62 minutes, and one passed with the fix broken (run 4, proposals 3 and 5). This
script does the steps in a fixed order and stops where an attempt has already failed:

  0. recover  an earlier run on this --file that never finished (killed, or the app quit) left its
              pending folder behind: put its original back, check the hash, and record the attempt
              as "killed" (counted against the budget). If the file changed since that break, touch
              nothing and exit 80, naming the kept original
  1. budget   two failed attempts already recorded for this --id: run nothing, exit 79. Carry the
              check forward as an open item in the READY note; never repair it a third time
  2. apply    hash --file, keep a copy in the pending folder, apply the break: --find must match
              exactly once (a malformed break fails here, before any build), or --patch must name
              --file and no other path (`git apply --numstat`, inside a git checkout only); the
              file must have changed
  3. build    --build, when given (compile only): a break that does not build is a failed attempt
              ("malformed break"), found in a build's time rather than a test run's
  4. trial    --trial, when given: one test that should catch the break, run first; it must fail
              (not pass, not time out) before the longer --check runs
  5. check    --check: the run that should catch the break; it must fail (any exit except 0 and
              the time-out code)
  6. restore  always, also on an error or a signal: the copy goes back and its hash is compared
              with the hash from step 2. A restore that does not match exits 80: stop and tell the
              coordinator, the worktree is not as it was (the original stays in the pending folder)

The pending folder, <attempts>.pending/<attempt>/, holds the original and what the run is doing.
A run removes it when it ends; SIGKILL and a crash cannot be caught, so the folder is how the next
run knows (release review finding 2, 12/03/2026: before, a killed run left the break in place, kept
the only copy in $TMPDIR, and recorded no attempt, so the budget never counted it).

Each command runs through build_slot.py with a time limit: --expect-minutes (the check's own
estimate) sets it at builds.overrun_factor (default 3) times the estimate, as build_slot does; the
trial and build take --trial-minutes and --build-minutes. A run that passes its limit is "timed out"
(build_slot exit 78), which is a failed attempt, never a pass or a fail of the test.

Every attempt is appended to --attempts (JSON lines: id, time, result, the step it stopped at, the
file's hash before and after). `status` prints them. Results:
  caught          the check failed with the fix broken, as it should (exit 0)
  passed-broken   a run passed with the fix broken: the test does not catch the break (exit 1)
  timed-out       a run passed its time limit (exit 1)
  malformed       the break did not apply or did not build (exit 1)
  not-run         the slot was not taken or the gate never passed (exit 1; not counted against
                  the budget, since nothing was tested)
  killed          a run that never finished, found and restored by the next run (counted)

Exit codes: 0 caught; 1 a failed attempt; 79 budget spent, nothing run; 80 restore failed; 2 usage
(including a --patch that names another file, refused before anything changes).
"""
import argparse
import datetime
import hashlib
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
SLOT = os.path.join(HERE, "build_slot.py")
BUDGET = 2
FAILED = {"passed-broken", "timed-out", "malformed", "killed"}
TIMED_OUT = 78
NOT_RUN = {75, 77}
BUDGET_SPENT = 79
RESTORE_FAILED = 80


def say(msg):
    print(f"break_check: {msg}", file=sys.stderr, flush=True)


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def now_text():
    return datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def read_attempts(path):
    out = []
    try:
        with open(path, encoding="utf-8") as f:
            for line in f:
                try:
                    out.append(json.loads(line))
                except ValueError:
                    continue
    except FileNotFoundError:
        pass
    return out


def record(path, entry):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "a", encoding="utf-8") as f:
        f.write(json.dumps(entry) + "\n")


def failed_attempts(attempts, check_id):
    return [a for a in attempts if a.get("id") == check_id and a.get("result") in FAILED]


def pending_root(attempts):
    return os.path.abspath(attempts) + ".pending"


def read_pending(attempts):
    """Every pending folder left under the attempts file: (folder, its meta.json as a dict)."""
    root = pending_root(attempts)
    out = []
    try:
        names = sorted(os.listdir(root))
    except FileNotFoundError:
        return out
    for name in names:
        folder = os.path.join(root, name)
        try:
            with open(os.path.join(folder, "meta.json"), encoding="utf-8") as f:
                out.append((folder, json.load(f)))
        except (OSError, ValueError):
            continue
    return out


def write_meta(folder, meta):
    tmp = os.path.join(folder, "meta.json.tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(meta, f)
    os.replace(tmp, os.path.join(folder, "meta.json"))


def alive(pid):
    try:
        os.kill(int(pid), 0)
    except (OSError, ValueError, TypeError):
        return False
    return True


def recover(a, path):
    """Restore and record any earlier run on this file that never finished. Return an exit code
    to stop with, or None to go on."""
    for folder, meta in read_pending(a.attempts):
        if os.path.realpath(meta.get("file") or "") != os.path.realpath(path):
            continue
        if meta.get("pid") != os.getpid() and alive(meta.get("pid")):
            say(f"another break_check (pid {meta.get('pid')}, check {meta.get('id')}) is running on "
                f"{path}; wait for it to end")
            return 2
        copy = os.path.join(folder, "original")
        before, broken = meta.get("before"), meta.get("broken")
        now = sha256(path)
        entry = {"id": meta.get("id"), "at": now_text(), "file": path, "before": before,
                 "result": "killed", "step": "recover", "started": meta.get("at")}
        if now == before:
            entry["detail"] = "a run that never finished; the file was already as before"
            if broken is None:
                # Stopped before its break was applied: nothing was tested, so not counted.
                entry["result"] = "not-run"
                entry["detail"] = "a run that never finished, stopped before its break was applied"
            ok = True
        elif broken is not None and now == broken and os.path.isfile(copy) and sha256(copy) == before:
            shutil.copy2(copy, path)
            ok = sha256(path) == before
            entry["detail"] = "a run that never finished; its original was put back"
        else:
            ok = False
        entry["after"] = sha256(path)
        if not ok:
            entry["detail"] = (f"a run that never finished; NOT restored: the file changed since the "
                               f"break. The original is kept at {copy}")
        try:
            record(a.attempts, entry)
        except OSError as e:
            say(f"could not record the attempt: {e}")
        if not ok:
            os.replace(os.path.join(folder, "meta.json"), os.path.join(folder, "meta.recorded.json"))
            say(f"RESTORE FAILED: an earlier run of {meta.get('id')} on {path} never finished, and the "
                f"file has changed since its break. Nothing was touched. The original is kept at "
                f"{copy}. Stop and tell the coordinator")
            return RESTORE_FAILED
        shutil.rmtree(folder, ignore_errors=True)
        say(f"an earlier run of {meta.get('id')} on {path} never finished: {entry['detail']} "
            f"(hash {before[:16]}... matches); recorded as {entry['result']}")
    return None


def check_patch(a, path):
    """--patch must change --file and nothing else. Return None, or why it is refused."""
    folder = os.path.dirname(path)
    inside = subprocess.run(["git", "-C", folder, "rev-parse", "--show-toplevel"],
                            capture_output=True, text=True)
    if inside.returncode != 0:
        return f"--patch needs a git checkout ({folder} is not in one); use --find and --replace"
    top = inside.stdout.strip()
    r = subprocess.run(["git", "-C", top, "apply", "--numstat", os.path.abspath(a.patch)],
                       capture_output=True, text=True)
    if r.returncode != 0:
        return f"the patch cannot be read: {(r.stderr or r.stdout).strip()[:300]}"
    paths = [line.split("\t", 2)[2] for line in r.stdout.splitlines() if line.count("\t") >= 2]
    named = [os.path.realpath(os.path.join(top, p)) for p in paths]
    if named != [os.path.realpath(path)]:
        return (f"the patch must change --file ({path}) and no other file; it names "
                f"{', '.join(paths) or 'no file'}. Only --file is restored, so run one check per file")
    return None


def apply_break(a, path):
    """Apply the break; return None on success or the reason it did not apply."""
    if a.find is not None:
        with open(path, encoding="utf-8") as f:
            text = f.read()
        n = text.count(a.find)
        if n != 1:
            return f"--find matched {n} times in {path}; it must match exactly once"
        with open(path, "w", encoding="utf-8") as f:
            f.write(text.replace(a.find, a.replace, 1))
        return None
    patch = os.path.abspath(a.patch)
    folder = os.path.dirname(os.path.abspath(path))
    top = subprocess.run(["git", "-C", folder, "rev-parse", "--show-toplevel"],
                         capture_output=True, text=True).stdout.strip()
    r = subprocess.run(["git", "-C", top, "apply", patch], capture_output=True, text=True)
    if r.returncode != 0:
        return f"the patch did not apply: {(r.stderr or r.stdout).strip()[:300]}"
    return None


def slot_cmd(a, label, minutes, shell_cmd, expect=True):
    argv = [sys.executable, "-I", SLOT, "run", "--label", label]
    if a.slot_config:
        argv += ["--config", a.slot_config]
    if a.lock_dir:
        argv += ["--lock-dir", a.lock_dir]
    if a.kind:
        argv += ["--kind", a.kind]
    if minutes:
        argv += ["--expect-minutes" if expect else "--max-minutes", f"{minutes:g}"]
    return argv + ["--", "/bin/sh", "-c", shell_cmd]


def run_step(a, step, minutes, shell_cmd):
    say(f"{step}: running through the build slot"
        + (f" (estimate {minutes:g} min)" if minutes else ""))
    r = subprocess.run(slot_cmd(a, f"{a.label or a.id}-{step}", minutes, shell_cmd))
    say(f"{step}: exit {r.returncode}")
    return r.returncode


def run(a):
    if (a.find is None) == (a.patch is None):
        say("give either --find and --replace, or --patch")
        return 2
    if a.find is not None and a.replace is None:
        say("--find needs --replace")
        return 2
    path = os.path.abspath(a.file)
    if not os.path.isfile(path):
        say(f"no such file: {path}")
        return 2
    stop = recover(a, path)
    if stop is not None:
        return stop
    attempts = read_attempts(a.attempts)
    spent = failed_attempts(attempts, a.id)
    if len(spent) >= BUDGET:
        say(f"budget spent: {len(spent)} failed attempts recorded for {a.id} "
            f"({', '.join(x['result'] for x in spent)}). Nothing was run. Carry this check forward as "
            "an open item in your READY note; do not repair it a third time")
        return BUDGET_SPENT
    if a.patch is not None:
        refused = check_patch(a, path)
        if refused:
            say(f"--patch refused, nothing changed: {refused}")
            return 2
    before = sha256(path)
    os.makedirs(pending_root(a.attempts), exist_ok=True)
    keep = tempfile.mkdtemp(prefix=f"{now_text().replace(' ', 'T').replace(':', '')}-",
                            dir=pending_root(a.attempts))
    copy = os.path.join(keep, "original")
    shutil.copy2(path, copy)
    meta = {"id": a.id, "at": now_text(), "file": path, "before": before, "pid": os.getpid()}
    write_meta(keep, meta)
    entry = {"id": a.id, "at": meta["at"], "file": path, "before": before}
    result, step = None, None

    def on_signal(signum, _frame):
        raise KeyboardInterrupt(signum)

    for signum in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
        signal.signal(signum, on_signal)
    try:
        problem = apply_break(a, path)
        step = "apply"
        if problem is None and sha256(path) == before:
            problem = "the break left the file unchanged"
        if problem:
            say(f"malformed break: {problem}")
            result, entry["detail"] = "malformed", problem
        else:
            entry["broken"] = meta["broken"] = sha256(path)
            write_meta(keep, meta)
            for name, minutes, cmd in (("build", a.build_minutes, a.build),
                                       ("trial", a.trial_minutes, a.trial),
                                       ("check", a.expect_minutes, a.check)):
                if not cmd:
                    continue
                step = name
                code = run_step(a, name, minutes, cmd)
                entry[f"{name}_exit"] = code
                if code in NOT_RUN:
                    result = "not-run"
                elif code == TIMED_OUT:
                    result = "timed-out"
                elif name == "build":
                    if code != 0:
                        result = "malformed"
                        entry["detail"] = "the break does not build"
                elif code == 0:
                    result = "passed-broken"
                if result:
                    break
            if result is None:
                result = "caught"
    except KeyboardInterrupt:
        result = result or "not-run"
        entry["detail"] = "stopped by a signal"
    finally:
        shutil.copy2(copy, path)
        after = sha256(path)
        if after == before:
            shutil.rmtree(keep, ignore_errors=True)
        entry.update({"result": result, "step": step, "after": after})
        try:
            record(a.attempts, entry)
        except OSError as e:
            say(f"could not record the attempt: {e}")
    if after != before:
        say(f"RESTORE FAILED: {path} hashes {after}, not {before} as before the break. Stop and tell "
            f"the coordinator: the worktree is not as it was. The original is kept at {copy}")
        return RESTORE_FAILED
    say(f"restored {path} (hash {before[:16]}... matches)")
    left = BUDGET - len(failed_attempts(read_attempts(a.attempts), a.id))
    if result == "caught":
        say(f"caught: the check failed with the fix broken, as it should")
        return 0
    say(f"{result} at step {step}"
        + (f"; {left} attempt(s) left for {a.id}" if result in FAILED and left > 0 else "")
        + ("; budget spent: carry it forward as an open item" if result in FAILED and left <= 0 else ""))
    return 1


def status(a):
    attempts = [x for x in read_attempts(a.attempts) if not a.id or x.get("id") == a.id]
    pending = [(f, m) for f, m in read_pending(a.attempts) if not a.id or m.get("id") == a.id]
    for folder, m in pending:
        state = "running" if alive(m.get("pid")) else "never finished"
        print(f"{m.get('at')} id={m.get('id')} PENDING ({state}) file={m.get('file')} "
              f"original={os.path.join(folder, 'original')}"
              + ("; the next run on this file puts it back and counts it" if state != "running" else ""))
    if not attempts:
        print("no attempts recorded")
        return 0
    for x in attempts:
        print(f"{x.get('at')} id={x.get('id')} result={x.get('result')} step={x.get('step')}"
              + (f" detail={x['detail']!r}" if x.get("detail") else ""))
    ids = sorted({x.get("id") for x in attempts})
    for i in ids:
        n = len(failed_attempts(attempts, i))
        print(f"{i}: {n} failed of {BUDGET} allowed" + (" (budget spent)" if n >= BUDGET else ""))
    return 0


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("--id", required=True, help="the check's name; the budget counts by it")
    r.add_argument("--attempts", required=True, help="the attempts file, in the notes folder")
    r.add_argument("--file", required=True, help="the file the break changes")
    r.add_argument("--find")
    r.add_argument("--replace")
    r.add_argument("--patch")
    r.add_argument("--build", help="compile-only command; a break that does not build is malformed")
    r.add_argument("--trial", help="one test that should catch the break, run before --check")
    r.add_argument("--check", required=True, help="the run that should catch the break")
    r.add_argument("--expect-minutes", type=float, help="the check's estimate; its limit is 3 x this")
    r.add_argument("--trial-minutes", type=float)
    r.add_argument("--build-minutes", type=float)
    r.add_argument("--slot-config", help="the Crew Chief config, passed to build_slot.py --config")
    r.add_argument("--lock-dir", help="passed to build_slot.py --lock-dir")
    r.add_argument("--label", default="")
    r.add_argument("--kind", help="passed to build_slot.py --kind for every step")
    s = sub.add_parser("status")
    s.add_argument("--attempts", required=True)
    s.add_argument("--id")
    a = p.parse_args()
    return run(a) if a.cmd == "run" else status(a)


if __name__ == "__main__":
    sys.exit(main())
