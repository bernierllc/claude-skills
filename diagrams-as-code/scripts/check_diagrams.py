#!/usr/bin/env python3
# /// script
# requires-python = ">=3.9"
# dependencies = ["markdown-it-py>=3"]
# ///
"""Compile every Mermaid and D2 diagram in a repo and report each one that fails.

usage: check_diagrams.py [PATH ...]    (run with `uv run` or `pipx run` to get markdown-it-py)

Finds diagrams in standalone files (*.mmd, *.mermaid, *.d2) and in ```mermaid / ```d2 fences in
Markdown (*.md, *.mdx). Markdown is parsed as CommonMark (markdown-it-py), so fences in list items
and blockquotes count, while fences inside another code block, an indented code block or an HTML
comment do not. With no PATH, scans the whole repo the current directory is in: every file git
tracks plus untracked, not-ignored ones. This script's own test fixtures are skipped unless passed
explicitly. Each diagram is compiled with the real renderer (mmdc for Mermaid, d2 for D2) into a
temporary directory that is then deleted; standalone files compile at their own path and fenced D2
compiles from its Markdown file's directory, so D2 imports resolve. To keep an SVG, run the
renderer yourself (see SKILL.md).

Exit 0: every diagram compiled. 1: at least one failed (each failure names file:line and the
renderer's error). 2: usage error (a PATH that does not exist, no PATH outside a git repo,
markdown-it-py missing), or a renderer needed for a diagram that was found is not installed.
"""
from __future__ import annotations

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
RENDERERS = {
    "mermaid": ("mmdc", "npm install -g @mermaid-js/mermaid-cli"),
    "d2": ("d2", "brew install d2  (or: curl -fsSL https://d2lang.com/install.sh | sh -s --)"),
}


class UsageError(Exception):
    pass


def git(*args: str) -> bytes:
    # Bytes, not text mode: universal newlines would rewrite a \r at the end of a path.
    try:
        r = subprocess.run(["git", *args], capture_output=True)
    except OSError as e:
        raise UsageError(f"could not run git: {e}") from None
    if r.returncode != 0:
        raise UsageError(f"git {args[0]} failed: {os.fsdecode(r.stderr).strip()}")
    return r.stdout


def find_files(paths: list[str]) -> list[Path]:
    if paths:
        out: list[Path] = []
        for p in map(Path, paths):
            if not p.exists():
                raise UsageError(f"no such file or directory: {p}")
            out.extend(sorted(f for f in p.rglob("*") if f.is_file()) if p.is_dir() else [p])
        return out
    try:
        top = git("rev-parse", "--show-toplevel")
    except UsageError as e:
        raise UsageError(f"not in a git repo and no PATH given ({e})") from None
    root = Path(os.fsdecode(top[:-1] if top.endswith(b"\n") else top))  # only git's terminator: a path may end in a space
    listed = git("-C", str(root), "ls-files", "-z", "--cached", "--others", "--exclude-standard")
    files = (root / os.fsdecode(f) for f in listed.split(b"\0") if f)
    # A tracked file deleted in the working tree has nothing to check.
    return [f for f in files if f.is_file() and OWN_FIXTURES not in f.resolve().parents]


def extract(path: Path, md) -> list[tuple[str, int, str | None]]:
    """Return (lang, 1-based start line, source or None if the fence never closes) per diagram."""
    suffix = path.suffix.lower()
    if suffix in STANDALONE:
        return [(STANDALONE[suffix], 1, path.read_text(encoding="utf-8"))]
    if suffix not in MARKDOWN:
        return []
    text = path.read_text(encoding="utf-8")
    lines = re.split(r"\r\n?|\n", text)  # markdown-it's line breaks; splitlines() also splits on U+2028 etc.
    found: list[tuple[str, int, str | None]] = []
    for t in md.parse(text):
        lang = (t.info.split() or [""])[0].lower() if t.type == "fence" else ""
        if lang not in DIAGRAM_LANGS:
            continue
        start, end = t.map
        # CommonMark closes an unclosed fence at the end of its container; for a diagram that is a
        # broken document (the rest of the section became diagram text), so report it.
        # CommonMark closer: the fence character, at least as many as the opener, then only blanks.
        # shortcut: container prefix is stripped loosely (any leading blanks/>), so a 4+-space-indented
        # closer on a container's last line counts as closed; parse indentation if that ever matters.
        closer = re.escape(t.markup[0]) + "{%d,}[ \t]*" % len(t.markup)
        closed = end - start >= 2 and re.fullmatch(closer, lines[end - 1].lstrip(" \t>")) is not None
        found.append((lang, start + 1, t.content if closed else None))
    return found


def compile_one(path: Path, lang: str, source: str, stage: Path) -> tuple[bool, str]:
    """Render into stage; returns (ok, renderer output).

    ok needs exit 0 and at least one non-empty SVG: a D2 file with layers, scenarios or steps
    writes a directory of boards (with or without a root index.svg) instead of one file.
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
    rendered = any(f.is_file() and f.stat().st_size > 0 for f in stage.rglob("*.svg"))
    if r.returncode != 0 or not rendered:
        return False, (text if r.returncode != 0 else "") or f"{cmd[0]} exited {r.returncode} without writing an SVG"
    return True, text


def shown(path: Path) -> str:
    try:
        return os.path.relpath(path)
    except ValueError:  # Windows: path on another drive than the current directory
        return str(path.resolve())


def main() -> int:
    args = sys.argv[1:]
    if any(a in ("-h", "--help") for a in args):
        print(__doc__)
        return 0
    try:
        from markdown_it import MarkdownIt
    except ImportError:
        print("check_diagrams: needs markdown-it-py; run with `uv run` or `pipx run`, "
              "or `pip install markdown-it-py`", file=sys.stderr)
        return 2
    md = MarkdownIt("commonmark")
    try:
        diagrams = [(f, *d) for f in find_files(args) for d in extract(f, md)]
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
        where = f"{shown(path)}:{line}"
        if source is None:
            print(f"FAIL {where} ({lang}): unclosed code fence")
            failures += 1
            continue
        with tempfile.TemporaryDirectory(prefix="diagram-") as tmp:
            ok, text = compile_one(path, lang, source, Path(tmp))
        if ok:
            print(f"ok   {where} ({lang})")
            continue
        failures += 1
        # mmdc ends with a JS stack trace (frames end in file.js:line:col); the parse error is above it.
        msg = [l for l in text.splitlines() if l.strip() and not re.search(r"\.m?js:\d+:\d+\)?$", l)]
        print(f"FAIL {where} ({lang}):\n  " + "\n  ".join(msg[:8]))
    print(f"check_diagrams: {len(diagrams) - failures}/{len(diagrams)} diagrams compiled")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
