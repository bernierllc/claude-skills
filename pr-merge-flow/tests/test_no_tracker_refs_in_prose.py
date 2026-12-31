"""Run: python3 pr-merge-flow/tests/test_no_tracker_refs_in_prose.py  (exits non-zero on a stray tracker reference).

Grep closure (1.11.15, tightened 1.11.16, simplified 1.11.17, waiver data removed 1.12.0): this skill is shared, so its prose and block messages name
roles ("the billing waiver", "the waiver's tracking issue", "the claude-skills project manager"), never one maintainer's
issue numbers.

Every line of SKILL.md, scripts/*.py and *.json is scanned. The only exceptions are the DATA block in ALLOWED: the marker
text the guard matches byte for byte (`not-green-ok: ask#463 <comment> <decision>` and the constant that holds it), and the
comment URL that sources a verbatim Matt or agent quote. Each exception is the exact three lines (the line before, the
citation line, the line after) and the exact text stripped from the citation line. It applies only where all three lines
match whole, as many times as it is listed, and the rest of the citation line is still scanned. So text appended to the
line, prose reworded on either neighbouring line, a copy somewhere else, or a tracker URL used as a logging instruction all
un-exempt the citation or add a hit, and the scan fails. Tests pin the marker data too and are not scanned.
"""
import re
import sys
import unittest
from collections import Counter
from pathlib import Path

SKILL = Path(__file__).resolve().parent.parent
# ask#463, Ask #463, issue 384, Issue: 384, issues/384, issue-384, in any case. PR and review citations such as
# claude-skills#90 are not tracker issues and stay out of scope.
TRACKER_REF = re.compile(r"\bask[ \t]*#|\bissues?\b[ \t/:#-]*\d+", re.IGNORECASE)  # [ \t], never \s: stays on one line
# one line break with its quote, backslash and comment residue: `"issue "` + newline + `"463"`, `issue \\` + newline + `463`
# only a break with text on both sides: a blank or whitespace-only line is a paragraph break and is not joined
WRAP_BREAK = re.compile(r"""(?<!\n)["']?[ \t]*\\?\n(?![ \t]*\n)[ \t]*(?:\#[ \t]+)?["']?""")
# No exceptions remain: the waiver data that needed them was retired in 1.12.0 (claude-skills#270).
ALLOWED = ()

def scan(texts, allowed=ALLOWED):
    """texts: {relative path: file text}. Returns "path:line: text" for every tracker reference not covered by an entry."""
    budget = Counter(e[:4] for e in allowed)
    strip = {e[:4]: e[4] for e in allowed}
    found = []
    for rel, text in texts.items():
        lines = text.splitlines()
        kept = []
        for i, line in enumerate(lines):
            if not TRACKER_REF.search(line):
                kept.append(line)
                continue
            key = (rel, lines[i - 1] if i else None, line, lines[i + 1] if i + 1 < len(lines) else None)
            if budget[key] > 0:
                budget[key] -= 1
                for s in strip[key]:
                    line = line.replace(s, "", 1)
                if not TRACKER_REF.search(line):
                    kept.append("")  # a blank line, so the lines around an exempt line are not joined
                    continue
            found.append(f"{rel}:{i + 1}: {line.strip()[:120]}")
        # A reference hard-wrapped over a line break ("issue" / "463", or a split string literal) matches on no single
        # line, so scan the text with each single line break joined. Blank lines are kept, so paragraphs are not glued.
        # `kept` holds no per-line match, so any match here spans a break.
        # A sentence that ends in "issue" and wraps onto a number is indistinguishable from a split reference: reword it.
        joined = WRAP_BREAK.sub(" ", "\n".join(kept))
        for m in TRACKER_REF.finditer(joined):
            found.append(f"{rel}: tracker reference wrapped across lines: ...{joined[max(m.start() - 30, 0):m.end() + 10]}")
    return found


def scanned_texts():
    paths = [SKILL / "SKILL.md", *sorted((SKILL / "scripts").glob("*.py")), *sorted(SKILL.glob("*.json"))]
    return {p.relative_to(SKILL).as_posix(): p.read_text() for p in paths}


class NoTrackerRefsInProse(unittest.TestCase):
    def test_no_stray_refs(self):
        self.assertEqual(scan(scanned_texts()), [], "tracker reference outside the listed exceptions: reword to a role")

    def test_scan_catches_prose(self):
        self.assertTrue(TRACKER_REF.search("the PM logs it on issue 463"))
        self.assertTrue(TRACKER_REF.search("per ask#463"))
        self.assertTrue(TRACKER_REF.search("my-tracker issue 479 comment 1"))
        self.assertTrue(TRACKER_REF.search("https://github.com/my-org/my-tracker/issues/479"))
        for spelling in ("Issue 384", "ISSUE 384", "ask #463", "Ask#463", "issue-384", "issue: 384", "issue  384"):
            self.assertTrue(TRACKER_REF.search(f"log it on {spelling}"), spelling)
        for fine in ("PR #178", "claude-skills#90", "the issue is fixed", "see #478 quoted"):
            self.assertFalse(TRACKER_REF.search(fine), fine)

    def test_reference_wrapped_across_lines_fails(self):
        for prose in ("the PM logs it on issue\n463", "the PM logs it on ask\n#463"):
            hits = scan({"SKILL.md": prose}, allowed=())
            self.assertEqual(len(hits), 1, hits)
            self.assertIn("wrapped across lines", hits[0])

    def test_url_as_logging_instruction_fails(self):
        for url in ("https://github.com/my-org/my-tracker/issues/479",
                    "https://github.com/my-org/my-tracker/issues/463#issuecomment-1"):
            self.assertEqual(len(scan({"SKILL.md": f"the PM logs it on {url}"}, allowed=())), 1, url)

    def test_wrap_scan_has_no_false_positives_and_sees_split_literals(self):
        for prose in ("see the issue\n\n42 things", "issue\n   \n463"):  # paragraph breaks are not joined
            self.assertEqual(scan({"x.md": prose}, allowed=()), [], prose)
        for split in ('x = "issue "\n    "463"', "y = 'ask'\n    '#463'", "issue \\\n463"):
            hits = scan({"x.py": split}, allowed=())
            self.assertEqual(len(hits), 1, (split, hits))


if __name__ == "__main__":
    sys.exit(0 if unittest.main(exit=False).result.wasSuccessful() else 1)
