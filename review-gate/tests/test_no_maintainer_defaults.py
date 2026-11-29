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
    r"bernierllc-gate-refresh|BERNIERLLC_|\bDoppler\b|Platform Ops|\bMatt\b|nevar|email_demo|Prevost|Judgment"
    r"|\bJev\b|~/\.claude/references", re.IGNORECASE)
# Removed from a line before FORBIDDEN is checked. Each entry is history or a real shipped name, never setup.
PROVENANCE = [
    # a skill this repo ships (nevar-security-review/); the security lane depends on its scan template
    r"nevar-security-review\b",
    # incident notes: the repo and PR or issue where a behavior was observed (nevar-fund #27, email_demo #1068)
    r"\b(?:nevar-[a-z]+|email_demo) #\d+",
    # incident notes: the commit where a behavior was observed (nevar-social 7c051dd)
    r"\bnevar-[a-z]+ [0-9a-f]{7,40}\b",
    # incident notes: a review finding a fix answers (nevar-content P2)
    r"\bnevar-[a-z]+ P[0-3]\b",
    # why the vendored detector pins `Notion Sync` (claude-skills #152); its bytes must match aec's copy
    r"nevar\.io's trusted Notion Sync job",
]
PROVENANCE_RE = re.compile("|".join(PROVENANCE))


class NoMaintainerDefaults(unittest.TestCase):
    def test_shipped_files_name_no_maintainer_setup(self):
        hits = []
        for path in sorted(SKILL.rglob("*")):
            rel = path.relative_to(SKILL)
            if not path.is_file() or rel.parts[0] == "tests" or "__pycache__" in rel.parts:
                continue
            for n, line in enumerate(path.read_text(errors="replace").splitlines(), 1):
                hits += [f"{rel}:{n}: {m.group(0)}" for m in FORBIDDEN.finditer(PROVENANCE_RE.sub("", line))]
        self.assertEqual(hits, [], "maintainer-specific defaults in shipped files")

    def test_the_provenance_allowlist_exempts_history_and_not_setup(self):
        for kept in ("nevar-security-review's scan", "nevar-fund #27", "email_demo #1068", "nevar-social 7c051dd",
                     "nevar-content P2", "claude-skills #152: nevar.io's trusted Notion Sync job"):
            self.assertIsNone(FORBIDDEN.search(PROVENANCE_RE.sub("", kept)), kept)
        for setup in ("review gates on nevar* repos", "piloted in NevarMail", "Email_demo and Prevost rulesets",
                      "Judgment/Jev triage", "`~/.claude/references/pr-review-loop.md`",
                      "`email_demo/plans/x.md`", "nevar-fund", "the nevar-security-reviewer App"):
            self.assertIsNotNone(FORBIDDEN.search(PROVENANCE_RE.sub("", setup)), setup)

    def test_the_refresh_template_reads_the_neutral_secret_names(self):
        text = (SKILL / "templates" / "review-gate-security-refresh.yml").read_text()
        for name in ("GATE_REFRESH_APP_ID", "GATE_REFRESH_APP_PRIVATE_KEY"):
            self.assertIn("${{ secrets.%s }}" % name, text)


if __name__ == "__main__":
    unittest.main()
