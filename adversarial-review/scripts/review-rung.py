#!/usr/bin/env python3
"""Reviewer fallback chain state (SRA-P39): which rung is available, in one file.

The chain is fixed: codex-local -> cursor -> claude-sonnet (agy is never a rung; Matt, 2026-12-02).
The GitHub Codex bot only ever reviews a PR's first head, so it is not a rung.

  review-rung.py next                      first available rung for a head after the first
  review-rung.py show                      every rung with its status
  review-rung.py out <rung> --reason R [--until ISO]   mark a rung unavailable (quota, reset date)
  review-rung.py ok <rung>                 mark a rung available again

A rung marked out with --until becomes available again by itself once that time passes; without --until it stays
out until `ok` (`next` warns about it). Record every unavailability: a quota refusal or a ~15 min no-start, never
a reviewer that is only absent from one repo (this state is machine-wide). `next` prints codex-local: attest it as codex.
Exit codes: 1 = every rung is out (wait, spend nothing), 2 = unreadable or unwritable state.
Record a refusal the moment it happens (Codex "out of credits"/"usage limits", Cursor "usage limit ... resets
<date>"), then run `next` again and start that rung. Never fall to Sonnet unless `next` prints it. Never ask Matt to
top up a quota or approve a fallback: an exhausted rung is recorded and skipped (standing consent, Matt 2026-11-04).
Installed copy: python3 ~/.claude/skills/adversarial-review/scripts/review-rung.py
A --until is stored in UTC: an offset is converted, no zone (a date-only reset such as 2026-12-06) is read as UTC.
State: ~/.claude/references/review-rungs.json (synced to the other machine with the references; the write lock is
per machine, so writes on both machines at once are last-writer-wins).
"""
import argparse
import contextlib
import datetime as dt
import fcntl
import json
import os
import sys
import tempfile

CHAIN = ["codex-local", "cursor", "claude-sonnet"]
RUNGS = CHAIN
# an empty REVIEW_RUNGS_FILE counts as unset (abspath("") would be the working directory)
PATH = os.path.abspath(os.path.expanduser(os.environ.get("REVIEW_RUNGS_FILE") or "~/.claude/references/review-rungs.json"))


def now():
    return dt.datetime.now(dt.timezone.utc)


def parse_when(text):
    """ISO-8601 time as UTC; a value without a zone (e.g. a date-only "2026-12-06" reset) is read as UTC."""
    t = dt.datetime.fromisoformat(text.replace("Z", "+00:00"))
    return t.astimezone(dt.timezone.utc) if t.tzinfo else t.replace(tzinfo=dt.timezone.utc)


def die(msg):
    print(f"review-rung: {msg}", file=sys.stderr)
    sys.exit(2)


@contextlib.contextmanager
def locked():
    """Serialise load-modify-save across sessions so two recorded refusals cannot overwrite each other."""
    d = os.path.dirname(PATH)
    os.makedirs(d, exist_ok=True)
    with open(os.path.join(d, ".review-rungs.lock"), "a") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        yield


def load():
    try:
        with open(PATH) as f:
            data = json.load(f)
    except FileNotFoundError:
        data = {}
    except (OSError, ValueError) as e:
        die(f"cannot read {PATH}: {e}; fix or delete it (every rung then reads available)")
    if not isinstance(data, dict) or not isinstance(data.setdefault("rungs", {}), dict):
        die(f"{PATH} is not a {{'rungs': {{...}}}} object; fix or delete it (every rung then reads available)")
    for r in RUNGS:
        data["rungs"].setdefault(r, {"status": "available"})
    bad = [r for r in RUNGS if not isinstance(data["rungs"][r], dict)]  # keys that are not rungs are never read
    if bad:
        die(f"{PATH}: rung entries {bad} are not objects; fix or delete them (a deleted entry reads available)")
    return data


def save(data):
    d = os.path.dirname(PATH)
    fd, tmp = tempfile.mkstemp(dir=d, prefix=".review-rungs.")
    try:
        with os.fdopen(fd, "w") as f:
            json.dump(data, f, indent=2, sort_keys=True)
            f.write("\n")
        os.replace(tmp, PATH)
    except BaseException:
        os.unlink(tmp)
        raise


def available(entry, at):
    status = entry.get("status")
    if status == "available":
        return True
    if status != "out":  # a hand-edited or misspelled status fails closed, like an undatable until
        print(f"review-rung: unknown status={status!r}; treating the rung as out until `ok`", file=sys.stderr)
        return False
    until = entry.get("until")
    try:
        return bool(until) and parse_when(until) <= at
    except (TypeError, ValueError, AttributeError, OverflowError):
        print(f"review-rung: unreadable until={until!r}; treating the rung as out until `ok`", file=sys.stderr)
        return False  # fail closed: a rung we can't date is skipped, never sent work it may refuse


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("next")
    sub.add_parser("show")
    o = sub.add_parser("out")
    o.add_argument("rung", choices=RUNGS)
    o.add_argument("--reason", required=True, type=lambda r: r if r.strip() else p.error("--reason must not be empty"))
    o.add_argument("--until", help="ISO-8601 time the rung returns, e.g. a quota reset; offsets are converted, no zone means UTC")
    k = sub.add_parser("ok")
    k.add_argument("rung", choices=RUNGS)
    a = p.parse_args(argv)

    data, at = load(), now()
    stamp = at.strftime("%Y-%m-%dT%H:%M:%SZ")
    if a.cmd == "next":
        for r in CHAIN:
            e = data["rungs"][r]
            if available(e, at):
                print(r)
                return 0
            if e.get("status") == "out" and not e.get("until"):
                print(f"review-rung: {r} is out with no --until (since {e.get('checked_at')}); run `ok {r}` once it works again", file=sys.stderr)
        print("none: every rung is out; wait for a reset, spend nothing (adversarial-review skill)", file=sys.stderr)
        return 1
    if a.cmd == "show":
        for r in RUNGS:
            e = data["rungs"][r]
            state = "available" if available(e, at) else "out"
            extra = " ".join(f"{k}={e[k]}" for k in ("reason", "until", "checked_at") if e.get(k))
            print(f"{r:14} {state:9} {extra}")
        return 0
    until = None
    if a.cmd == "out" and a.until is not None:
        try:
            until = parse_when(a.until).strftime("%Y-%m-%dT%H:%M:%SZ")  # stored normalised, so every reader can compare it
        except (ValueError, OverflowError):
            p.error(f"--until {a.until!r} is not an ISO-8601 time")
        if until <= stamp:
            print(f"review-rung: --until {until} is not in the future; {a.rung} reads available now", file=sys.stderr)
    try:
        with locked():
            data = load()  # re-read under the lock: another session may have recorded a rung since
            if a.cmd == "out":
                data["rungs"][a.rung] = {"status": "out", "reason": a.reason, "until": until, "checked_at": stamp}
            else:
                data["rungs"][a.rung] = {"status": "available", "checked_at": stamp}
            save(data)
    except OSError as e:
        die(f"cannot write {PATH}: {e}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
