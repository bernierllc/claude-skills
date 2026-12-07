"""The Dependabot grouping snippet in each SKILL.md names every workflow file that skill's installer writes.

check_installer is the one enforcing function. It runs an installer in a temp git repo, snapshots the whole repo
(relative path to sha256) before and after, and takes the written set to be every path that is new or changed, at any
depth and whether or not the installer prints it. It then requires that
  - nothing written is a .github/dependabot.yml or .yaml (the snippet is documentation only), and
  - every written workflow file under .github/workflows is named in the skill's snippet, and the snippet names no other.
The real tests call it on the real installers; the mutation tests call it on installer variants and require the
AssertionError, so deleting an assertion from it fails a test.
Nothing touches the network: the installers run with a PATH that holds git only, so no gh call is made.
"""
import hashlib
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
WORKFLOW = re.compile(r"\.github/workflows/[\w./-]+\.ya?ml")
DEPENDABOT = re.compile(r"\.github/dependabot\.ya?ml")
SECURITY_SCAN = ".github/workflows/review-gate-security-scan.yml"
# review-gate: --doctor-job adds the doctor workflow; a security-scan workflow already present adds Security Refresh.
INSTALLER_RUNS = {
    "review-gate": (("--doctor-job",), (SECURITY_SCAN,)),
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


def snapshot(repo):
    """Relative path to sha256 of contents for every file in the repo outside .git."""
    return {p.relative_to(repo).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in repo.rglob("*") if p.is_file() and ".git" not in p.relative_to(repo).parts[:1]}


def written_by(skill, args=(), seed=(), then=""):
    """Paths a copy of <skill>'s install-workflow.py leaves new or changed in a fresh git repo.

    `then` is python code run in the repo after the installer in the same process (the mutation tests use it to stand
    in for a bad installer)."""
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
        before = snapshot(repo)
        env = {"PATH": str(bin_dir), "HOME": tmp, "PYTHONDONTWRITEBYTECODE": "1"}
        out = subprocess.run([sys.executable, str(runner), *args], cwd=repo, env=env, capture_output=True, text=True)
        assert out.returncode == 0, f"{skill} installer failed: {out.stderr}"
        return {p for p, digest in snapshot(repo).items() if before.get(p) != digest}


def check_installer(skill, args=(), seed=(), then=""):
    """Raise AssertionError unless the installer wrote no dependabot file and the snippet names exactly its workflows."""
    written = written_by(skill, args, seed, then)
    dependabot = sorted(p for p in written if DEPENDABOT.fullmatch(p))
    assert not dependabot, f"{skill}: the installer must not write dependabot.yml, but wrote {dependabot}"
    workflows = {p for p in written if WORKFLOW.fullmatch(p)}
    assert workflows, f"{skill}: the installer wrote no workflow file, so the derivation is broken"
    block = snippet(skill)
    assert 'package-ecosystem: "github-actions"' in block and "groups:" in block, \
        f"{skill}/SKILL.md snippet is not a github-actions groups entry"
    named = set(WORKFLOW.findall(block))
    assert named == workflows, (f"{skill}/SKILL.md snippet must name exactly the workflow files its installer writes: "
                                f"missing {sorted(workflows - named)}, not written {sorted(named - workflows)}")


class DependabotSnippet(unittest.TestCase):
    def test_review_gate(self):
        check_installer("review-gate", *INSTALLER_RUNS["review-gate"])

    def test_plan_labels(self):
        check_installer("plan-labels", *INSTALLER_RUNS["plan-labels"])

    def test_pr_merge_flow_has_no_workflow_installer(self):
        # pr-merge-flow ships a guard hook only. A new installer must extend this test and name its files in the snippet.
        self.assertEqual([], sorted(p.name for p in (ROOT / "pr-merge-flow" / "scripts").glob("install*")))
        block = snippet("pr-merge-flow")
        self.assertIn('package-ecosystem: "github-actions"', block)
        self.assertIn("groups:", block)


class FailsClosed(unittest.TestCase):
    """Installer variants that break the rules must make check_installer raise (mutation checks on the test itself)."""

    def refuses(self, skill, message, *, then, args=(), seed=()):
        with self.assertRaises(AssertionError) as caught:
            check_installer(skill, args, seed, then)
        self.assertIn(message, str(caught.exception))

    def test_installer_that_writes_dependabot_is_refused(self):
        for name in ("dependabot.yml", "dependabot.yaml"):
            with self.subTest(name=name):
                self.refuses("plan-labels", "must not write dependabot.yml",
                             then=f"Path('.github/{name}').write_text('x')")

    def test_installer_that_writes_an_unprinted_workflow_is_refused(self):
        self.refuses("plan-labels", "extra.yml", then="Path('.github/workflows/extra.yml').write_text('name: x')")

    def test_installer_that_writes_a_nested_workflow_is_refused(self):
        self.refuses("plan-labels", "nested/extra.yml",
                     then="Path('.github/workflows/nested').mkdir(); Path('.github/workflows/nested/extra.yml').write_text('x')")

    def test_installer_that_overwrites_a_seeded_workflow_is_refused(self):
        args, seed = INSTALLER_RUNS["review-gate"]
        self.refuses("review-gate", "review-gate-security-scan.yml", args=args, seed=seed,
                     then=f"Path({SECURITY_SCAN!r}).write_text('name: changed')")

    def test_snippet_naming_a_file_the_installer_does_not_write_is_refused(self):
        # review-gate without --doctor-job and without the seeded scan writes fewer files than its snippet names
        self.refuses("review-gate", "not written", then="")


if __name__ == "__main__":
    unittest.main()
