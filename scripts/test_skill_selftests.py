"""Runs skill selftests that need no installed hook (CI's repo script tests pick this up)."""
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
# git-conventions' selftest checks the hook installed in a repo, so it is not listed here.
SELFTESTS = ["typecheck-on-edit/scripts/selftest.sh"]


class SkillSelftests(unittest.TestCase):
    def test_selftests_pass(self):
        for rel in SELFTESTS:
            with self.subTest(selftest=rel):
                r = subprocess.run(["bash", str(ROOT / rel)], capture_output=True, text=True)
                self.assertEqual(r.returncode, 0, r.stdout + r.stderr)


    def test_backup_guard_selftest_passes(self):
        # In this repo's script discovery because pushing a new ci.yml step needs a token with workflow scope.
        r = subprocess.run(["python3", "-B", str(ROOT / "railway-backup-guard/scripts/railway-backup-guard.py"),
                            "--selftest"], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_backup_writer_selftest_passes(self):
        r = subprocess.run(["python3", "-B", str(ROOT / "railway-backup-guard/scripts/railway-backup.py"),
                            "--selftest"], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_post_merge_todo_tests_pass(self):
        r = subprocess.run(["python3", "-B", "-m", "unittest", "discover", "-s", str(ROOT / "post-merge-todo/tests")],
                           capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)


if __name__ == "__main__":
    unittest.main()
