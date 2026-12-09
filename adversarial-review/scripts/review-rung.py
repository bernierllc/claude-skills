#!/usr/bin/env python3
"""Reviewer fallback chain state (SRA-P39): which rung is available, in one file.

The chain is fixed: codex-local -> cursor -> claude-sonnet (agy is never a rung; Matt, 2026-12-02).
codex-github is tracked too, but it only ever reviews a PR's first head, so it is not a rung for
heads 2 and later.

  review-rung.py next                      first available rung for a head after the first
  review-rung.py show                      every rung with its status
  review-rung.py out <rung> --reason R [--until ISO]   mark a rung unavailable (quota, reset date)
  review-rung.py ok <rung>                 mark a rung available again

A rung marked out with --until becomes available again by itself once that time passes.
Record a refusal the moment it happens (Codex "out of credits"/"usage limits", Cursor "usage limit ... resets
<date>"), then run `next` again and start that rung. Never fall to Sonnet unless `next` prints it. Never ask Matt to
top up a quota or approve a fallback: an exhausted rung is recorded and skipped (standing consent, Matt 2026-11-04).
Installed copy: python3 ~/.claude/skills/adversarial-review/scripts/review-rung.py
State: ~/.claude/references/review-rungs.json (synced to the other machine with the references).
"""
import argparse
import datetime as dt
import json
import os
import sys
import tempfile

CHAIN = ["codex-local", "cursor", "claude-sonnet"]
RUNGS = ["codex-github"] + CHAIN
PATH = os.environ.get("REVIEW_RUNGS_FILE", os.path.expanduser("~/.claude/references/review-rungs.json"))


def now():
    return dt.datetime.now(dt.timezone.utc)


def load():
    try:
        with open(PATH) as f:
            data = json.load(f)
    except FileNotFoundError:
        data = {}
    data.setdefault("rungs", {})
    for r in RUNGS:
        data["rungs"].setdefault(r, {"status": "available"})
    return data


def save(data):
    d = os.path.dirname(PATH)
    fd, tmp = tempfile.mkstemp(dir=d, prefix=".review-rungs.")
    with os.fdopen(fd, "w") as f:
        json.dump(data, f, indent=2, sort_keys=True)
        f.write("\n")
    os.replace(tmp, PATH)


def available(entry, at):
    if entry.get("status") != "out":
        return True
    until = entry.get("until")
    return bool(until) and dt.datetime.fromisoformat(until.replace("Z", "+00:00")) <= at


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("next")
    sub.add_parser("show")
    o = sub.add_parser("out")
    o.add_argument("rung", choices=RUNGS)
    o.add_argument("--reason", required=True)
    o.add_argument("--until", help="ISO-8601 UTC time the rung returns, e.g. a quota reset")
    k = sub.add_parser("ok")
    k.add_argument("rung", choices=RUNGS)
    a = p.parse_args(argv)

    data, at = load(), now()
    stamp = at.strftime("%Y-%m-%dT%H:%M:%SZ")
    if a.cmd == "next":
        for r in CHAIN:
            if available(data["rungs"][r], at):
                print(r)
                return 0
        print("none: every rung is out; wait, no spend (pr-review-loop.md)", file=sys.stderr)
        return 1
    if a.cmd == "show":
        for r in RUNGS:
            e = data["rungs"][r]
            state = "available" if available(e, at) else "out"
            extra = " ".join(f"{k}={e[k]}" for k in ("reason", "until", "checked_at") if e.get(k))
            print(f"{r:14} {state:9} {extra}")
        return 0
    if a.cmd == "out":
        if a.until:
            dt.datetime.fromisoformat(a.until.replace("Z", "+00:00"))  # reject a malformed date now
        data["rungs"][a.rung] = {"status": "out", "reason": a.reason, "until": a.until, "checked_at": stamp}
    else:
        data["rungs"][a.rung] = {"status": "available", "checked_at": stamp}
    save(data)
    return 0


if __name__ == "__main__":
    sys.exit(main())
