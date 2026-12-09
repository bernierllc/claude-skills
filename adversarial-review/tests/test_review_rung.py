"""Run: python3 adversarial-review/tests/test_review_rung.py (CI: unittest discover)

Pins scripts/review-rung.py (the reviewer fallback chain state) and that SKILL.md tells agents to use it:
the rule lived only in pr-review-loop.md, which agents do not load, so they asked Matt about quota instead.
"""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SKILL = Path(__file__).resolve().parents[1]
TOOL = SKILL / "scripts" / "review-rung.py"


class ReviewRung(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.state = os.path.join(self.tmp.name, "review-rungs.json")

    def tearDown(self):
        self.tmp.cleanup()

    def rung(self, *args):
        env = {**os.environ, "REVIEW_RUNGS_FILE": self.state}
        return subprocess.run([sys.executable, str(TOOL), *args], capture_output=True, text=True, env=env)

    def test_chain_order_and_fallthrough(self):
        self.assertEqual(self.rung("next").stdout.strip(), "codex-local")
        self.rung("out", "codex-local", "--reason", "out of credits")
        self.assertEqual(self.rung("next").stdout.strip(), "cursor")
        self.rung("out", "cursor", "--reason", "usage limit", "--until", "2999-01-01T00:00:00Z")
        self.assertEqual(self.rung("next").stdout.strip(), "claude-sonnet")
        self.rung("out", "claude-sonnet", "--reason", "x")
        r = self.rung("next")
        self.assertEqual((r.returncode, r.stdout), (1, ""))

    def test_rung_returns_after_until_or_ok(self):
        self.rung("out", "codex-local", "--reason", "x", "--until", "2000-01-01T00:00:00Z")
        self.assertEqual(self.rung("next").stdout.strip(), "codex-local")
        self.rung("out", "codex-local", "--reason", "x")
        self.rung("ok", "codex-local")
        self.assertEqual(self.rung("next").stdout.strip(), "codex-local")
        self.assertEqual(json.load(open(self.state))["rungs"]["codex-local"]["status"], "available")

    def test_agy_is_never_a_rung_and_bad_dates_are_refused(self):
        self.assertNotEqual(self.rung("out", "agy", "--reason", "x").returncode, 0)
        self.assertNotEqual(self.rung("out", "cursor", "--reason", "x", "--until", "next week").returncode, 0)
        self.assertFalse(os.path.exists(self.state))

    def test_skill_tells_agents_to_use_it(self):
        doc = " ".join((SKILL / "SKILL.md").read_text(encoding="utf-8").split())
        self.assertIn("Pick primary with `scripts/review-rung.py next`; log refusals with `out <rung>` (see its `--help`)", doc)
        self.assertIn("Never ask Matt to\ntop up a quota or approve a fallback", self.rung("--help").stdout)


if __name__ == "__main__":
    unittest.main()
