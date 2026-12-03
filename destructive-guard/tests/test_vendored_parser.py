"""Step 2.1: the guard loads the parser copy installed beside it, never another skill's file."""
import importlib.util
import os
import shutil
import subprocess
import sys

SCRIPTS = os.path.join(os.path.dirname(__file__), "..", "scripts")


def _load(path):
    spec = importlib.util.spec_from_file_location("guard", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_vendored_parser_loaded():
    g = _load(os.path.join(SCRIPTS, "destructive-guard.py"))
    assert g.PR_GUARD == os.path.join(os.path.abspath(SCRIPTS), "vendored_pr_guard.py")
    assert g._pr_guard is not None and g.segments is not g._crude_segments


def test_missing_vendored_parser_falls_back_to_crude_split(tmp_path):
    shutil.copy(os.path.join(SCRIPTS, "destructive-guard.py"), tmp_path / "destructive-guard.py")
    g = _load(str(tmp_path / "destructive-guard.py"))
    assert g._pr_guard is None and g.segments is g._crude_segments


def test_selftest_passes():
    r = subprocess.run([sys.executable, "-I", os.path.join(SCRIPTS, "destructive-guard.py"), "--selftest"],
                       capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr
