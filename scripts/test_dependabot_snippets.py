"""The Dependabot grouping snippet in each SKILL.md names every workflow file that skill's installer writes.

The expected paths are never typed here: each installer runs in a temp git repo and the files it left under
.github/workflows (minus any seeded before the run) are the expected set, so a new installer-written workflow fails
this test until the skill's snippet names it, whether or not the installer prints it. The same run asserts the
installer left no .github/dependabot.yml or .yaml: the snippet is documentation only.
Nothing touches the network: the installers run with a PATH that holds git only, so no gh call is made.
"""
import os
import re
import shutil
import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
HEADING = "## Grouping Dependabot updates"
WORKFLOW = re.compile(r"\.github/workflows/[\w.-]+\.ya?ml")
DEPENDABOT = (".github/dependabot.yml", ".github/dependabot.yaml")
# review-gate: --doctor-job adds the doctor workflow; a security-scan workflow already present adds Security Refresh.
INSTALLER_RUNS = {
    "review-gate": (("--doctor-job",), (".github/workflows/review-gate-security-scan.yml",)),
    "plan-labels": ((), ()),
}


def snippet(skill):
    """The yaml block under the skill's grouping heading."""
    text = (ROOT / skill / "SKILL.md").read_text()
    assert text.count(HEADING) == 1, f"{skill}/SKILL.md needs exactly one '{HEADING}' section"
    section = text.split(HEADING, 1)[1].split("\n## ", 1)[0]
    block = re.search(r"```yaml\n(.*?)```", section, re.S)
    assert block, f"{skill}/SKILL.md: no yaml block under '{HEADING}'"
    return block.group(1)


def run_installer(skill, args=(), seed=(), then=""):
    """Run a copy of <skill> install-workflow.py in a fresh git repo, before the repo is cleaned up read what it left.

    Returns (workflow files present minus the seeded ones, dependabot files present). `then` is python code run in
    the repo after the installer in the same process (the mutation tests use it to stand in for a bad installer)."""
    git = shutil.which("git")
    with tempfile.TemporaryDirectory() as tmp:
        repo, bin_dir, skill_copy = Path(tmp, "repo"), Path(tmp, "bin"), Path(tmp, "skill")
        repo.mkdir()
        bin_dir.mkdir()
        os.symlink(git, bin_dir / "git")
        shutil.copytree(ROOT / skill, skill_copy, ignore=shutil.ignore_patterns("tests", "__pycache__"))
        subprocess.run([git, "init", "-q"], cwd=repo, check=True)
        for rel in seed:
            (repo / rel).parent.mkdir(parents=True, exist_ok=True)
            (repo / rel).write_text("name: seeded\n")
        installer = skill_copy / "scripts" / "install-workflow.py"
        runner = installer
        if then:
            runner = Path(tmp, "runner.py")
            runner.write_text(textwrap.dedent(f"""\
                import runpy, sys
                from pathlib import Path
                sys.argv = [{str(installer)!r}, *sys.argv[1:]]
                try:
                    runpy.run_path({str(installer)!r}, run_name="__main__")
                except SystemExit:
                    pass
                {then}
                """))
        env = {"PATH": str(bin_dir), "HOME": tmp, "PYTHONDONTWRITEBYTECODE": "1"}
        out = subprocess.run([sys.executable, str(runner), *args], cwd=repo, env=env, capture_output=True, text=True)
        assert out.returncode == 0, f"{skill} installer failed: {out.stderr}"
        workflows_dir = repo / ".github" / "workflows"
        present = {p.relative_to(repo).as_posix() for p in workflows_dir.glob("*") if p.is_file()} \
            if workflows_dir.is_dir() else set()
        return present - set(seed), [d for d in DEPENDABOT if (repo / d).exists()]


def snippet_problem(skill, workflows):
    """Why the skill's snippet does not name exactly `workflows`, or None."""
    block = snippet(skill)
    if 'package-ecosystem: "github-actions"' not in block or "groups:" not in block:
        return f"{skill}/SKILL.md snippet is not a github-actions groups entry"
    named = set(WORKFLOW.findall(block))
    if named != workflows:
        return (f"{skill}/SKILL.md snippet must name exactly the workflow files its installer writes: "
                f"missing {sorted(workflows - named)}, not written {sorted(named - workflows)}")
    return None


class DependabotSnippet(unittest.TestCase):
    def check_skill(self, skill):
        args, seed = INSTALLER_RUNS[skill]
        workflows, dependabot = run_installer(skill, args, seed)
        self.assertTrue(workflows, f"{skill}: the installer left no workflow file, so the derivation is broken")
        self.assertEqual([], dependabot, f"{skill}: the installer must not write dependabot.yml")
        self.assertIsNone(snippet_problem(skill, workflows))

    def test_review_gate(self):
        self.check_skill("review-gate")

    def test_plan_labels(self):
        self.check_skill("plan-labels")

    def test_pr_merge_flow_has_no_workflow_installer(self):
        # pr-merge-flow ships a guard hook only. A new installer must extend this test and name its files in the snippet.
        self.assertEqual([], sorted(p.name for p in (ROOT / "pr-merge-flow" / "scripts").glob("install*")))
        block = snippet("pr-merge-flow")
        self.assertIn('package-ecosystem: "github-actions"', block)
        self.assertIn("groups:", block)


class FailsClosed(unittest.TestCase):
    """Installer variants that break the rules must be caught (mutation checks on the test itself)."""

    def test_installer_that_writes_dependabot_yml_is_seen(self):
        for name in ("dependabot.yml", "dependabot.yaml"):
            with self.subTest(name=name):
                _, dependabot = run_installer(
                    "plan-labels", then=f"Path('.github').mkdir(exist_ok=True); Path('.github/{name}').write_text('x')")
                self.assertEqual([f".github/{name}"], dependabot)

    def test_installer_that_writes_an_unlogged_workflow_is_seen(self):
        workflows, _ = run_installer(
            "plan-labels", then="Path('.github/workflows/extra.yml').write_text('name: extra')")
        self.assertIn(".github/workflows/extra.yml", workflows)
        self.assertIn("extra.yml", snippet_problem("plan-labels", workflows))

    def test_snippet_naming_a_file_the_installer_does_not_write_is_seen(self):
        workflows, _ = run_installer("plan-labels")
        self.assertIn("not written", snippet_problem("plan-labels", workflows - {".github/workflows/plan-labels.yml"}))


if __name__ == "__main__":
    unittest.main()
