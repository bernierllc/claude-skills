"""Run: python3 pr-merge-flow/tests/test_no_tracker_refs_in_prose.py  (exits non-zero on a stray tracker reference).

Grep closure (1.11.15, tightened 1.11.16): this skill is shared, so its prose and block messages name roles ("the billing
waiver", "the waiver's tracking issue", "the claude-skills project manager"), never one maintainer's issue numbers.

The only exceptions are listed in ALLOWED_LINES, each as (file, the exact whole line, the exact text to strip from it):
the marker DATA the guard matches byte for byte (`not-green-ok: ask#463 <comment> <decision>` and the constant that holds
it), and the comment URL that sources a verbatim Matt or agent quote. A line is exempt only if it equals a listed line
exactly, each listed line is exempt as many times as it is listed, and only the listed text is stripped from it; the rest
of the line is still scanned. So text appended to an exempt line, an exempt line copied somewhere else, or a tracker URL
used as a logging instruction all fail. Tests pin the marker data too and are not scanned.
"""
import re
import sys
import unittest
from collections import Counter
from pathlib import Path

SKILL = Path(__file__).resolve().parent.parent
# ask#463, Ask #463, issue 384, Issue: 384, issues/384, issue-384, in any case. PR and review citations such as
# claude-skills#90 are not tracker issues and stay out of scope.
TRACKER_REF = re.compile(r"\bask\s*#|\bissues?\b[\s/:#-]*\d+", re.IGNORECASE)
MARKER_TEXT = "ask#463 8013193245 8016600761"
QUOTE_URL = "https://github.com/bernierllc/nevar-platform-ops/issues/463#issuecomment-8016600761"

# (file under pr-merge-flow/, exact line, exact text stripped from that line before scanning the rest of it)
ALLOWED_LINES = (
    ('SKILL.md',
     'decision.", https://github.com/bernierllc/nevar-platform-ops/issues/463#issuecomment-8016600761, approving',
     ('https://github.com/bernierllc/nevar-platform-ops/issues/463#issuecomment-8016600761',)),
    ('SKILL.md',
     'https://github.com/bernierllc/nevar-platform-ops/issues/463#issuecomment-8013193245; the two ids in the marker).',
     ('https://github.com/bernierllc/nevar-platform-ops/issues/463#issuecomment-8013193245',)),
    ('SKILL.md',
     'gh pr merge <n> -R <owner>/<repo> --squash --match-head-commit <sha> # not-green-ok: ask#463 8013193245 8016600761 <sha>',
     ('ask#463 8013193245 8016600761',)),
    ('SKILL.md',
     'https://github.com/bernierllc/nevar-platform-ops/issues/463#issuecomment-8018266995), and later, after Platform Ops put',
     ('https://github.com/bernierllc/nevar-platform-ops/issues/463#issuecomment-8018266995',)),
    ('SKILL.md',
     'you need to do." (https://github.com/bernierllc/nevar-platform-ops/issues/463#issuecomment-8019777559, comment id',
     ('https://github.com/bernierllc/nevar-platform-ops/issues/463#issuecomment-8019777559',)),
    ('SKILL.md',
     '# not-green-ok: ask#463 8013193245 8016600761 <sha>',
     ('ask#463 8013193245 8016600761',)),
    ('SKILL.md',
     "each at its head, per the program manager's ruling work:ubicloud-rollout-finish (https://github.com/bernierllc/nevar-platform-ops/issues/479#issuecomment-8055038977,",
     ('https://github.com/bernierllc/nevar-platform-ops/issues/479#issuecomment-8055038977',)),
    ('SKILL.md',
     "there passes review-gate's vendored-skill check), named in the program manager's recorded ruling (https://github.com/bernierllc/nevar-platform-ops/issues/384#issuecomment-8050713584), which quotes Matt on #478:",
     ('https://github.com/bernierllc/nevar-platform-ops/issues/384#issuecomment-8050713584',)),
    ('SKILL.md',
     '(https://github.com/bernierllc/nevar-platform-ops/issues/479#issuecomment-8059504641), which reads Matt\'s "You are approved to do what you need to do to get the',
     ('https://github.com/bernierllc/nevar-platform-ops/issues/479#issuecomment-8059504641',)),
    ('scripts/pr-guard.py',
     'NOT_GREEN_REASON = "ask#463 8013193245 8016600761"  # unchanged in 1.11.0, so a PM\'s existing marker still works',
     ('ask#463 8013193245 8016600761',)),
    ('scripts/pr-guard.py',
     '# work:hub-runner-revendor at https://github.com/bernierllc/nevar-platform-ops/issues/479#issuecomment-8059504641 item 2, which reads Matt\'s "You are approved',
     ('https://github.com/bernierllc/nevar-platform-ops/issues/479#issuecomment-8059504641',)),
    ('scripts/pr-guard.py',
     '# manager\'s recorded ruling (https://github.com/bernierllc/nevar-platform-ops/issues/384#issuecomment-8050713584), quoting Matt on #478: "For #478, the nevar service',
     ('https://github.com/bernierllc/nevar-platform-ops/issues/384#issuecomment-8050713584',)),
    ('scripts/pr-guard.py',
     '# ruling work:ubicloud-rollout-finish at https://github.com/bernierllc/nevar-platform-ops/issues/479#issuecomment-8055038977, quoting Matt: "Let\'s get the',
     ('https://github.com/bernierllc/nevar-platform-ops/issues/479#issuecomment-8055038977',)),
)


def scan(texts, allowed=ALLOWED_LINES):
    """texts: {relative path: file text}. Returns "path:line: text" for every tracker reference not covered by an entry."""
    budget = Counter((rel, line) for rel, line, _ in allowed)
    strip = {(rel, line): s for rel, line, s in allowed}
    found = []
    for rel, text in texts.items():
        for n, line in enumerate(text.splitlines(), 1):
            if not TRACKER_REF.search(line):
                continue
            if budget[(rel, line)] > 0:
                budget[(rel, line)] -= 1
                for s in strip[(rel, line)]:
                    line = line.replace(s, "", 1)
                if not TRACKER_REF.search(line):
                    continue
            found.append(f"{rel}:{n}: {line.strip()[:120]}")
    return found


def scanned_texts():
    paths = [SKILL / "SKILL.md", *sorted((SKILL / "scripts").glob("*.py")), *sorted(SKILL.glob("*.json"))]
    return {p.relative_to(SKILL).as_posix(): p.read_text() for p in paths}


class NoTrackerRefsInProse(unittest.TestCase):
    def test_no_stray_refs(self):
        self.assertEqual(scan(scanned_texts()), [], "tracker reference outside the listed exceptions: reword to a role")

    def test_allowlist_is_real(self):
        # every listed exception is still in its file, so none is dead, and the guard still matches the marker
        texts = scanned_texts()
        for rel, line, _ in ALLOWED_LINES:
            self.assertIn(line, texts[rel].splitlines(), f"{rel}: listed line is gone: {line[:80]}")
        seen = {}
        for rel, line, strip in ALLOWED_LINES:
            self.assertEqual(seen.setdefault((rel, line), strip), strip, f"{rel}: one line listed with two strips")
        self.assertIn(f'NOT_GREEN_REASON = "{MARKER_TEXT}"', texts["scripts/pr-guard.py"])

    def test_scan_catches_prose(self):
        self.assertTrue(TRACKER_REF.search("the PM logs it on issue 463"))
        self.assertTrue(TRACKER_REF.search("per ask#463"))
        self.assertTrue(TRACKER_REF.search("nevar-platform-ops issue 479 comment 1"))
        self.assertTrue(TRACKER_REF.search("https://github.com/bernierllc/nevar-platform-ops/issues/479"))
        for spelling in ("Issue 384", "ISSUE 384", "ask #463", "Ask#463", "issue-384", "issue: 384", "issue  384"):
            self.assertTrue(TRACKER_REF.search(f"log it on {spelling}"), spelling)
        for fine in ("PR #178", "claude-skills#90", "the issue is fixed", "see #478 quoted"):
            self.assertFalse(TRACKER_REF.search(fine), fine)

    def _mutated(self, rel, old, new):
        texts = scanned_texts()
        self.assertIn(old, texts[rel], "mutation target moved: update this test")
        texts[rel] = texts[rel].replace(old, new, 1)
        return scan(texts)

    def test_text_appended_to_marker_line_fails(self):
        marker = f'NOT_GREEN_REASON = "{MARKER_TEXT}"'
        hits = self._mutated("scripts/pr-guard.py", marker, marker + "  # see issue 384")
        self.assertEqual(len(hits), 1, hits)
        self.assertIn("issue 384", hits[0])

    def test_tracker_url_as_logging_instruction_fails(self):
        url = "https://github.com/bernierllc/nevar-platform-ops/issues/479"
        for old, new in (
            ("the PM logs it on the waiver's tracking issue", f"the PM logs it on {url}"),
            # a quote-source URL moved into an instruction, on a line that is not the listed one
            ("the PM logs it on the waiver's tracking issue", f"the PM logs it on {QUOTE_URL}"),
        ):
            hits = self._mutated("SKILL.md", old, new)
            self.assertEqual(len(hits), 1, hits)

    def test_exempt_line_copied_elsewhere_fails(self):
        texts = scanned_texts()
        line = next(e[1] for e in ALLOWED_LINES if e[1].startswith("# not-green-ok: " + MARKER_TEXT))
        texts["SKILL.md"] += "\n" + line + "\n"
        hits = scan(texts)
        self.assertEqual(len(hits), 1, hits)


if __name__ == "__main__":
    sys.exit(0 if unittest.main(exit=False).result.wasSuccessful() else 1)
