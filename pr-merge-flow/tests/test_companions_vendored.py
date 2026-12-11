"""Run: python3 pr-merge-flow/tests/test_companions_vendored.py  (exits non-zero when a companion script is missing).

Packaging gate: pr-guard.py and SKILL.md name companion scripts (scripts/<name>.py) that must ship in this skill's
scripts/ dir, because aec installs the skill directory and nothing else. 1.8.0 shipped without
check-guard-freshness.py. Scripts that live in other skills or in the user's home are not companions: only a
reference to a bare scripts/<name>.py with no path prefix before "scripts/" counts, plus Path(__file__).with_name().
"""
import re
import sys
import unittest
from pathlib import Path

SKILL = Path(__file__).resolve().parent.parent
SCRIPTS = SKILL / "scripts"
# a bare "scripts/x.py" or "`scripts/x.py`": not preceded by a path segment (skills/foo/scripts/x.py is elsewhere)
BARE = re.compile(r"(?<![\w./~-])scripts/([\w-]+\.py)")
SIBLING = re.compile(r"with_name\(\s*[\"']([\w-]+\.py)[\"']\s*\)")


def named_companions():
    guard = (SCRIPTS / "pr-guard.py").read_text()
    skill = (SKILL / "SKILL.md").read_text()
    names = set(BARE.findall(guard)) | set(SIBLING.findall(guard)) | set(BARE.findall(skill))
    return names - {"pr-guard.py"}


class CompanionsVendored(unittest.TestCase):
    def test_something_is_scanned(self):
        # the scan must find the freshness script, or the regexes rotted and the gate below proves nothing
        self.assertIn("check-guard-freshness.py", named_companions())

    def test_every_named_companion_ships(self):
        missing = sorted(n for n in named_companions() if not (SCRIPTS / n).is_file())
        self.assertEqual(missing, [], f"named by pr-guard.py or SKILL.md but absent from {SCRIPTS}: {missing}")


if __name__ == "__main__":
    sys.exit(0 if unittest.main(exit=False).result.wasSuccessful() else 1)
