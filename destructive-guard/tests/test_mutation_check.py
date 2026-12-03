"""The mutation check counts only a completed pytest run (exit 1); a crash or other exit fails it."""
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
STUB = """#!/bin/sh
echo 'FAILED x.py::t - stub'
echo 'FAILED x.py::u - stub'
exit {code}
"""


def run_check(tmp_path, code):
    stub = tmp_path / "pytest-stub"
    stub.write_text(STUB.format(code=code))
    stub.chmod(0o755)
    env = dict(os.environ, PYTEST=str(stub))
    return subprocess.run([sys.executable, os.path.join(HERE, "mutation_check.py")], capture_output=True,
                          text=True, env=env)


def test_exit_other_than_1_fails_even_with_failed_lines(tmp_path):
    for code in (0, 2, 3, 4, 5, 139):
        r = run_check(tmp_path, code)
        assert r.returncode == 1, (code, r.stdout[-500:])
        assert f"pytest exited {code}" in r.stdout


def test_completed_run_with_failures_passes(tmp_path):
    r = run_check(tmp_path, 1)
    assert r.returncode == 0, r.stdout[-500:]
