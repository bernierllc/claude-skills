"""Run: python3 pr-merge-flow/tests/test_runs_without_skill_md.py  (the parity replay runs a baseline copy of
test_pr_guard.py from a temp folder with no SKILL.md beside it; that must not crash)."""
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

SKILL = Path(__file__).resolve().parent.parent
with tempfile.TemporaryDirectory() as d:
    root = Path(d)
    (root / "scripts").mkdir()
    shutil.copy(SKILL / "scripts" / "pr-guard.py", root / "scripts")
    shutil.copytree(SKILL / "tests", root / "tests")
    assert not (root / "SKILL.md").exists()
    r = subprocess.run([sys.executable, str(root / "tests" / "test_pr_guard.py")], capture_output=True, text=True)
    assert r.returncode == 0, r.stdout[-500:] + r.stderr[-1500:]
print("OK")
