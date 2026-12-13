#!/usr/bin/env bash
# Selftest for check_diagrams.py: good fixtures pass, each bad fixture fails. Needs mmdc and d2.
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
for t in mmdc d2; do command -v "$t" >/dev/null || { echo "selftest: $t not installed (see SKILL.md Install)" >&2; exit 2; }; done
python3 "$here/check_diagrams.py" "$here/fixtures/good" >/dev/null || { echo "selftest: good fixtures failed" >&2; exit 1; }
for f in "$here"/fixtures/bad/*; do
  if python3 "$here/check_diagrams.py" "$f" >/dev/null 2>&1; then echo "selftest: $f should fail but passed" >&2; exit 1; fi
done
out="$(mktemp -d)"; python3 "$here/check_diagrams.py" --render-to "$out" "$here/fixtures/good" >/dev/null
[ "$(ls "$out"/*.svg | wc -l | tr -d ' ')" = 4 ] || { echo "selftest: expected 4 SVGs in $out" >&2; exit 1; }
echo "selftest: ok"
