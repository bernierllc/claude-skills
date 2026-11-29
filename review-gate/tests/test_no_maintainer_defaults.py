"""Shipped review-gate files carry no maintainer-specific default (SKILLS-GENERIC-1, 3.9.6).

Any user installs this skill, so its defaults (secret names, the App to create, setup steps) must be neutral.
One organization's App name, secret prefix or secret-store steps belong in that organization's own config.
tests/ is excluded: fixtures quote real repos on purpose.

Exemptions are exact strings pinned to one file, never patterns. A match passes only inside an exempt string
that stands alone (no letter, digit, `_` or `-` on either side), so `nevar-security-review-admin` or
`nevar-fund #279` is still caught, and an exempt string its file no longer contains fails the test.
"""
import re
import unittest
from pathlib import Path

SKILL = Path(__file__).resolve().parents[1]
FORBIDDEN = re.compile(
    r"bernierllc|mattbernier|\bDoppler\b|Platform Ops|\bMatt\b|nevar|email_demo|Prevost|Judgment|\bJev\b"
    r"|~/\.claude/references", re.IGNORECASE)

SKILL_NAME = "nevar-security-review"  # a skill this repo ships; the security lane depends on its scan template
UPSTREAM_PIN = "bernierllc/agents-environment-config@41f629945c291c4e0a84f20f14a077852e7dd9dc"  # vendored detector source
INSTALL_SOURCE = "bernierllc/claude-skills"  # where this skill is published, named in installed file headers
# Incident notes: the repo and PR, commit or finding where a behavior was observed.
FUND_27, EMAIL_1068, AUTH_26 = "nevar-fund #27", "email_demo #1068", "nevar-auth #26"

EXEMPT = {
    "SKILL.md": [SKILL_NAME, UPSTREAM_PIN, FUND_27, EMAIL_1068, AUTH_26, "nevar-auth #23", "nevar-logs #12",
                 "nevar-audit #17", "nevar-audit #18", "nevar-content #12", "nevar-content #13", "nevar-content P2",
                 "nevar-social 7c051dd"],
    "hooks.json": ["https://bernierllc.com/schemas/hooks/v1.json"],  # the hooks schema every skill here declares
    # why the vendored detector pins `Notion Sync` (claude-skills #152); its bytes must match aec's copy
    "scripts/check-forged-gate-names.py": ["nevar.io's trusted Notion Sync job"],
    "scripts/check-forged-review-gate.py": [UPSTREAM_PIN, EMAIL_1068],
    "scripts/check-review-gate.py": [FUND_27],
    "scripts/check-security-scan.py": [SKILL_NAME],
    "scripts/install-workflow.py": [SKILL_NAME],
    "templates/review-gate-doctor.yml": [INSTALL_SOURCE],
    "templates/review-gate-security-refresh.yml": [SKILL_NAME],
    "templates/review-gate.yml": [INSTALL_SOURCE, EMAIL_1068, FUND_27, AUTH_26],
}


def exempt_spans(line, exempt):
    return [m.span() for s in exempt for m in re.finditer(r"(?<![\w-])%s(?![\w-])" % re.escape(s), line)]


def violations(rel, text):
    hits = []
    for n, line in enumerate(text.splitlines(), 1):
        spans = exempt_spans(line, EXEMPT.get(rel, []))
        hits += [f"{rel}:{n}: {m.group(0)}" for m in FORBIDDEN.finditer(line)
                 if not any(a <= m.start() and m.end() <= b for a, b in spans)]
    return hits


def shipped_files():
    for path in sorted(SKILL.rglob("*")):
        rel = path.relative_to(SKILL)
        if path.is_file() and rel.parts[0] != "tests" and "__pycache__" not in rel.parts:
            yield rel.as_posix(), path.read_text(errors="replace")


class NoMaintainerDefaults(unittest.TestCase):
    def test_shipped_files_name_no_maintainer_setup(self):
        hits = [h for rel, text in shipped_files() for h in violations(rel, text)]
        self.assertEqual(hits, [], "maintainer-specific defaults in shipped files")

    def test_every_exemption_is_still_in_its_file(self):
        files = dict(shipped_files())
        stale = [f"{rel}: {s}" for rel, exempt in EXEMPT.items() for s in exempt
                 if not any(exempt_spans(line, [s]) for line in files.get(rel, "").splitlines())]
        self.assertEqual(stale, [], "exemptions whose text is gone: drop them")

    def test_made_up_names_and_each_forbidden_identifier_are_caught(self):
        for line in ("Use nevar-newapp #999 as your deployment target.", "Install the nevar-security-review-admin App.",
                     "see nevar-fund #279", "Install the bernierllc App", "clone mattbernier/dotfiles",
                     "BERNIERLLC_GATE_REFRESH_APP_ID", "copy the Doppler values", "ask Platform Ops",
                     "Matt-approved escapes", "on nevar* repos", "piloted in NevarMail", "Email_demo rulesets",
                     "Prevost rulesets", "Judgment triage", "Jev triage", "`~/.claude/references/x.md`",
                     "bernierllc/claude-skills-fork", "email_demo/plans/x.md"):
            self.assertTrue(violations("SKILL.md", line), line)

    def test_exempt_strings_pass_only_in_their_own_file(self):
        self.assertEqual(violations("SKILL.md", "re-vendor nevar-security-review's scan (nevar-fund #27)."), [])
        self.assertTrue(violations("templates/review-gate.yml", "re-vendor nevar-security-review's scan"))

    def test_the_refresh_template_reads_the_neutral_secret_names(self):
        text = (SKILL / "templates" / "review-gate-security-refresh.yml").read_text()
        for name in ("GATE_REFRESH_APP_ID", "GATE_REFRESH_APP_PRIVATE_KEY"):
            self.assertIn("${{ secrets.%s }}" % name, text)


if __name__ == "__main__":
    unittest.main()
