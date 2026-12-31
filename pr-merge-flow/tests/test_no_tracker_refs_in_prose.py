"""Run: python3 pr-merge-flow/tests/test_no_tracker_refs_in_prose.py  (exits non-zero on a stray tracker reference).

Grep closure (1.11.15): this skill is shared, so its prose and block messages name roles ("the billing waiver", "the waiver's
tracking issue", "the claude-skills project manager"), never one maintainer's issue numbers. The only allowed hits in
SKILL.md and scripts/ are the marker DATA the guard matches byte for byte (the `not-green-ok: ask#463 <comment> <decision>`
marker text and the constant that holds it). Tests pin that data too and are not scanned. The cited comment URLs that
source a verbatim Matt quote are allowed too. The pattern also catches "issue <n>" and "issues/<n>" under any number.
"""
import re
import sys
import unittest
from pathlib import Path

SKILL = Path(__file__).resolve().parent.parent
TRACKER_REF = re.compile(r"ask#|\bissues?[ /]#?\d+")
# Marker data, matched whole-line-shape: the marker syntax shown in SKILL.md, and the reason constant in pr-guard.py.
ALLOWED_MARKER_DATA = (
    re.compile(r"# not-green-ok: ask#463 8013193245 8016600761 <sha>$"),
    re.compile(r'^NOT_GREEN_REASON = "ask#463 8013193245 8016600761"'),
)
# the cited source of a verbatim Matt or agent quote: a comment URL, kept so the quote stays checkable
QUOTE_SOURCE_URL = re.compile(r"https://github\.com/bernierllc/nevar-platform-ops/issues/\d+#issuecomment-\d+")
ALLOWED_QUOTES = ()  # (path, exact line) of any other verbatim quote that must keep a tracker reference


def stray_refs():
    found = []
    for path in [SKILL / "SKILL.md", *sorted((SKILL / "scripts").glob("*.py")), *sorted(SKILL.glob("*.json"))]:
        for n, line in enumerate(path.read_text().splitlines(), 1):
            if not TRACKER_REF.search(QUOTE_SOURCE_URL.sub("", line)):
                continue
            rel = path.relative_to(SKILL).as_posix()
            if any(p.search(line) for p in ALLOWED_MARKER_DATA) or (rel, line) in ALLOWED_QUOTES:
                continue
            found.append(f"{rel}:{n}: {line.strip()[:120]}")
    return found


class NoTrackerRefsInProse(unittest.TestCase):
    def test_no_stray_refs(self):
        self.assertEqual(stray_refs(), [], "tracker reference outside marker data: reword to a role")

    def test_marker_data_still_present(self):
        # the allowlist is real: the guard still matches the marker, so the exceptions are not dead
        guard = (SKILL / "scripts" / "pr-guard.py").read_text()
        self.assertIn('NOT_GREEN_REASON = "ask#463 8013193245 8016600761"', guard)

    def test_scan_catches_prose(self):
        self.assertTrue(TRACKER_REF.search("the PM logs it on issue 463"))
        self.assertTrue(TRACKER_REF.search("per ask#463"))
        self.assertTrue(TRACKER_REF.search("nevar-platform-ops issue 479 comment 1"))
        self.assertFalse(any(p.search("log it on ask#463") for p in ALLOWED_MARKER_DATA))
        url = "https://github.com/bernierllc/nevar-platform-ops/issues/479#issuecomment-1"
        self.assertFalse(TRACKER_REF.search(QUOTE_SOURCE_URL.sub("", url)))
        self.assertTrue(TRACKER_REF.search(QUOTE_SOURCE_URL.sub("", url + " and issue 463")))


if __name__ == "__main__":
    sys.exit(0 if unittest.main(exit=False).result.wasSuccessful() else 1)
