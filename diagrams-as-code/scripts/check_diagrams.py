#!/usr/bin/env python3
"""Compile every Mermaid and D2 diagram in a repo and report each one that fails.

usage: check_diagrams.py [--render-to DIR] [PATH ...]

Finds diagrams in standalone files (*.mmd, *.mermaid, *.d2) and in fenced ```mermaid / ```d2
blocks inside Markdown (*.md, *.mdx), including fences inside list items and blockquotes; a fence
nested inside another code block (a Markdown example) is not a diagram. With no PATH, scans the
whole repo the current directory is in: every file git tracks plus untracked, not-ignored ones.
This script's own test fixtures are skipped unless passed explicitly. Each diagram is compiled with
the real renderer (mmdc for Mermaid, d2 for D2), so "it renders" means the same thing here as on
the docs site. Standalone files compile in place, and fenced D2 compiles from its Markdown file's
directory, so D2 imports resolve.

--render-to DIR  also keep the rendered SVGs in DIR, mirroring each source's path relative to the
                 current directory (doc.md-L12.svg, deploy.d2.svg). A D2 diagram with layers,
                 scenarios or steps renders to a directory of SVGs (index.svg plus one per board).

Exit 0: every diagram compiled. 1: at least one failed (each failure names file:line and the
renderer's error). 2: usage error (a PATH that does not exist, or no PATH outside a git repo), or
a renderer needed for a diagram that was found is not installed (never reported as a pass).
"""
from __future__ import annotations

import argparse
import hashlib
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

STANDALONE = {".mmd": "mermaid", ".mermaid": "mermaid", ".d2": "d2"}
MARKDOWN = {".md", ".mdx"}
DIAGRAM_LANGS = {"mermaid", "d2"}
OWN_FIXTURES = Path(__file__).resolve().parent / "fixtures"
# Container prefix (blockquote markers, then an optional list marker), then a fence opener.
# shortcut: a hand-rolled CommonMark subset (no lazy continuation lines, no fence closed by a
# shallower container); move to a real Markdown parser if docs need more than this.
OPEN = re.compile(
    r"^(?P<bq>(?:[ \t]{0,3}>[ \t]?)*)(?P<item>[ \t]*(?:(?:[-*+]|\d{1,9}[.)])[ \t]+)?)"
    r"(?P<fence>`{3,}|~{3,})(?P<info>.*)$"
)
RENDERERS = {
    "mermaid": ("mmdc", "npm install -g @mermaid-js/mermaid-cli"),
    "d2": ("d2", "brew install d2  (or: curl -fsSL https://d2lang.com/install.sh | sh -s --)"),
}


class UsageError(Exception):
    pass


def find_files(paths: list[str]) -> list[Path]:
    if paths:
        out: list[Path] = []
        for p in map(Path, paths):
            if not p.exists():
                raise UsageError(f"no such file or directory: {p}")
            out.extend(sorted(f for f in p.rglob("*") if f.is_file()) if p.is_dir() else [p])
        return out
    top = subprocess.run(["git", "rev-parse", "--show-toplevel"], capture_output=True, text=True)
    if top.returncode != 0:
        raise UsageError(f"not in a git repo and no PATH given ({top.stderr.strip()})")
    root = Path(top.stdout.strip())
    r = subprocess.run(
        ["git", "-C", str(root), "ls-files", "-z", "--cached", "--others", "--exclude-standard"],
        capture_output=True, text=True, check=True,
    )
    files = (root / f for f in r.stdout.split("\0") if f)
    # A tracked file deleted in the working tree has nothing to check.
    return [f for f in files if f.is_file() and OWN_FIXTURES not in f.resolve().parents]


def extract(path: Path) -> list[tuple[str, int, str | None]]:
    """Return (lang, 1-based start line, source or None if the fence never closes) per diagram."""
    suffix = path.suffix.lower()
    if suffix in STANDALONE:
        return [(STANDALONE[suffix], 1, path.read_text(encoding="utf-8"))]
    if suffix not in MARKDOWN:
        return []
    found: list[tuple[str, int, str | None]] = []
    lines, i = path.read_text(encoding="utf-8").splitlines(), 0
    while i < len(lines):
        m = OPEN.match(lines[i])
        if not m or (m["fence"][0] == "`" and "`" in m["info"]):
            i += 1
            continue
        lang = (m["info"].split() or [""])[0].lower()
        depth, indent = m["bq"].count(">"), len(m["item"].expandtabs(4))
        strip_bq = re.compile(r"^(?:[ \t]{0,3}>[ \t]?)" + "{%d}" % depth) if depth else None
        closer = re.compile(r"^[ \t]{0,3}" + re.escape(m["fence"][0]) + "{%d,}[ \t]*$" % len(m["fence"]))
        start, body, closed = i + 1, [], False
        i += 1
        while i < len(lines):
            line = lines[i]
            if strip_bq:
                line = strip_bq.sub("", line, count=1)
            if indent:
                line = re.sub(r"^ {0,%d}" % indent, "", line.expandtabs(4), count=1)
            i += 1
            if closer.match(line):
                closed = True
                break
            body.append(line)
        # Every fence is consumed whole, so a ```mermaid inside a ````markdown example is skipped.
        if lang in DIAGRAM_LANGS:
            # An unclosed diagram fence is a broken document, not a diagram to skip.
            found.append((lang, start, "\n".join(body) + "\n" if closed else None))
    return found


def compile_one(path: Path, lang: str, source: str, stage: Path) -> tuple[bool, str]:
    """Render into stage/out.svg (a file, or a directory stage/out/ for multi-board D2).

    Returns (ok, renderer output). Standalone files compile at their own path and fenced diagrams
    compile from stdin in the Markdown file's directory, so relative D2 imports resolve.
    """
    out = stage / "out.svg"
    standalone = path.suffix.lower() in STANDALONE
    src = str(path.resolve()) if standalone else "-"
    cmd = ["mmdc", "-q", "-i", src, "-o", str(out)] if lang == "mermaid" else ["d2", src, str(out)]
    try:
        r = subprocess.run(cmd, input=None if standalone else source, capture_output=True,
                           text=True, cwd=path.resolve().parent)
    except OSError as e:
        return False, f"could not run {cmd[0]}: {e}"
    text = (r.stderr or r.stdout).strip()
    rendered = (out.is_file() and out.stat().st_size > 0) or (stage / "out" / "index.svg").is_file()
    if r.returncode != 0 or not rendered:
        return False, text or f"{cmd[0]} exited {r.returncode} without writing {out.name}"
    return True, text


def destination(render_to: Path, path: Path, line: int) -> Path:
    """Where a diagram's SVG goes: the source path mirrored under render_to, unique per diagram."""
    rel = Path(os.path.relpath(path.resolve()))
    name = f"{rel.name}.svg" if path.suffix.lower() in STANDALONE else f"{rel.name}-L{line}.svg"
    if ".." in rel.parts:
        # Outside the current directory: flat name made unique by a hash of the absolute path.
        digest = hashlib.sha1(str(path.resolve()).encode()).hexdigest()[:8]
        return render_to / f"{digest}-{name}"
    return render_to / rel.parent / name


def publish(stage: Path, dest: Path) -> None:
    """Move a verified render from the staging dir to dest, replacing any older render there."""
    single = stage / "out.svg"
    src, target = (single, dest) if single.is_file() else (stage / "out", dest.with_suffix(""))
    for old in (dest, dest.with_suffix("")):
        if old.is_dir():
            shutil.rmtree(old)
        elif old.exists():
            old.unlink()
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.move(str(src), target)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("paths", nargs="*")
    ap.add_argument("--render-to", type=Path)
    args = ap.parse_args()

    try:
        diagrams = [(f, *d) for f in find_files(args.paths) for d in extract(f)]
    except UsageError as e:
        print(f"check_diagrams: {e}", file=sys.stderr)
        return 2
    if not diagrams:
        print("check_diagrams: no Mermaid or D2 diagrams found")
        return 0

    missing = {lang for _, lang, _, _ in diagrams if shutil.which(RENDERERS[lang][0]) is None}
    if missing:
        for lang in sorted(missing):
            tool, hint = RENDERERS[lang]
            print(f"check_diagrams: {lang} diagrams found but `{tool}` is not installed: {hint}", file=sys.stderr)
        return 2

    failures = 0
    for path, lang, line, source in diagrams:
        where = f"{os.path.relpath(path)}:{line}"
        if source is None:
            print(f"FAIL {where} ({lang}): unclosed code fence")
            failures += 1
            continue
        with tempfile.TemporaryDirectory(prefix="diagram-") as tmp:
            ok, text = compile_one(path, lang, source, Path(tmp))
            if ok and args.render_to:
                publish(Path(tmp), destination(args.render_to, path, line))
        if ok:
            print(f"ok   {where} ({lang})")
            continue
        failures += 1
        # mmdc ends with a puppeteer stack trace; the parse error is above it.
        msg = [l for l in text.splitlines() if l.strip() and not l.lstrip().startswith("at ")]
        print(f"FAIL {where} ({lang}):\n  " + "\n  ".join(msg[:8]))
    print(f"check_diagrams: {len(diagrams) - failures}/{len(diagrams)} diagrams compiled")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
