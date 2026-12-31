"""Run: python3 pr-merge-flow/tests/test_no_tracker_refs_in_prose.py  (exits non-zero on a stray tracker reference).

Grep closure (1.11.15, tightened 1.11.16, simplified 1.11.17): this skill is shared, so its prose and block messages name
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
MARKER_TEXT = "ask#463 8013193245 8016600761"

# (file under pr-merge-flow/, line before, citation line, line after, exact text stripped from the citation line)
ALLOWED = (
    ('SKILL.md',
     'exist to move jobs off those runners, so they cannot go green first. Matt decided this in session ("A is my',
     'decision.", https://github.com/bernierllc/nevar-platform-ops/issues/463#issuecomment-8016600761, approving',
     'https://github.com/bernierllc/nevar-platform-ops/issues/463#issuecomment-8013193245; the two ids in the marker).',
     ('https://github.com/bernierllc/nevar-platform-ops/issues/463#issuecomment-8016600761',)),
    ('SKILL.md',
     'decision.", https://github.com/bernierllc/nevar-platform-ops/issues/463#issuecomment-8016600761, approving',
     'https://github.com/bernierllc/nevar-platform-ops/issues/463#issuecomment-8013193245; the two ids in the marker).',
     "Only the repo's project manager (PM) uses it, and only on a PR `ubicloud_pr` accepts (below). The PM ends the merge command with a real shell comment (not a quoted string, not an argument), either trailing or on its own second line:",
     ('https://github.com/bernierllc/nevar-platform-ops/issues/463#issuecomment-8013193245',)),
    ('SKILL.md',
     '```',
     'gh pr merge <n> -R <owner>/<repo> --squash --match-head-commit <sha> # not-green-ok: ask#463 8013193245 8016600761 <sha>',
     '```',
     ('ask#463 8013193245 8016600761',)),
    ('SKILL.md',
     '("Option 1, allow --admin for those five PRs",',
     'https://github.com/bernierllc/nevar-platform-ops/issues/463#issuecomment-8018266995), and later, after Platform Ops put',
     'two scope questions to him: "You have my approval to do the needful to get this working, then to get it secure. Do what',
     ('https://github.com/bernierllc/nevar-platform-ops/issues/463#issuecomment-8018266995',)),
    ('SKILL.md',
     'two scope questions to him: "You have my approval to do the needful to get this working, then to get it secure. Do what',
     'you need to do." (https://github.com/bernierllc/nevar-platform-ops/issues/463#issuecomment-8019777559, comment id',
     '8019777559). That comment names neither question and picks no option. 1.11.0 follows the narrow reading Platform Ops and',
     ('https://github.com/bernierllc/nevar-platform-ops/issues/463#issuecomment-8019777559',)),
    ('SKILL.md',
     'gh pr merge <n> -R bernierllc/<repo> --squash --match-head-commit <sha> --admin',
     '# not-green-ok: ask#463 8013193245 8016600761 <sha>',
     '```',
     ('ask#463 8013193245 8016600761',)),
    ('SKILL.md',
     'moves its head, so the entry stops matching until a new release names the new sha. The table holds 15 PRs. 1.11.4 added the 14 held `ci/ubicloud-runners` PRs into main (the held PRs, one entry each),',
     "each at its head, per the program manager's ruling work:ubicloud-rollout-finish (https://github.com/bernierllc/nevar-platform-ops/issues/479#issuecomment-8055038977,",
     'quoting Matt: "Let\'s get the rest of the runners wrapped up, moved over to ubicloud please."). The 1.11.3 entry (1.11.3',
     ('https://github.com/bernierllc/nevar-platform-ops/issues/479#issuecomment-8055038977',)),
    ('SKILL.md',
     '(head branch `ci/ubicloud-runners`, which carries the review-gate 5.4.1 re-vendor that main needs before any agent merge',
     "there passes review-gate's vendored-skill check), named in the program manager's recorded ruling (https://github.com/bernierllc/nevar-platform-ops/issues/384#issuecomment-8050713584), which quotes Matt on #478:",
     '"For #478, the nevar service template - we are a go on moving that',
     ('https://github.com/bernierllc/nevar-platform-ops/issues/384#issuecomment-8050713584',)),
    ('SKILL.md',
     "sha equal to the live head, no `--auto`, and the 2026-12-31 expiry. Basis: the program manager's ruling work:hub-runner-revendor",
     '(https://github.com/bernierllc/nevar-platform-ops/issues/479#issuecomment-8059504641), which reads Matt\'s "You are approved to do what you need to do to get the',
     'repos working on ubicloud" and "roll this out to all the repos" as covering these PRs and logs that reading as owed to',
     ('https://github.com/bernierllc/nevar-platform-ops/issues/479#issuecomment-8059504641',)),
    ('scripts/pr-guard.py',
     '# not_green once those PRs have merged.',
     'NOT_GREEN_REASON = "ask#463 8013193245 8016600761"  # unchanged in 1.11.0, so a PM\'s existing marker still works',
     'NOT_GREEN_BASE = "staging"',
     ('ask#463 8013193245 8016600761',)),
    ('scripts/pr-guard.py',
     "# 1.11.5: head branches covered on a NOT_GREEN_BASE (staging) base only, never main. Basis: the program manager's ruling",
     '# work:hub-runner-revendor at https://github.com/bernierllc/nevar-platform-ops/issues/479#issuecomment-8059504641 item 2, which reads Matt\'s "You are approved',
     '# to do what you need to do to get the repos working on ubicloud" and "roll this out to all the repos" as covering the',
     ('https://github.com/bernierllc/nevar-platform-ops/issues/479#issuecomment-8059504641',)),
    ('scripts/pr-guard.py',
     "# re-vendor that main needs before any agent merge there passes review-gate's vendored-skill check). Basis: the program",
     '# manager\'s recorded ruling (https://github.com/bernierllc/nevar-platform-ops/issues/384#issuecomment-8050713584), quoting Matt on #478: "For #478, the nevar service',
     '# template - we are a go on moving that forward. Do the needful to keep that moving forward." (her reading: the prerequisite',
     ('https://github.com/bernierllc/nevar-platform-ops/issues/384#issuecomment-8050713584',)),
    ('scripts/pr-guard.py',
     "# 1.11.4: the 14 held main-based ci/ubicloud-runners PRs, each at its head as of 2026-12-25 03:48Z. Basis: the program manager's",
     '# ruling work:ubicloud-rollout-finish at https://github.com/bernierllc/nevar-platform-ops/issues/479#issuecomment-8055038977, quoting Matt: "Let\'s get the',
     '# rest of the runners wrapped up, moved over to ubicloud please." Every other main-based PR stays out until a ruling names',
     ('https://github.com/bernierllc/nevar-platform-ops/issues/479#issuecomment-8055038977',)),
)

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

    def test_allowlist_is_real(self):
        # every listed block is still in its file as three consecutive lines, so none is dead, and the guard still
        # matches the marker
        texts = scanned_texts()
        for rel, before, line, after, _ in ALLOWED:
            self.assertIn("\n".join((before, line, after)), texts[rel], f"{rel}: listed block is gone: {line[:80]}")
        seen = {}
        for e in ALLOWED:
            self.assertEqual(seen.setdefault(e[:4], e[4]), e[4], f"{e[0]}: one block listed with two strips")
        self.assertIn(f'NOT_GREEN_REASON = "{MARKER_TEXT}"', texts["scripts/pr-guard.py"])

    def test_scan_catches_prose(self):
        self.assertTrue(TRACKER_REF.search("the PM logs it on issue 463"))
        self.assertTrue(TRACKER_REF.search("per ask#463"))
        self.assertTrue(TRACKER_REF.search("my-tracker issue 479 comment 1"))
        self.assertTrue(TRACKER_REF.search("https://github.com/my-org/my-tracker/issues/479"))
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
        for url in ("https://github.com/my-org/my-tracker/issues/479",
                    "https://github.com/my-org/my-tracker/issues/463#issuecomment-1"):
            hits = self._mutated("SKILL.md", "the PM logs it on the waiver's tracking issue", f"the PM logs it on {url}")
            self.assertEqual(len(hits), 1, hits)

    def test_prose_next_to_a_citation_fails(self):
        # rewording the line before or after any listed citation to a logging instruction un-exempts that citation
        for rel, before, line, after, _ in ALLOWED:
            instruction = "the PM logs every waived check on that comment"
            for old, new in (("\n".join((before, line)), "\n".join((instruction, line))),
                             ("\n".join((line, after)), "\n".join((line, instruction)))):
                hits = self._mutated(rel, old, new)
                self.assertTrue(hits and all(rel in h for h in hits), (rel, new, hits))

    def test_reference_wrapped_across_lines_fails(self):
        for old, new in (
            ("the PM logs it on the waiver's tracking issue", "the PM logs it on issue\n463"),
            ("the PM logs it on the waiver's tracking issue", "the PM logs it on ask\n#463"),
        ):
            hits = self._mutated("SKILL.md", old, new)
            self.assertEqual(len(hits), 1, hits)
            self.assertIn("wrapped across lines", hits[0])

    def test_wrap_scan_has_no_false_positives_and_sees_split_literals(self):
        for prose in ("see the issue\n\n42 things", "issue\n   \n463"):  # paragraph breaks are not joined
            self.assertEqual(scan({"x.md": prose}, allowed=()), [], prose)
        for split in ('x = "issue "\n    "463"', "y = 'ask'\n    '#463'", "issue \\\n463"):
            hits = scan({"x.py": split}, allowed=())
            self.assertEqual(len(hits), 1, (split, hits))

    def test_exempt_line_copied_elsewhere_fails(self):
        texts = scanned_texts()
        line = next(e[2] for e in ALLOWED if e[2].startswith("# not-green-ok: " + MARKER_TEXT))
        texts["SKILL.md"] += "\n" + line + "\n"
        hits = scan(texts)
        self.assertEqual(len(hits), 1, hits)


if __name__ == "__main__":
    sys.exit(0 if unittest.main(exit=False).result.wasSuccessful() else 1)
