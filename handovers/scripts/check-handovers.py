#!/usr/bin/env python3
"""check-handovers: lint a repo's interim-build handovers (docs/handovers/*.md) and INTERIM markers.

Run from a consuming repo's lint or CI:  python3 -B <skill>/scripts/check-handovers.py [--root DIR]

Exit 0: no failures (open handovers are listed). Exit 1: failures, each naming its fix. Exit 2: usage error.
`--format json` prints the same result as JSON: the seam a later cross-repo ledger reads, one repo at a time.
Standard library only; it writes nothing to disk.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import subprocess
import sys
from pathlib import Path

sys.dont_write_bytecode = True

HANDOVER_DIR = "docs/handovers"
FIELDS = ("id", "service", "needs", "interim_seam", "marker", "trigger", "owner_plan", "replace_steps",
          "data_to_migrate", "delete_on_replace", "keep_green", "review_by", "status")
LIST_FIELDS = ("needs", "delete_on_replace", "keep_green")
STATUSES = ("open", "triggered", "replaced")
NAME = r"[A-Za-z0-9][A-Za-z0-9._-]*"
IFC_ID = re.compile(rf"^ifc:{NAME}/{NAME}#{NAME}$")
MARKER = re.compile(rf"INTERIM\((hov:{NAME})\)")
SKIP_DIRS = {".git", "node_modules", ".worktrees", ".venv", "venv", "__pycache__", "dist", "build"}
SKILL_DIR = Path(__file__).resolve().parent.parent  # the skill's own docs quote example markers


def parse_frontmatter(text):
    """The YAML subset handover files use: `key: scalar`, `key: [a, b]`, and `key:` followed by `- item` lines.
    Returns None when the file has no leading `---` block."""
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        return None
    out, key = {}, None
    for line in lines[1:]:
        if line.strip() == "---":
            return out
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        item = re.match(r"^\s*-(?:\s+(.*))?$", line)  # block items, indented or not
        if item and key is not None:
            if not isinstance(out[key], list):
                out[key] = []
            out[key].append(_scalar(item.group(1) or ""))
            continue
        m = re.match(r"^([A-Za-z_][A-Za-z0-9_]*):\s*(.*)$", line)
        if not m:
            continue
        key, raw = m.group(1), _strip_comment(m.group(2))
        if raw.startswith("[") and raw.endswith("]"):
            out[key] = [_scalar(v) for v in raw[1:-1].split(",") if v.strip()]
        else:
            out[key] = _scalar(raw)
    return None  # unterminated block


def _closing_quote(raw):
    """Index of the quote closing raw[0], honouring YAML's '' (single) and \\" (double) escapes; -1 if unclosed."""
    q, i = raw[0], 1
    while i < len(raw):
        if q == '"' and raw[i] == "\\":
            i += 2
            continue
        if raw[i] == q:
            if q == "'" and raw[i + 1:i + 2] == "'":
                i += 2
                continue
            return i
        i += 1
    return -1


def _strip_comment(raw):
    raw = raw.strip()
    if raw[:1] and raw[:1] in "'\"":
        end = _closing_quote(raw)
        return raw[:end + 1] if end > 0 else raw  # drop anything after the closing quote, e.g. `"open" # note`
    return re.sub(r"\s+#.*$", "", raw)  # YAML comments need whitespace before `#`; `ifc:a/b#Part` keeps its `#`


def _scalar(raw):
    raw = _strip_comment(raw)
    if len(raw) >= 2 and raw[0] == raw[-1] and raw[0] in "'\"":
        inner = raw[1:-1]
        return inner.replace("''", "'") if raw[0] == "'" else re.sub(r'\\(["\\])', r"\1", inner)  # only \" and \\; other escapes stay as written
    return raw


def repo_files(root):
    """Tracked plus untracked-not-ignored files when root is a git checkout; else a walk skipping vendored dirs."""
    try:
        r = subprocess.run(["git", "-C", str(root), "ls-files", "-z", "-co", "--exclude-standard"],
                           capture_output=True, check=True)
        # paths come back relative to root, also when root is a subdirectory of the checkout
        return [root / p for p in r.stdout.decode("utf-8", "replace").split("\0") if p]
    except (OSError, subprocess.CalledProcessError) as e:
        # not a git checkout (or no git): fall back to walking the tree, which is complete if slower
        print(f"check-handovers: git ls-files unavailable ({e.__class__.__name__}); walking {root}", file=sys.stderr)
    found = []
    for d, dirs, files in os.walk(root):
        dirs[:] = [x for x in dirs if x not in SKIP_DIRS]
        found.extend(Path(d) / f for f in files)
    return found


def read_text(path):
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except (IsADirectoryError, FileNotFoundError):
        return None  # a listed path that is gone or a submodule dir holds no marker


def check(root, today):
    root = root.resolve()
    hdir = root / HANDOVER_DIR
    failures, handovers, by_id = [], [], {}

    def fail(where, problem, fix):
        failures.append({"file": where, "problem": problem, "fix": fix})

    for path in sorted(hdir.glob("*.md")) if hdir.is_dir() else []:
        rel = path.relative_to(root).as_posix()
        if path.name.lower() == "readme.md":
            continue
        fm = parse_frontmatter(path.read_text(encoding="utf-8"))
        if fm is None:
            fail(rel, "no frontmatter block", "start the file with a `---` frontmatter block holding every handover field")
            continue
        h = {"file": rel, **{k: fm.get(k) for k in FIELDS}}
        handovers.append(h)
        for k in FIELDS:
            v = fm.get(k)
            if v in (None, "", []):
                fail(rel, f"field `{k}` is missing or empty", f"add `{k}:` to the frontmatter (see the handovers skill for its meaning)")
            elif k in LIST_FIELDS and not isinstance(v, list):
                fail(rel, f"field `{k}` is not a list", f"write `{k}: [item, ...]`")
            elif k not in LIST_FIELDS and not isinstance(v, str):
                fail(rel, f"field `{k}` is a list, not a single value", f"write `{k}: <value>` on one line")
        fm = {k: (v if (k in LIST_FIELDS) == isinstance(v, list) else None) for k, v in fm.items()}  # wrong-typed fields failed above
        slug = path.stem
        hid, service = fm.get("id"), fm.get("service")
        if hid:
            by_id[hid] = h
        if isinstance(service, str) and service and hid != f"hov:{service}-{slug}":
            fail(rel, f"id `{hid}` does not match service `{service}` and file name `{slug}`",
                 f"set `id: hov:{service}-{slug}`, or rename the file so its name is the slug after `hov:{service}-`")
        if hid and fm.get("marker") != f"INTERIM({hid})":
            fail(rel, f"marker `{fm.get('marker')}` does not match id `{hid}`", f"set `marker: INTERIM({hid})`")
        for n in fm.get("needs") if isinstance(fm.get("needs"), list) else []:
            if not IFC_ID.match(n):
                fail(rel, f"`needs` entry `{n}` is not an interface part id",
                     "name each needed part as `ifc:<ctx>/<name>#<Part>`, as the service's interface spec publishes it")
        status = fm.get("status")
        if status and status not in STATUSES:
            fail(rel, f"status `{status}` is not one of {', '.join(STATUSES)}", "set `status:` to open, triggered or replaced")
        review_by = fm.get("review_by")
        if review_by:
            try:
                due = dt.date.fromisoformat(review_by)
            except ValueError:
                fail(rel, f"review_by `{review_by}` is not a YYYY-MM-DD date", "set `review_by:` to a date such as 2027-03-01")
            else:
                if status == "open" and due < today:
                    fail(rel, f"review_by {review_by} has passed on an open handover",
                         "check the trigger with the service owner, then set a new `review_by:` date, or replace the interim")
        seam = fm.get("interim_seam")
        if status in ("open", "triggered") and isinstance(seam, str) and seam and hid:
            text = read_text(root / seam)
            if text is None:
                fail(rel, f"interim_seam `{seam}` does not exist", "point `interim_seam:` at the one module that holds the interim")
            elif f"INTERIM({hid})" not in text:
                fail(rel, f"interim_seam `{seam}` has no `INTERIM({hid})` marker",
                     f"add a comment `INTERIM({hid})` at the top of {seam}")

    for path in repo_files(root):
        if hdir in path.parents or SKILL_DIR in path.parents:
            continue
        text = read_text(path)
        if not text or "INTERIM(hov:" not in text:
            continue
        rel = path.relative_to(root).as_posix()
        for mid in sorted(set(MARKER.findall(text))):
            h = by_id.get(mid)
            if h is None:
                fail(rel, f"marker `INTERIM({mid})` names no handover file",
                     f"add {HANDOVER_DIR}/<slug>.md with `id: {mid}`, or remove the marker if the interim is gone")
            elif h.get("status") == "replaced":
                fail(rel, f"marker `INTERIM({mid})` is still here but {h['file']} says replaced",
                     "delete the interim code and its marker, or set the handover back to open")

    open_ = [h for h in handovers if h.get("status") == "open"]
    return {"root": str(root), "today": today.isoformat(), "open": open_, "handovers": handovers, "failures": failures}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--root", default=".", help="repo root (default: current directory)")
    ap.add_argument("--today", help="YYYY-MM-DD to judge review_by against (default: today, UTC)")
    ap.add_argument("--format", choices=("text", "json"), default="text")
    a = ap.parse_args(argv)
    try:
        today = dt.date.fromisoformat(a.today) if a.today else dt.datetime.now(dt.timezone.utc).date()
    except ValueError:
        ap.error(f"--today {a.today!r} is not YYYY-MM-DD")
    root = Path(a.root)
    if not root.is_dir():
        ap.error(f"--root {a.root!r} is not a directory")
    result = check(root, today)
    if a.format == "json":
        print(json.dumps(result, indent=2))
    else:
        print(f"check-handovers: {len(result['open'])} open handover(s)")
        for h in result["open"]:
            print(f"  {h['id']}  review_by {h['review_by']}  trigger: {h['trigger']}")
        for f in result["failures"]:
            print(f"FAIL {f['file']}: {f['problem']}. Fix: {f['fix']}")
    return 1 if result["failures"] else 0


if __name__ == "__main__":
    sys.exit(main())
