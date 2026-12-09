"""Tests for check-skill-review.py against real throwaway git repos and the real review-gate region parser.

Run: python3 -m unittest discover -s scripts -p 'test_*.py'
"""
import subprocess
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent / "check-skill-review.py"


def skill_md(name: str, extra: str = "") -> str:
    return f"---\nname: {name}\nversion: 1.0.0\n---\n\n# {name}\n{extra}"


class CheckSkillReview(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.bodies = tempfile.TemporaryDirectory()
        self.repo = Path(self.tmp.name)
        self.git("init", "-q", "-b", "main")
        self.git("config", "user.email", "t@example.com")
        self.git("config", "user.name", "t")
        self.write("alpha/SKILL.md", skill_md("alpha"))
        self.write("alpha/references/notes.md", "one\n")
        self.write("vendored/UPSTREAM.md", "up\n")
        self.write("vendored/skills/beta/SKILL.md", skill_md("beta"))
        self.write("README.md", "root\n")
        self.commit("base")
        self.git("branch", "base")

    def tearDown(self):
        self.tmp.cleanup()
        self.bodies.cleanup()

    def git(self, *args):
        return subprocess.run(["git", *args], cwd=self.repo, check=True, capture_output=True, text=True).stdout.strip()

    def write(self, rel, text):
        path = self.repo / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)

    def commit(self, msg):
        self.git("add", "-A")
        self.git("commit", "-q", "-m", msg)
        return self.git("rev-parse", "HEAD")

    def body(self, *review_lines):
        return "## Summary\n\nx\n\n## Review\n\n" + "\n".join(review_lines) + "\n\n## Notes\n\nmore\n"

    def run_check(self, body, head=None, base="base"):
        body_file = Path(self.bodies.name) / "body.md"  # outside the repo, so it never shows up as a change
        body_file.write_text(body)
        head = head or self.git("rev-parse", "HEAD")
        return subprocess.run(
            ["python3", str(SCRIPT), base, head, str(body_file)], cwd=self.repo, capture_output=True, text=True
        )

    def test_no_skill_change_passes_with_any_body(self):
        self.write("README.md", "changed\n")
        self.commit("docs")
        r = self.run_check("not a gated body at all")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("0 added or changed", r.stdout)

    def test_changed_skill_without_line_fails_and_names_the_line_to_add(self):
        head = self.commit_skill_change()
        r = self.run_check(self.body("Reviewed by a human."))
        self.assertEqual(r.returncode, 1)
        self.assertIn("alpha", r.stderr)
        self.assertIn(f"Skill review: alpha on {head} — verdict:", r.stderr)

    def commit_skill_change(self):
        self.write("alpha/SKILL.md", skill_md("alpha", "new rule\n"))
        return self.commit("change alpha")

    def test_attestation_on_head_passes_for_every_verdict(self):
        head = self.commit_skill_change()
        for verdict in ("clean", "findings fixed", "findings tracked"):
            with self.subTest(verdict=verdict):
                r = self.run_check(self.body(f"Skill review: alpha on {head} — verdict: {verdict}"))
                self.assertEqual(r.returncode, 0, r.stderr)

    def test_attestation_survives_an_unrelated_later_push(self):
        reviewed = self.commit_skill_change()
        self.write("README.md", "unrelated\n")
        later = self.commit("unrelated")
        self.assertNotEqual(reviewed, later)
        r = self.run_check(self.body(f"Skill review: alpha on {reviewed} — verdict: clean"))
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_attestation_goes_stale_when_the_skill_changes_again(self):
        reviewed = self.commit_skill_change()
        self.write("alpha/references/notes.md", "two\n")
        self.commit("edit a reference")
        r = self.run_check(self.body(f"Skill review: alpha on {reviewed} — verdict: clean"))
        self.assertEqual(r.returncode, 1)
        self.assertIn("different version", r.stderr)

    def test_attestation_for_another_skill_does_not_count(self):
        head = self.commit_skill_change()
        r = self.run_check(self.body(f"Skill review: beta on {head} — verdict: clean"))
        self.assertEqual(r.returncode, 1)

    def test_commit_not_in_the_checkout_fails(self):
        self.commit_skill_change()
        r = self.run_check(self.body(f"Skill review: alpha on {'0' * 40} — verdict: clean"))
        self.assertEqual(r.returncode, 1)
        self.assertIn("different version", r.stderr)

    def test_short_sha_and_unknown_verdict_are_malformed(self):
        head = self.commit_skill_change()
        for line in (f"Skill review: alpha on {head[:7]} — verdict: clean",
                     f"Skill review: alpha on {head} — verdict: fine",
                     f"Skill review: alpha on {head} - verdict: clean"):
            with self.subTest(line=line):
                r = self.run_check(self.body(line))
                self.assertEqual(r.returncode, 1)
                self.assertIn("not an exact attestation", r.stderr)

    def test_body_without_a_review_section_fails(self):
        self.commit_skill_change()
        r = self.run_check("## Summary\n\nno review section\n")
        self.assertEqual(r.returncode, 1)
        self.assertIn("## Review", r.stderr)

    def test_upstream_license_and_notice_only_change_is_exempt(self):
        self.write("vendored/skills/beta/UPSTREAM.md", "moved\n")
        self.write("vendored/skills/beta/LICENSE", "text\n")
        self.write("vendored/skills/beta/NOTICE", "notice\n")
        self.commit("provenance only")
        r = self.run_check("no review section needed")
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_readme_and_changelog_in_a_skill_dir_need_review(self):
        for name in ("README.md", "CHANGELOG.md"):
            with self.subTest(name=name):
                self.write(f"alpha/{name}", "SKILL.md may tell the model to read this\n")
                self.commit(f"edit {name}")
                r = self.run_check(self.body("none"))
                self.assertEqual(r.returncode, 1)
                self.assertIn(f"alpha/{name}", r.stderr)

    def test_files_outside_the_skill_directory_are_not_covered(self):
        self.write("vendored/tests/test_beta.py", "assert True\n")
        self.write("vendored/fixtures/data.json", "{}\n")
        self.commit("mirror root only")
        r = self.run_check("no review section needed")
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_provenance_edit_after_attestation_keeps_it_valid(self):
        reviewed = self.commit_skill_change()
        self.write("alpha/UPSTREAM.md", "now with a security note\n")
        self.write("alpha/LICENSE", "text\n")
        self.commit("provenance")
        r = self.run_check(self.body(f"Skill review: alpha on {reviewed} — verdict: clean"))
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_readme_edit_after_attestation_makes_it_stale(self):
        reviewed = self.commit_skill_change()
        self.write("alpha/README.md", "new\n")
        self.commit("readme")
        r = self.run_check(self.body(f"Skill review: alpha on {reviewed} — verdict: clean"))
        self.assertEqual(r.returncode, 1)
        self.assertIn("different version", r.stderr)

    def test_a_nested_upstream_md_is_not_exempt(self):
        self.write("alpha/references/UPSTREAM.md", "x\n")
        self.commit("nested")
        self.assertEqual(self.run_check(self.body("none")).returncode, 1)

    def test_trailing_whitespace_on_the_line_is_tolerated(self):
        head = self.commit_skill_change()
        r = self.run_check(self.body(f"Skill review: alpha on {head} — verdict: clean  \t"))
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_unknown_base_or_head_is_a_usage_error_not_a_traceback(self):
        self.commit_skill_change()
        for base, head in (("no-such-base", None), ("base", "f" * 40)):
            with self.subTest(base=base, head=head):
                r = self.run_check(self.body("none"), head=head, base=base)
                self.assertEqual(r.returncode, 2, r.stderr)
                self.assertIn("cannot diff", r.stderr)
                self.assertNotIn("Traceback", r.stderr)

    def test_suggested_line_names_the_resolved_40_hex_head_even_for_a_ref_argument(self):
        head = self.commit_skill_change()
        r = self.run_check(self.body("none"), head="HEAD")
        self.assertEqual(r.returncode, 1)
        self.assertIn(f"Skill review: alpha on {head} ", r.stderr)

    def test_upstream_md_next_to_a_script_change_is_not_exempt(self):
        self.write("alpha/UPSTREAM.md", "up\n")
        self.write("alpha/scripts/run.py", "print(1)\n")
        self.commit("both")
        r = self.run_check(self.body("Reviewed by a human."))
        self.assertEqual(r.returncode, 1)
        self.assertIn("alpha/scripts/run.py", r.stderr)

    def test_a_reference_markdown_change_is_not_documentation(self):
        self.write("alpha/references/notes.md", "two\n")
        self.commit("reference")
        self.assertEqual(self.run_check(self.body("none")).returncode, 1)

    def test_new_vendored_skill_needs_a_line_under_its_frontmatter_name(self):
        self.write("fresh/skills/gamma-tool/SKILL.md", skill_md("gamma-tool"))
        self.write("fresh/UPSTREAM.md", "up\n")
        head = self.commit("vendor gamma")
        self.assertEqual(self.run_check(self.body("none")).returncode, 1)
        r = self.run_check(self.body(f"Skill review: gamma-tool on {head} — verdict: findings tracked"))
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_deleted_skill_needs_no_review(self):
        self.git("rm", "-rq", "alpha")
        self.commit("remove alpha")
        r = self.run_check("no review section needed")
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_several_skills_each_need_their_own_line(self):
        self.write("alpha/SKILL.md", skill_md("alpha", "x\n"))
        self.write("vendored/skills/beta/SKILL.md", skill_md("beta", "y\n"))
        head = self.commit("both")
        r = self.run_check(self.body(f"Skill review: alpha on {head} — verdict: clean"))
        self.assertEqual(r.returncode, 1)
        self.assertIn("beta", r.stderr)
        self.assertNotIn("alpha (", r.stderr)
        r = self.run_check(self.body(f"Skill review: alpha on {head} — verdict: clean",
                                     f"Skill review: beta on {head} — verdict: findings fixed"))
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_usage_errors_exit_2(self):
        self.assertEqual(subprocess.run(["python3", str(SCRIPT)], capture_output=True).returncode, 2)
        r = subprocess.run(["python3", str(SCRIPT), "base", "HEAD", str(self.repo / "missing.md")],
                           cwd=self.repo, capture_output=True, text=True)
        self.assertEqual(r.returncode, 2)
        self.assertIn("cannot read", r.stderr)


if __name__ == "__main__":
    unittest.main()
