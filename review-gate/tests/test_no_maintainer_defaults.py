"""Shipped review-gate files carry no maintainer-specific default (SKILLS-GENERIC-1, 3.9.6).

Any user installs this skill, so its defaults (secret names, the App to create, setup steps) must be neutral.
One organization's App name, secret prefix or secret-store steps belong in that organization's own config.
Provenance notes (an incident's repo and PR number) and the skill names this repo ships are not defaults
and stay. tests/ is excluded: fixtures quote real repos on purpose.
"""
import re
import unittest
from pathlib import Path

SKILL = Path(__file__).resolve().parents[1]
FORBIDDEN = re.compile(
    r"bernierllc-gate-refresh|BERNIERLLC_|\bDoppler\b|Platform Ops|\bMatt\b|nevar\*", re.IGNORECASE)


class NoMaintainerDefaults(unittest.TestCase):
    def test_shipped_files_name_no_maintainer_setup(self):
        hits = []
        for path in sorted(SKILL.rglob("*")):
            rel = path.relative_to(SKILL)
            if not path.is_file() or rel.parts[0] == "tests" or "__pycache__" in rel.parts:
                continue
            for n, line in enumerate(path.read_text(errors="replace").splitlines(), 1):
                if FORBIDDEN.search(line):
                    hits.append(f"{rel}:{n}: {FORBIDDEN.search(line).group(0)}")
        self.assertEqual(hits, [], "maintainer-specific defaults in shipped files")

    def test_the_refresh_template_reads_the_neutral_secret_names(self):
        text = (SKILL / "templates" / "review-gate-security-refresh.yml").read_text()
        for name in ("GATE_REFRESH_APP_ID", "GATE_REFRESH_APP_PRIVATE_KEY"):
            self.assertIn("${{ secrets.%s }}" % name, text)


if __name__ == "__main__":
    unittest.main()
