#!/usr/bin/env bash
# Selftest for check_diagrams.py. Needs mmdc, d2, git, and uv or pipx (for markdown-it-py).
# Exits non-zero naming the first broken case.
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
check="$here/check_diagrams.py"
for t in mmdc d2 git; do command -v "$t" >/dev/null || { echo "selftest: $t not installed (see SKILL.md Install)" >&2; exit 2; }; done
if command -v uv >/dev/null; then run=(uv run -q "$check"); elif command -v pipx >/dev/null; then run=(pipx run "$check")
else echo "selftest: needs uv or pipx to run check_diagrams.py with markdown-it-py" >&2; exit 2; fi
tmp="$(mktemp -d)"; trap 'rm -rf "$tmp"' EXIT
fail() { echo "selftest: $*" >&2; exit 1; }
# expect <exit code> <text the output must contain or ""> -- <command...>
expect() {
  local want="$1" text="$2" got=0; shift 3
  out="$("$@" 2>&1)" || got=$?
  [ "$got" = "$want" ] || fail "expected exit $want, got $got: $*"$'\n'"$out"
  [ -z "$text" ] || grep -qF -- "$text" <<<"$out" || fail "expected '$text' in output of: $*"$'\n'"$out"
}

cd "$here"
# Good fixtures compile: list-item and blockquote fences, D2 imports, D2 boards with and without a
# root board. A ```mermaid inside a ````markdown example, an HTML comment or an indented code block
# is not a diagram, so 11 diagrams, not 14.
expect 0 "12/12 diagrams compiled" -- "${run[@]}" fixtures/good
expect 0 "no Mermaid or D2 diagrams found" -- "${run[@]}" fixtures/good/not-diagrams.md
# Each bad fixture fails with exit 1 at the diagram's own file:line (a crash would not match).
expect 1 "FAIL fixtures/bad/broken.d2:1 (d2)" -- "${run[@]}" fixtures/bad/broken.d2
expect 1 "FAIL fixtures/bad/doc.md:3 (mermaid)" -- "${run[@]}" fixtures/bad/doc.md
expect 1 "FAIL fixtures/bad/list-item.md:3 (mermaid)" -- "${run[@]}" fixtures/bad/list-item.md
expect 1 "FAIL fixtures/bad/not-a-close.md:1 (mermaid)" -- "${run[@]}" fixtures/bad/not-a-close.md
# The list closes the four-backtick example, so the broken top-level D2 fence after it is checked.
expect 1 "FAIL fixtures/bad/swallow.md:8 (d2)" -- "${run[@]}" fixtures/bad/swallow.md
# A tilde closer cannot carry an info string, so this fence never closes.
expect 1 "FAIL fixtures/bad/tilde-info.md:1 (d2)" -- "${run[@]}" fixtures/bad/tilde-info.md
# Indented four spaces, the last line is body text, not a closer.
expect 1 "FAIL fixtures/bad/indented-closer.md:1 (d2)" -- "${run[@]}" fixtures/bad/indented-closer.md
printf '```mermaid\nflowchart LR\n  A --> B\n' > "$tmp/unclosed.md"
expect 1 "unclosed code fence" -- "${run[@]}" "$tmp/unclosed.md"

# Usage errors exit 2: a PATH that does not exist, and no PATH outside a git repo.
expect 2 "no such file" -- "${run[@]}" fixtures/does-not-exist
mkdir "$tmp/nogit"; (cd "$tmp/nogit" && GIT_CEILING_DIRECTORIES="$tmp" expect 2 "not in a git repo" -- "${run[@]}")

# No PATH: scans the whole repo from a subdirectory (repo path ends in a space and a carriage
# return, which text-mode git output would rewrite), and skips tracked files deleted from disk.
repo="$tmp/repo "$'\r'; mkdir -p "$repo/sub"; cp fixtures/bad/doc.md "$repo/broken.md"; cp fixtures/good/seq.mmd "$repo/gone.mmd"
git -C "$repo" init -q && git -C "$repo" add -A && git -C "$repo" -c user.name=t -c user.email=t@t commit -qm t
rm "$repo/gone.mmd"
(cd "$repo/sub" && expect 1 "FAIL ../broken.md:3" -- "${run[@]}")

# A renderer that fails without useful output is a failure, never an ok.
mkdir "$tmp/bin"; printf '#!/bin/sh\necho " "\nexit 3\n' > "$tmp/bin/d2"; chmod +x "$tmp/bin/d2"
PATH="$tmp/bin:$PATH" expect 1 "d2 exited 3" -- "${run[@]}" fixtures/good/deploy.d2
# A renderer that exits 0 without writing an SVG is a failure too.
printf '#!/bin/sh\necho "success"\n' > "$tmp/bin/d2"
PATH="$tmp/bin:$PATH" expect 1 "without writing an SVG" -- "${run[@]}" fixtures/good/deploy.d2
echo "selftest: ok"
