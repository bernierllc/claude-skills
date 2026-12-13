#!/usr/bin/env python3
"""Deterministic half of agent-definition-reviewer (stdlib only).

Finds agent definitions (Markdown with `name` and `description` frontmatter),
says which need a review, stamps reviewed ones and reports the age of the
guidance cache. The review itself is done by the agent following SKILL.md.

  check [--staged] [--all] [--paths-only] [PATH ...]
  stamp PATH ...
  cache [--checked [--changed]]

Exit codes: 0 nothing to do, 1 review or refresh needed, 2 usage or environment error.
"""
import argparse
import datetime
import hashlib
import json
import os
import re
import subprocess
import sys
from pathlib import Path

SKILL_DIR = Path(__file__).resolve().parent.parent
CACHE = SKILL_DIR / "guidance" / "cache.md"
STALE_DAYS = 30
STAMP_PREFIX = "agent-guidance/"
STAMP_KEYS = ("reviewed_against", "reviewed_hash")
# Fields that tools rewrite (agency-agents add-metadata.py) or that carry no
# instructions. Editing only these is not a content change, so it never asks for a re-review.
BOOKKEEPING = {"version", "author", "contributors", "source", "division", "color", "emoji", *STAMP_KEYS}
KEY_RE = re.compile(r"^([A-Za-z_][\w-]*)\s*:(.*)$")
NEEDS_REVIEW_AT_COMMIT = {"unreviewed", "changed"}


def die(msg):
    print(f"agent-definition-reviewer: {msg}", file=sys.stderr)
    sys.exit(2)


def today():
    # AGENT_REVIEW_TODAY lets tests pin the date.
    return datetime.date.fromisoformat(os.environ.get("AGENT_REVIEW_TODAY") or datetime.date.today().isoformat())


def split_frontmatter(text):
    """Return (frontmatter lines, body) or None when the file has no frontmatter."""
    lines = text.split("\n")
    if not lines or lines[0].strip() != "---":
        return None
    for i in range(1, len(lines)):
        if lines[i].strip() == "---":
            return lines[1:i], "\n".join(lines[i + 1:])
    return None


def parse_fields(fm_lines):
    """Top-level keys only; indented lines continue the previous key (same reading as add-metadata.py)."""
    fields, key = {}, None
    for line in fm_lines:
        m = KEY_RE.match(line)
        if m:
            key = m.group(1)
            fields[key] = [m.group(2)]
        elif key:
            fields[key].append(line)
    return fields


def norm(value_lines):
    """Collapse a YAML scalar or simple list to plain words, so re-wrapping or re-quoting is not a change."""
    text = " ".join(line.strip() for line in value_lines).strip()
    text = re.sub(r"^[>|][+-]?\s*", "", text)
    text = re.sub(r"(^|\s)-\s+", r"\1", text)
    text = text.replace('"', "").replace("'", "")
    return " ".join(text.split())


def scalar(fields, key):
    return norm(fields[key]) if key in fields else ""


def read_agent(text):
    """Return (fields, body) when text is an agent definition, else None."""
    parts = split_frontmatter(text)
    if parts is None:
        return None
    fields = parse_fields(parts[0])
    if not scalar(fields, "name") or not scalar(fields, "description"):
        return None
    return fields, parts[1]


def content_hash(fields, body):
    content = {k: norm(v) for k, v in fields.items() if k not in BOOKKEEPING}
    body = "\n".join(line.rstrip() for line in body.strip().split("\n"))
    digest = hashlib.sha256(json.dumps([sorted(content.items()), body], ensure_ascii=False).encode()).hexdigest()
    return "sha256:" + digest[:16]


def load_cache():
    if not CACHE.is_file():
        die(f"no guidance cache at {CACHE}")
    parts = split_frontmatter(CACHE.read_text(encoding="utf-8"))
    fields = parse_fields(parts[0]) if parts else {}
    try:
        version = datetime.date.fromisoformat(scalar(fields, "version").split()[0])
        checked = datetime.date.fromisoformat(scalar(fields, "checked").split()[0])
    except (ValueError, IndexError):
        die(f"{CACHE} needs `version: YYYY-MM-DD` and `checked: YYYY-MM-DD` in its frontmatter")
    age = (today() - checked).days
    return {"version": version, "checked": checked, "age_days": age, "stale": age >= STALE_DAYS}


def stamp_value(cache):
    return STAMP_PREFIX + cache["version"].isoformat()


def status_of(fields, body, cache):
    against, recorded = scalar(fields, "reviewed_against"), scalar(fields, "reviewed_hash")
    if not against or not recorded:
        return "unreviewed"
    if recorded != content_hash(fields, body):
        return "changed"
    try:
        stamped = datetime.date.fromisoformat(against.removeprefix(STAMP_PREFIX))
    except ValueError:
        return "unreviewed"
    # A stamp newer than this cache means the cache copy is behind; the definition itself is fine.
    return "outdated" if stamped < cache["version"] else "ok"


def git(*args):
    r = subprocess.run(["git", *args], capture_output=True, text=True)
    if r.returncode != 0:
        die(f"git {' '.join(args)} failed: {r.stderr.strip()}")
    return r.stdout


def staged_files():
    """(path, staged text) for each added, copied, modified or renamed .md file in the index."""
    names = [n for n in git("diff", "--cached", "--name-only", "--diff-filter=ACMR", "-z").split("\0") if n.endswith(".md")]
    return [(n, git("show", f":{n}")) for n in names]


def tree_files(paths, all_files):
    found = []
    if all_files:
        inside = subprocess.run(["git", "rev-parse", "--is-inside-work-tree"], capture_output=True, text=True).returncode == 0
        found = [Path(p) for p in git("ls-files", "-z", "--cached", "--others", "--exclude-standard", "--deduplicate", "*.md").split("\0") if p] if inside else sorted(Path(".").rglob("*.md"))
    for p in map(Path, paths):
        if p.is_dir():
            found += sorted(p.rglob("*.md"))
        elif p.is_file():
            found.append(p)
        else:
            die(f"no such file or directory: {p}")
    return [(str(p), p.read_text(encoding="utf-8")) for p in found]


def cmd_check(args):
    cache = load_cache()
    if args.staged:
        files = staged_files()
    elif args.paths or args.all:
        files = tree_files(args.paths, args.all)
    else:
        die("check needs --staged, --all or at least one PATH")
    rows = []
    for path, text in files:
        if Path(path).name == "SKILL.md":
            continue
        agent = read_agent(text)
        if agent:
            rows.append((path, status_of(*agent, cache)))
    blocking = NEEDS_REVIEW_AT_COMMIT if args.staged else NEEDS_REVIEW_AT_COMMIT | {"outdated"}
    todo = [p for p, s in rows if s in blocking]
    if args.paths_only:
        print("\n".join(todo))
        return 1 if todo else 0
    out = sys.stderr if args.staged else sys.stdout
    for path, status in rows:
        if status != "ok" or not args.staged:
            print(f"{status:<10} {path}", file=out)
    if not todo:
        if not args.staged:
            print(f"{len(rows)} agent definition(s), all reviewed against {stamp_value(cache)}.", file=out)
        return 0
    print(f"\nagent-definition-reviewer: {len(todo)} agent definition(s) need a review against {stamp_value(cache)}.", file=out)
    if cache["stale"]:
        print(f"The guidance cache was last checked {cache['age_days']} days ago (limit {STALE_DAYS}): refresh it first (SKILL.md, Refresh).", file=out)
    print("Review them with the agent-definition-reviewer skill, which edits and stamps them, then stage the result.", file=out)
    return 1


def set_stamp(text, value, digest):
    """Replace or add the two stamp lines just before the closing ---, leaving every other byte alone."""
    lines = text.split("\n")
    end = next(i for i in range(1, len(lines)) if lines[i].strip() == "---")
    keep, skipping = [], False
    for line in lines[1:end]:
        m = KEY_RE.match(line)
        if m:
            skipping = m.group(1) in STAMP_KEYS
        if not skipping:
            keep.append(line)
    return "\n".join([lines[0], *keep, f"reviewed_against: {value}", f"reviewed_hash: {digest}", *lines[end:]])


def cmd_stamp(args):
    cache = load_cache()
    if cache["stale"]:
        print(f"agent-definition-reviewer: the guidance cache was last checked {cache['age_days']} days ago; refresh it before stamping (SKILL.md, Refresh).", file=sys.stderr)
        return 1
    for p in map(Path, args.paths):
        text = p.read_text(encoding="utf-8") if p.is_file() else die(f"no such file: {p}")
        agent = read_agent(text)
        if agent is None:
            die(f"{p} is not an agent definition (needs frontmatter with name and description)")
        digest = content_hash(*agent)
        p.write_text(set_stamp(text, stamp_value(cache), digest), encoding="utf-8")
        print(f"stamped    {p} ({stamp_value(cache)}, {digest})")
    return 0


def cmd_cache(args):
    cache = load_cache()
    if args.changed and not args.checked:
        die("--changed goes with --checked")
    if args.checked:
        text = CACHE.read_text(encoding="utf-8")
        day = today().isoformat()
        keys = ("checked", "version") if args.changed else ("checked",)
        for key in keys:
            text, n = re.subn(rf"^{key}:.*$", f"{key}: {day}", text, count=1, flags=re.M)
            if n != 1:
                die(f"could not update `{key}` in {CACHE}")
        CACHE.write_text(text, encoding="utf-8")
        cache = load_cache()
    print(f"cache      {CACHE}")
    print(f"version    {cache['version']}  (agents are stamped {stamp_value(cache)})")
    print(f"checked    {cache['checked']}  ({cache['age_days']} days ago, limit {STALE_DAYS})")
    print(f"stale      {'yes: refresh before reviewing (SKILL.md, Refresh)' if cache['stale'] else 'no'}")
    return 1 if cache["stale"] else 0


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("check", help="list agent definitions and their review status")
    c.add_argument("--staged", action="store_true", help="check agent files in the git index (pre-commit); only unreviewed or changed ones fail")
    c.add_argument("--all", action="store_true", help="every tracked or untracked, not ignored .md file in this repo (every .md below . outside git)")
    c.add_argument("--paths-only", action="store_true", help="print only the paths that need a review")
    c.add_argument("paths", nargs="*")
    s = sub.add_parser("stamp", help="record that these definitions were reviewed against the current cache")
    s.add_argument("paths", nargs="+")
    k = sub.add_parser("cache", help="show the guidance cache age, or record a refresh")
    k.add_argument("--checked", action="store_true", help="the sources were compared against the cache today")
    k.add_argument("--changed", action="store_true", help="and the guidance content changed (new version)")
    args = ap.parse_args(argv)
    return {"check": cmd_check, "stamp": cmd_stamp, "cache": cmd_cache}[args.cmd](args)


if __name__ == "__main__":
    sys.exit(main())
