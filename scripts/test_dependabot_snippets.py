"""The Dependabot grouping snippet in each SKILL.md names every workflow file that skill's installer writes.

The expected paths are never typed here: each installer runs in a temp git repo and reports what it wrote, so a new
installer-written workflow fails this test until the skill's snippet names it (and a stale name fails it too).
Nothing touches the network: the installers run with a PATH that holds git only, so no gh call is made.
"""
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
HEADING = "## Grouping Dependabot updates"
WORKFLOW = re.compile(r"\.github/workflows/[\w.-]+\.ya?ml")


def snippet(skill):
    """The yaml block under the skill's grouping heading."""
    text = (ROOT / skill / "SKILL.md").read_text()
    assert text.count(HEADING) == 1, f"{skill}/SKILL.md needs exactly one '{HEADING}' section"
    section = text.split(HEADING, 1)[1].split("\n## ", 1)[0]
    block = re.search(r"```yaml\n(.*?)```", section, re.S)
    assert block, f"{skill}/SKILL.md: no yaml block under '{HEADING}'"
    return block.group(1)


def run_installer(skill, *args, seed=()):
    """Run <skill>/scripts/install-workflow.py in a fresh git repo; return its stdout."""
    git = shutil.which("git")
    with tempfile.TemporaryDirectory() as tmp:
        repo, bin_dir = Path(tmp, "repo"), Path(tmp, "bin")
        repo.mkdir()
        bin_dir.mkdir()
        os.symlink(git, bin_dir / "git")
        subprocess.run([git, "init", "-q"], cwd=repo, check=True)
        for rel in seed:
            (repo / rel).parent.mkdir(parents=True, exist_ok=True)
            (repo / rel).write_text("name: seeded\n")
        env = {"PATH": str(bin_dir), "HOME": tmp, "PYTHONDONTWRITEBYTECODE": "1"}
        out = subprocess.run([sys.executable, str(ROOT / skill / "scripts" / "install-workflow.py"), *args],
                             cwd=repo, env=env, capture_output=True, text=True)
        assert out.returncode == 0, f"{skill} installer failed: {out.stderr}"
        return out.stdout, repo


def written_workflows(skill):
    """Workflow files the installer writes, with every optional one switched on."""
    if skill == "review-gate":
        # --doctor-job adds the doctor workflow; a security-scan workflow already present adds Security Refresh.
        out, _ = run_installer(skill, "--print-written", "--doctor-job",
                               seed=[".github/workflows/review-gate-security-scan.yml"])
        return {p for p in out.split() if WORKFLOW.fullmatch(p)}
    out, _ = run_installer(skill)  # prints "wrote <absolute path>" per file
    return {p for line in out.splitlines() if line.startswith("wrote ") for p in WORKFLOW.findall(line)}


class DependabotSnippet(unittest.TestCase):
    def check_names_installer_paths(self, skill):
        expected = written_workflows(skill)
        self.assertTrue(expected, f"{skill}: the installer reported no workflow file, so the derivation is broken")
        block = snippet(skill)
        self.assertIn('package-ecosystem: "github-actions"', block)
        self.assertIn("groups:", block)
        self.assertEqual(expected, set(WORKFLOW.findall(block)),
                         f"{skill}/SKILL.md snippet must name exactly the workflow files its installer writes")

    def test_review_gate(self):
        self.check_names_installer_paths("review-gate")

    def test_plan_labels(self):
        self.check_names_installer_paths("plan-labels")

    def test_pr_merge_flow_has_no_workflow_installer(self):
        # pr-merge-flow ships a guard hook only. A new installer must extend this test and name its files in the snippet.
        installers = sorted(p.name for p in (ROOT / "pr-merge-flow" / "scripts").glob("install*"))
        self.assertEqual([], installers)
        block = snippet("pr-merge-flow")
        self.assertIn('package-ecosystem: "github-actions"', block)
        self.assertIn("groups:", block)

    def test_skills_do_not_write_dependabot_yml(self):
        for skill in ("review-gate", "plan-labels", "pr-merge-flow"):
            for path in (ROOT / skill / "scripts").glob("*.py"):
                self.assertNotIn(".github/dependabot.yml", path.read_text(), f"{path} must not write dependabot.yml")


if __name__ == "__main__":
    unittest.main()
