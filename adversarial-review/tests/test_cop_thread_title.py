"""Run: python3 -B -m unittest discover -s adversarial-review/tests -p 'test_*.py'

Behaviour pin for the cop handoff lookup. An author who follows the handoff sentence in adversarial-review and
pr-merge-flow builds search titles from the backticked `<Role> · <repo>` strings in it. This test does that the
same way, runs each title against a thread list, and asserts the cop is found whether its thread carries the old
title or the new one, and that the skill names the new title as canonical.
"""
import re
import unittest
from pathlib import Path

_repo_root = Path(__file__).resolve().parents[2]
OLD, NEW = "Traffic Cop", "Project Manager"
REPO = "claude-skills"
# The one sentence in each skill that tells an author which thread to find.
SENTENCES = {
    "adversarial-review": ("adversarial-review/SKILL.md", "In T3: hand the PR to"),
    "pr-merge-flow": ("pr-merge-flow/SKILL.md", "**Hand the merge to the project manager (PM)"),
}
# adversarial-review is always tested. pr-merge-flow is pinned in the source repo; an installed copy may sit beside
# an older pr-merge-flow this change did not touch, so there it counts only once it carries the new title.
_pmf = _repo_root / "pr-merge-flow" / "SKILL.md"
if not (_repo_root / "skills-manifest.json").is_file():
    if not (_pmf.is_file() and f"{NEW} · <repo>" in _pmf.read_text(encoding="utf-8")):
        del SENTENCES["pr-merge-flow"]


def handoff_text(skill):
    path, start = SENTENCES[skill]
    text = (_repo_root / path).read_text(encoding="utf-8")
    i = text.index(start)
    return re.sub(r"\s+", " ", text[i:i + 400])


def search_titles(skill):
    """What an author searches for: every backticked `<Role> · <repo>` in the handoff sentence, repo filled in."""
    return [t.replace("<repo>", REPO) for t in re.findall(r"`([^`]+ · <repo>)`", handoff_text(skill))]


def find_cop(skill, threads):
    return [th for th in threads if any(title in th for title in search_titles(skill))]


class CopThreadTitle(unittest.TestCase):
    def test_finds_cop_under_old_and_new_title(self):
        for skill in SENTENCES:
            for title in (f"{OLD} · {REPO}", f"{NEW} · {REPO}"):
                with self.subTest(skill=skill, title=title):
                    threads = [f"{NEW} · other-repo", f"{OLD} · other-repo", title, "Post-Deploy Tester · x"]
                    self.assertEqual(find_cop(skill, threads), [title])

    def test_names_the_new_title_as_canonical(self):
        for skill in SENTENCES:
            with self.subTest(skill=skill):
                text = handoff_text(skill)
                self.assertEqual(search_titles(skill)[0], f"{NEW} · {REPO}", "canonical title is searched first")
                self.assertIn(f"`{OLD} · <repo>`", text)
                self.assertIn("search both", text)
                if skill == "adversarial-review":
                    self.assertRegex(text, rf"`{NEW} · <repo>` \(canonical\)")


if __name__ == "__main__":
    unittest.main()
