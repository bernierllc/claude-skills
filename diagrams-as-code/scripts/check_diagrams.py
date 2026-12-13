#!/usr/bin/env python3
"""Compile every Mermaid and D2 diagram in a repo and fail on the first broken one.

usage: check_diagrams.py [--render-to DIR] [PATH ...]

Finds diagrams in standalone files (*.mmd, *.mermaid, *.d2) and in fenced ```mermaid / ```d2
blocks inside Markdown (*.md, *.mdx). With no PATH, scans the files git tracks in the current repo
(plus untracked, not-ignored ones). Each diagram is compiled with the real renderer (mmdc for
Mermaid, d2 for D2), so "it renders" means the same thing here as on the docs site.

--render-to DIR  also keep the rendered SVGs in DIR (one per diagram), for hosts that cannot render
                 the source (D2 on GitHub, slides, PDFs).

Exit 0: every diagram compiled. 1: at least one failed (each failure names file:line and the
renderer's error). 2: usage error, or a renderer needed for a diagram that was found is not
installed (never reported as a pass).
"""
from __future__ import annotations

import argparse
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

STANDALONE = {".mmd": "mermaid", ".mermaid": "mermaid", ".d2": "d2"}
MARKDOWN = {".md", ".mdx"}
FENCE = re.compile(r"^(?P<indent>[ \t]*)(?P<tick>`{3,}|~{3,})[ \t]*(?P<lang>mermaid|d2)\b[^\n]*$")
RENDERERS = {
    "mermaid": ("mmdc", "npm install -g @mermaid-js/mermaid-cli"),
    "d2": ("d2", "brew install d2  (or: curl -fsSL https://d2lang.com/install.sh | sh -s --)"),
}


def find_files(paths: list[str]) -> list[Path]:
    if paths:
        out: list[Path] = []
        for p in map(Path, paths):
            out.extend(sorted(f for f in p.rglob("*") if f.is_file()) if p.is_dir() else [p])
        return out
    r = subprocess.run(
        ["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard"],
        capture_output=True, text=True,
    )
    if r.returncode != 0:
        sys.exit(f"check_diagrams: not in a git repo and no PATH given ({r.stderr.strip()})")
    return [Path(f) for f in r.stdout.split("\0") if f]


def extract(path: Path) -> list[tuple[str, int, str]]:
    """Return (lang, 1-based start line, source) for each diagram in the file."""
    suffix = path.suffix.lower()
    if suffix in STANDALONE:
        return [(STANDALONE[suffix], 1, path.read_text(encoding="utf-8"))]
    if suffix not in MARKDOWN:
        return []
    found, lines, i = [], path.read_text(encoding="utf-8").splitlines(), 0
    while i < len(lines):
        m = FENCE.match(lines[i])
        if not m:
            i += 1
            continue
        tick, start, body = m["tick"], i + 1, []
        i += 1
        while i < len(lines) and not lines[i].strip().startswith(tick):
            body.append(lines[i])
            i += 1
        if i == len(lines):
            # An unclosed fence is a broken document, not a diagram to skip.
            found.append((m["lang"], start, None))
        else:
            found.append((m["lang"], start, "\n".join(body) + "\n"))
        i += 1
    return found


def compile_one(lang: str, source: str, out_svg: Path) -> str | None:
    """Render to out_svg; return the renderer's error text on failure, else None."""
    with tempfile.TemporaryDirectory() as tmp:
        src = Path(tmp) / ("in.mmd" if lang == "mermaid" else "in.d2")
        src.write_text(source, encoding="utf-8")
        cmd = ["mmdc", "-q", "-i", str(src), "-o", str(out_svg)] if lang == "mermaid" \
            else ["d2", str(src), str(out_svg)]
        r = subprocess.run(cmd, capture_output=True, text=True)
        if r.returncode != 0 or not out_svg.exists() or out_svg.stat().st_size == 0:
            return (r.stderr or r.stdout or f"{cmd[0]} exited {r.returncode} without output").strip()
    return None


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("paths", nargs="*")
    ap.add_argument("--render-to", type=Path)
    args = ap.parse_args()

    diagrams = [(f, *d) for f in find_files(args.paths) for d in extract(f)]
    if not diagrams:
        print("check_diagrams: no Mermaid or D2 diagrams found")
        return 0

    missing = {lang for _, lang, _, _ in diagrams if shutil.which(RENDERERS[lang][0]) is None}
    if missing:
        for lang in sorted(missing):
            tool, hint = RENDERERS[lang]
            print(f"check_diagrams: {lang} diagrams found but `{tool}` is not installed: {hint}", file=sys.stderr)
        return 2

    out_dir = args.render_to or Path(tempfile.mkdtemp(prefix="diagrams-"))
    out_dir.mkdir(parents=True, exist_ok=True)
    failures = 0
    for n, (path, lang, line, source) in enumerate(diagrams):
        where = f"{path}:{line}"
        if source is None:
            print(f"FAIL {where} ({lang}): unclosed code fence")
            failures += 1
            continue
        name = re.sub(r"[^A-Za-z0-9._-]+", "_", f"{path}-L{line}") + ".svg"
        err = compile_one(lang, source, out_dir / name)
        if err:
            failures += 1
            # mmdc ends with a puppeteer stack trace; the parse error is above it.
            msg = [l for l in err.splitlines() if l.strip() and not l.lstrip().startswith("at ")]
            print(f"FAIL {where} ({lang}):\n  " + "\n  ".join(msg[:8]))
        else:
            print(f"ok   {where} ({lang})")
    if not args.render_to:
        shutil.rmtree(out_dir, ignore_errors=True)
    print(f"check_diagrams: {len(diagrams) - failures}/{len(diagrams)} diagrams compiled")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
