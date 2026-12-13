#!/usr/bin/env bash
# Selftest for check_diagrams.py. Needs mmdc and d2. Exits non-zero naming the first broken case.
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
check="$here/check_diagrams.py"
for t in mmdc d2 git; do command -v "$t" >/dev/null || { echo "selftest: $t not installed (see SKILL.md Install)" >&2; exit 2; }; done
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
# Good fixtures compile, including list-item and blockquote fences, D2 imports, D2 layers, and two
# names that differ only in characters a flat file name would squash.
expect 0 "" -- python3 "$check" fixtures/good
# Each bad fixture fails with exit 1 at the diagram's own file:line (a crash would not match).
expect 1 "FAIL fixtures/bad/broken.d2:1 (d2)" -- python3 "$check" fixtures/bad/broken.d2
expect 1 "FAIL fixtures/bad/doc.md:3 (mermaid)" -- python3 "$check" fixtures/bad/doc.md
expect 1 "FAIL fixtures/bad/list-item.md:3 (mermaid)" -- python3 "$check" fixtures/bad/list-item.md
expect 1 "FAIL fixtures/bad/not-a-close.md:1 (mermaid)" -- python3 "$check" fixtures/bad/not-a-close.md
# The ```mermaid inside the ````markdown example is not checked: 2 diagrams in containers.md, not 3.
expect 0 "2/2 diagrams compiled" -- python3 "$check" fixtures/good/containers.md

# --render-to mirrors source paths, keeps both colliding names and writes layers as a directory.
expect 0 "" -- python3 "$check" --render-to "$tmp/svg" fixtures/good
for f in doc.md-L3.svg doc.md-L8.svg seq.mmd.svg deploy.d2.svg containers.md-L5.svg containers.md-L12.svg \
  imports/main.d2.svg imports/lib.d2.svg imports/doc.md-L3.svg "names/a b.d2.svg" names/a_b.d2.svg \
  layers.d2/index.svg layers.d2/detail.svg; do
  [ -s "$tmp/svg/fixtures/good/$f" ] || fail "missing render $f; got:"$'\n'"$(cd "$tmp/svg" && find . -type f)"
done

# Usage errors exit 2: a PATH that does not exist, and no PATH outside a git repo.
expect 2 "no such file" -- python3 "$check" fixtures/does-not-exist
mkdir "$tmp/nogit"; (cd "$tmp/nogit" && GIT_CEILING_DIRECTORIES="$tmp" expect 2 "not in a git repo" -- python3 "$check")

# No PATH: scans the whole repo from a subdirectory, and skips tracked files deleted from disk.
repo="$tmp/repo"; mkdir -p "$repo/sub"; cp fixtures/bad/doc.md "$repo/broken.md"; cp fixtures/good/seq.mmd "$repo/gone.mmd"
git -C "$repo" init -q && git -C "$repo" add -A && git -C "$repo" -c user.name=t -c user.email=t@t commit -qm t
rm "$repo/gone.mmd"
(cd "$repo/sub" && expect 1 "FAIL ../broken.md:3" -- python3 "$check")

# A renderer that fails without useful output is a failure, never an ok.
mkdir "$tmp/bin"; printf '#!/bin/sh\necho " "\nexit 3\n' > "$tmp/bin/d2"; chmod +x "$tmp/bin/d2"
PATH="$tmp/bin:$PATH" expect 1 "d2 exited 3" -- python3 "$check" fixtures/good/deploy.d2
echo "selftest: ok"
