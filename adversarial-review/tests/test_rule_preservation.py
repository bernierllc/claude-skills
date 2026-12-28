"""Run: python3 -B -m unittest discover -s adversarial-review/tests -p 'test_*.py'

3.0.0 moved detail out of SKILL.md into references/ (text move only, no rule changed). This pins that move:

- rules-2.9.0.tsv lists every non-blank line of the 2.9.0 SKILL.md body with the file that now holds it. Each
  line must still be a whole line of that file, so a rule cannot be dropped, reworded or moved without this
  failing (moving one means editing the fixture, which a reviewer sees).
- The rules that must stay in the core (reviewer order, never agy, inline P0/P1 threads, the attestation line,
  never post a Codex-bot review request, one primary and one push per round, severity, done) are pinned to
  SKILL.md, not just to "somewhere".
- Every reference file is named in the core with a "read when <trigger>" line whose trigger is the exact approved
  clause in TRIGGERS (at least as wide as the rules it guards), in the core line and the reference's own intro, and the core
  stays about 8 KB.
"""
import re
import unittest
from pathlib import Path

SKILL_DIR = Path(__file__).resolve().parents[1]
FIXTURE = Path(__file__).with_name("rules-2.9.0.tsv")
CORE_MAX_BYTES = 8832  # "about 8 KB" (8.625 KiB; was 8704, +128 headroom for the Project Manager title alias); the 2.9.0 core was 16,077 bytes
# Substrings of rules that must stay in SKILL.md itself (the handoff for work:prompt-trim, ops#218 7460542199).
CORE_RULES = [
    "One primary independent reviewer per round.",
    "1. **Codex first**",
    "2. **Cursor**",
    "3. **Claude Sonnet",
    "Never use Antigravity (`agy`) as a reviewer",
    "Never post a comment that mentions the Codex bot",
    "Every P0/P1 finding must become a **GitHub review thread on the relevant line**",
    "The exact format is `Fallback review: <reviewer> on <sha> — verdict: <verdict>`",
    "Fallback review: claude-sonnet on",
    "must name a violated requirement or a concrete failure.",
    "**P2:** fix now, no defer",
    "Done when a round has **no new P0/P1**.",
    "One push per round.",
]

# The complete approved trigger clause for each reference, pinned exactly in the core line and the reference's own
# intro line, so no condition can be added, dropped or narrowed (PR #208 rounds 1-2: batching applies every round,
# feedback covers project-process friction, any specialist's surface fires its reference). Each clause is at least
# as wide as every rule in its file; changing one means editing this table, which a reviewer sees.
TRIGGERS = {
    "references/probe-isolation.md": "you write any reviewer brief or run a review yourself (its rules and env line"
                                     " are copied into the brief verbatim), and before any reviewer runs any command",
    "references/specialists-and-security.md": "starting every round, before choosing its reviewers, and whenever the"
                                              " PR's `Security Scan` is not green",
    "references/batched-findings.md": "starting every round, before collecting or posting any findings",
    "references/design-reset.md": "a round is the third to raise P0/P1 in the same area, and until that design reset"
                                  " has ended",
    "references/plan-and-interim-prs.md": "the PR is a plan or spec PR (before it is opened) or an interim build"
                                          " standing in for a service that has not shipped (handovers), or the repo"
                                          " runs `check-handovers`",
    "references/review-gate-refresh.md": "Codex has completed and required check `Review Gate` is still red",
    "references/feedback.md": "the `feedback-loop` skill is installed and this skill or the project's own process"
                              " (CI, tests, plans, review, deploy, dev) causes friction during this skill's work, and"
                              " at the end of every run",
}


def rules():
    return [tuple(l.split("\t", 1)) for l in FIXTURE.read_text(encoding="utf-8").splitlines() if l]


def docs():
    out = {"SKILL.md": (SKILL_DIR / "SKILL.md").read_text(encoding="utf-8")}
    for p in sorted((SKILL_DIR / "references").glob("*.md")):
        out[f"references/{p.name}"] = p.read_text(encoding="utf-8")
    return out


def failures(d):
    lines = {f: {l.strip() for l in t.splitlines()} for f, t in d.items()}
    out = [f"{dest}: line lost: {line[:90]}" for dest, line in rules() if line not in lines.get(dest, set())]
    for rule in CORE_RULES:
        if rule not in d["SKILL.md"]:
            out.append(f"core rule not in SKILL.md: {rule}")
    for dest, line in rules():
        if dest != "SKILL.md" and any(rule in line for rule in CORE_RULES):
            out.append(f"core rule mapped to {dest}: {line[:90]}")
    for ref in (f for f in d if f != "SKILL.md"):
        core = re.search(rf"^- `{re.escape(ref)}`: read when (.+)\.$", d["SKILL.md"], re.M)
        intro = re.search(r"^Read when (.+)\. Moved verbatim", d[ref], re.M)
        if not core:
            out.append(f"no trigger line in SKILL.md for {ref}")
        if not intro:
            out.append(f"no trigger intro line in {ref}")
        if ref not in TRIGGERS:
            out.append(f"no pinned trigger clause for {ref}")
            continue
        for where, m in (("SKILL.md", core), (ref, intro)):
            if m and m.group(1) != TRIGGERS[ref]:
                out.append(f"{where}: trigger for {ref} is not the approved clause: {m.group(1)[:90]}")
    size = len(d["SKILL.md"].encode("utf-8"))
    if size > CORE_MAX_BYTES:
        out.append(f"SKILL.md is {size} bytes, over {CORE_MAX_BYTES}")
    return out


class RulePreservation(unittest.TestCase):
    def test_fixture_covers_the_old_skill(self):
        r = rules()
        self.assertEqual(len(r), 103)  # unique non-blank lines of the 2.9.0 body
        self.assertEqual(len({line for _, line in r}), len(r))

    def test_every_old_rule_line_is_where_the_fixture_says(self):
        self.assertEqual(failures(docs()), [])

    def test_mutations_are_caught(self):
        base = docs()
        dest, line = next((d, l) for d, l in rules() if d.startswith("references/") and len(l) > 40)
        cases = {
            "reference line dropped": {**base, dest: base[dest].replace(line, "")},
            "core rule moved out": {**base, "SKILL.md": base["SKILL.md"].replace("One push per round.\n", "")},
            "trigger line dropped": {**base, "SKILL.md": re.sub(r"^- `references/design-reset\.md`.*\n", "",
                                                                base["SKILL.md"], flags=re.M)},
            "batching trigger narrowed": {**base, "SKILL.md": base["SKILL.md"].replace(
                "read when starting every round, before collecting or posting any findings",
                "read when the moon turns purple")},
            "batching intro trigger narrowed": {**base, "references/batched-findings.md":
                base["references/batched-findings.md"].replace("starting every round, before collecting or posting any findings",
                                                               "a round has findings from more than one source")},
            "batching trigger narrowed by a suffix": {**base, "SKILL.md": base["SKILL.md"].replace(
                "before collecting or posting any findings.", "before collecting or posting any findings,"
                " only for multi-source findings.")},
            "specialists trigger narrowed to security": {**base, "references/specialists-and-security.md":
                base["references/specialists-and-security.md"].replace("starting every round, before choosing its"
                " reviewers", "the diff touches a trust-sensitive surface")},
            "feedback trigger drops process friction": {**base, "SKILL.md": base["SKILL.md"].replace(
                "this skill or the project's own process", "this skill")},
            "core over budget": {**base, "SKILL.md": base["SKILL.md"] + "x" * CORE_MAX_BYTES},
        }
        for name, d in cases.items():
            with self.subTest(name):
                self.assertNotEqual(failures(d), [])


if __name__ == "__main__":
    unittest.main()
