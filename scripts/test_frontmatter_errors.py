"""A SKILL.md the frontmatter reader refuses must reach every gate script as a one-line error naming the file and a
non-zero exit that is not a verdict (check-skill-review.py: the usage-error code 2), never a traceback.

Run: python3 -m unittest discover -s scripts -p 'test_*.py'
"""
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent
GOOD = "---\nname: demo\nversion: 1.0.0\ndescription: fine\n---\n"
BAD = '---\nname: demo\nversion: 1.0.1\ndescription: "bad \\q escape"\n---\n'


def git(root: Path, *args: str) -> None:
    subprocess.run(["git", "-C", str(root), "-c", "user.name=t", "-c", "user.email=t@t", *args],
                   capture_output=True, text=True, check=True)


def run(cwd: Path, script: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, str(script), *args], cwd=cwd, capture_output=True, text=True)


class ScriptsReportABadSkillMd(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def assert_one_line_error(self, proc: subprocess.CompletedProcess, code: int):
        self.assertEqual(proc.returncode, code, proc.stdout + proc.stderr)
        out = proc.stdout + proc.stderr
        self.assertNotIn("Traceback", out)
        self.assertIn("demo/SKILL.md", out)
        self.assertIn("unknown escape \\q", out)
        for root in (self.root, self.root.resolve()):  # every script names the file repo-relative, never absolute
            self.assertNotIn(str(root), out)

    def copy_scripts_and_bad_skill(self):
        # generate-manifest, check-readme-skills and check-hook-versions find the repo from their own location
        shutil.copytree(SCRIPTS, self.root / "scripts", ignore=shutil.ignore_patterns("__pycache__", "test_*"))
        gate = self.root / "review-gate/scripts"  # generate-manifest loads the vendored digest helper from here
        gate.mkdir(parents=True)
        shutil.copyfile(SCRIPTS.parent / "review-gate/scripts/check-vendored-skill.py", gate / "check-vendored-skill.py")
        git(self.root, "init", "-q")
        (self.root / "demo").mkdir()
        (self.root / "demo/SKILL.md").write_text(BAD)
        (self.root / "demo/hooks.json").write_text('{"version": "1.0.1"}')
        (self.root / "README.md").write_text("# readme\n")
        git(self.root, "add", "-A")

    def test_generate_manifest(self):
        self.copy_scripts_and_bad_skill()
        self.assert_one_line_error(run(self.root, self.root / "scripts/generate-manifest.py"), 2)

    def test_generate_manifest_sends_a_duplicate_name_to_stderr_too(self):
        self.copy_scripts_and_bad_skill()
        (self.root / "demo/SKILL.md").write_text(GOOD)
        (self.root / "other").mkdir()
        (self.root / "other/SKILL.md").write_text(GOOD)
        git(self.root, "add", "-A")
        proc = run(self.root, self.root / "scripts/generate-manifest.py")
        self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
        self.assertEqual(proc.stdout, "")
        self.assertIn("two skills are named 'demo'", proc.stderr)

    def test_check_readme_skills(self):
        self.copy_scripts_and_bad_skill()
        self.assert_one_line_error(run(self.root, self.root / "scripts/check-readme-skills.py"), 2)

    def test_check_hook_versions(self):
        self.copy_scripts_and_bad_skill()
        self.assert_one_line_error(run(self.root, self.root / "scripts/check-hook-versions.py"), 2)

    def two_commits(self):
        git(self.root, "init", "-q")
        (self.root / "demo").mkdir()
        (self.root / "demo/SKILL.md").write_text(GOOD)
        git(self.root, "add", "-A")
        git(self.root, "commit", "-q", "-m", "base")
        (self.root / "demo/SKILL.md").write_text(BAD)
        git(self.root, "add", "-A")
        git(self.root, "commit", "-q", "-m", "head")

    def test_check_version_bumps(self):
        self.two_commits()
        self.assert_one_line_error(run(self.root, SCRIPTS / "check-version-bumps.py", "HEAD~1"), 2)

    def test_check_skill_review_exits_with_the_usage_error_code_not_a_verdict(self):
        self.two_commits()
        body = self.root / "body.md"
        body.write_text("## Review\n")
        self.assert_one_line_error(run(self.root, SCRIPTS / "check-skill-review.py", "HEAD~1", "HEAD", str(body)), 2)


if __name__ == "__main__":
    unittest.main()
