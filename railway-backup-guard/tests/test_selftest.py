import subprocess
import sys
import unittest
from pathlib import Path

HOOK = Path(__file__).resolve().parent.parent / "scripts" / "railway-backup-guard.py"


class SelfTest(unittest.TestCase):
    def test_builtin_selftest_passes(self):
        r = subprocess.run([sys.executable, "-I", str(HOOK), "--selftest"], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("selftest: ok", r.stdout)


if __name__ == "__main__":
    unittest.main()
