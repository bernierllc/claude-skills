"""Shipped plan-labels files name no maintainer-specific org, person, repo or private path: any team installs this
skill. tests/ is excluded (same rule as review-gate's test of the same name)."""
import re
import unittest
from pathlib import Path

SKILL = Path(__file__).resolve().parents[1]
FORBIDDEN = re.compile(
    r"bernierllc|mattbernier|\bDoppler\b|Platform Ops|\bMatt\b|nevar|email_demo|/Users/|~/\.claude/references", re.IGNORECASE)


class NoMaintainerDefaults(unittest.TestCase):
    def test_shipped_files_are_generic(self):
        hits = []
        for p in sorted(SKILL.rglob("*")):
            if p.is_file() and "tests" not in p.relative_to(SKILL).parts:
                for n, line in enumerate(p.read_text(encoding="utf-8").splitlines(), 1):
                    if FORBIDDEN.search(line):
                        hits.append(f"{p.relative_to(SKILL)}:{n}: {line.strip()}")
        self.assertEqual(hits, [])


if __name__ == "__main__":
    unittest.main()
