"""CS-VENDORED-BEHIND-BLOCKS step 2: the doctor FAILS a vendored copy whose files differ from upstream main.

Plan: plans/2026-12-02-review-gate-vendored-behind-blocks.md. Upstream is served by upstream_fixture.py (fake gh,
fake aec, no network); the repos are real git repos and the fix command is the one the doctor prints, run verbatim.
"""
import importlib.util
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
_spec = importlib.util.spec_from_file_location("upstream_fixture", HERE / "upstream_fixture.py")
fx = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(fx)

SKILL = fx.SKILL
TEMPLATE_DOCTOR_JOB = (SKILL / "templates" / "review-gate-doctor.yml").read_bytes()
DOCTOR_JOB = Path(".github") / "workflows" / "review-gate-doctor.yml"
VENDORED = Path(".claude") / "skills" / "review-gate"
CLONE_MAIN_JOB = """name: Review Gate Doctor
on: pull_request
jobs:
  doctor:
    runs-on: ubuntu-latest
    steps:
      - run: git clone --depth 1 https://github.com/bernierllc/claude-skills /tmp/cs && python3 /tmp/cs/review-gate/scripts/doctor-review-gate.py --strict
"""
FIX_MARK = "update, then commit: "


class VendoredBehind(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.up = fx.Upstream(self.tmp)
        self.repo = self.tmp / "repo"
        self.repo.mkdir()
        self.git("init", "-q", "-b", "main")

    def git(self, *args):
        return subprocess.run(["git", *args], cwd=self.repo, env=self.up.env, capture_output=True, text=True,
                              check=True).stdout

    def behind(self, version=None, doctor_job=None):
        """Commit a vendored copy with older files (an extra file), stamped `version` (default: one below upstream)."""
        dest = fx.copy_skill(self.repo / VENDORED)
        fx.restamp(dest, version or "0.0.1")
        (dest / "scripts" / "dropped-in-a-later-release.py").write_text("# only the old copy has this\n")
        self.install(dest, *(["--doctor-job"] if doctor_job == "vendored" else []))
        if doctor_job == "clone-main":
            (self.repo / DOCTOR_JOB).parent.mkdir(parents=True, exist_ok=True)
            (self.repo / DOCTOR_JOB).write_text(CLONE_MAIN_JOB)
        (self.repo / "README.md").write_text("app\n")
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "init")
        return dest

    def current(self):
        dest = fx.copy_skill(self.repo / VENDORED)
        self.install(dest, "--doctor-job")
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "init")
        return dest

    def install(self, skill_dir, *args):
        subprocess.run([sys.executable, str(skill_dir / "scripts" / "install-workflow.py"), *args], cwd=self.repo,
                       env=self.up.env, capture_output=True, check=True)

    def doctor(self, skill_dir=None, *args):
        """The vendored doctor by default: the doctor job runs the repo's committed copy (is_self)."""
        script = (skill_dir or self.repo / VENDORED) / "scripts" / "doctor-review-gate.py"
        return subprocess.run([sys.executable, str(script), *args], cwd=self.repo, env=self.up.env,
                              capture_output=True, text=True)

    def fix_command(self, proc):
        line = next((ln for ln in proc.stdout.splitlines() if FIX_MARK in ln), None)
        self.assertIsNotNone(line, proc.stdout)
        self.assertTrue(line.startswith(f"FAIL {VENDORED} is "), line)
        return line.split(FIX_MARK, 1)[1]

    def test_behind_then_the_printed_command_then_the_doctor_exits_0(self):
        for job in ("clone-main", "vendored", None):
            with self.subTest(doctor_job=job):
                self.setUp()
                self.behind(doctor_job=job)
                for args in ((), ("--strict",)):
                    proc = self.doctor(None, *args)
                    self.assertEqual(proc.returncode, 1, proc.stdout)
                cmd = self.fix_command(self.doctor())
                self.assertEqual(cmd, fx.SHARED.fix_command(self.up.version))
                run = subprocess.run(["bash", "-c", cmd], cwd=self.repo, env=self.up.env, capture_output=True, text=True)
                self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
                after = self.doctor(None, "--strict")
                self.assertEqual(after.returncode, 0, after.stdout)
                self.assertIn(f"OK vendored skill {VENDORED} {self.up.version} matches upstream {self.up.version}",
                              after.stdout)
                self.assertEqual((self.repo / DOCTOR_JOB).read_bytes(), TEMPLATE_DOCTOR_JOB)
                self.assertEqual(self.git("status", "--porcelain"), "")  # everything it wrote was committed
                self.assertNotIn("__pycache__", self.git("ls-files"))  # nor bytecode the scripts left behind
                self.assertEqual(self.git("log", "-1", "--format=%s").strip(),
                                 f"chore(review-gate): update vendored skill to {self.up.version}")
                self.assertEqual(fx.SHARED.tracked_digest(self.repo / VENDORED), fx.SHARED.dir_digest(self.up.skill))

    def test_the_command_commits_nothing_outside_what_it_wrote(self):
        self.behind(doctor_job="vendored")
        (self.repo / "README.md").write_text("an unrelated tracked edit\n")
        (self.repo / "scripts" / "untracked.py").write_text("# untracked\n")
        (self.repo / "scripts" / "staged.py").write_text("# staged\n")
        (self.repo / ".github" / "workflows" / "staged.yml").write_text("name: staged\n")
        self.git("add", "--", "scripts/staged.py", ".github/workflows/staged.yml")
        cmd = self.fix_command(self.doctor())
        run = subprocess.run(["bash", "-c", cmd], cwd=self.repo, env=self.up.env, capture_output=True, text=True)
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        committed = set(self.git("show", "--name-only", "--format=", "HEAD").split())
        for path in ("README.md", "scripts/untracked.py", "scripts/staged.py", ".github/workflows/staged.yml"):
            self.assertNotIn(path, committed)
        status = self.git("status", "--porcelain").splitlines()
        self.assertEqual(sorted(status), sorted([" M README.md", "A  .github/workflows/staged.yml",
                                                 "A  scripts/staged.py", "?? scripts/untracked.py"]))

    def test_up_to_date_passes(self):
        self.current()
        proc = self.doctor(None, "--strict")
        self.assertEqual(proc.returncode, 0, proc.stdout)
        proc = self.doctor(SKILL)  # the installed (aec) doctor agrees
        self.assertEqual(proc.returncode, 0, proc.stdout)

    def test_a_version_bump_over_old_files_is_not_current(self):
        for stamp in (self.up.version, "99.0.0"):  # claims upstream's version, or one past it
            with self.subTest(stamp=stamp):
                self.setUp()
                self.behind(version=stamp)
                for skill_dir in (None, SKILL):
                    proc = self.doctor(skill_dir)
                    self.assertEqual(proc.returncode, 1, proc.stdout)
                    self.assertIn(f"FAIL {VENDORED} is {stamp}, upstream is {self.up.version} and its files differ",
                                  proc.stdout)

    def test_an_unreadable_upstream_is_never_current(self):
        cases = {"gh fails": lambda: self.up.unreadable(),
                 "malformed manifest": lambda: self.up.publish(raw="{not json"),
                 "bad digest": lambda: self.up.publish(digest="sha256:nothex"),
                 "no review-gate entry": lambda: self.up.publish(raw='{"skills": {}}')}
        for name, break_upstream in cases.items():
            with self.subTest(case=name):
                self.setUp()
                self.current()
                break_upstream()
                for skill_dir in (None, SKILL):
                    proc = self.doctor(skill_dir)
                    self.assertEqual(proc.returncode, 1, proc.stdout)
                    self.assertIn("UNVERIFIED upstream: ", proc.stdout)
                    self.assertNotIn("Traceback", proc.stderr)


if __name__ == "__main__":
    unittest.main()
