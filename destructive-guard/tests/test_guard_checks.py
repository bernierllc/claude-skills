"""Guard-level checks that belong to no single rule: speed on pathological input and the case totals."""
import time

import test_readonly_exemptions
import test_rule_curl_writes
import test_rule_git_branch_D
import test_rule_git_clean
import test_rule_git_push
import test_rule_git_reset
import test_rule_git_stash
import test_rule_git_worktree_data
import test_rule_railway
import test_rule_recursion
import test_rule_rm
import test_rule_supabase
from guardlib import G, WT

RULE_MODULES = [
    test_rule_rm, test_rule_git_reset, test_rule_git_push, test_rule_git_clean, test_rule_git_stash,
    test_rule_git_branch_D, test_rule_git_worktree_data, test_rule_supabase, test_rule_railway,
    test_rule_curl_writes, test_readonly_exemptions, test_rule_recursion,
]


def test_nested_substitution_is_fast():
    t = time.time()
    G.check("echo " + "$(" * 30 + "x" + ")" * 30, WT)
    assert time.time() - t < 0.5


def test_flat_case_totals():
    # the plan's flat totals: the per-rule split must not drop or duplicate a case
    assert sum(len(m.BLOCKED) for m in RULE_MODULES) == 96
    assert sum(len(m.ALLOWED) for m in RULE_MODULES) == 63


def run_main(stdin):
    import subprocess
    import sys
    from guardlib import SCRIPTS
    return subprocess.run([sys.executable, "-I", f"{SCRIPTS}/destructive-guard.py"], input=stdin,
                          capture_output=True, text=True, timeout=30)


def test_main_blocks_malformed_input():
    r = run_main("{not json")
    assert r.returncode == 2 and "not JSON" in r.stderr


def test_main_blocks_non_object_input():
    r = run_main("[1, 2]")
    assert r.returncode == 2 and "not a JSON object" in r.stderr


def test_main_ignores_other_tools():
    assert run_main('{"tool_name": "Read", "tool_input": {"file_path": "/x"}}').returncode == 0


def test_main_blocks_with_the_user_command():
    r = run_main('{"tool_name": "Bash", "tool_input": {"command": "git branch -D x"}, "cwd": "/tmp"}')
    assert r.returncode == 2 and "`! git branch -D x`" in r.stderr


def test_main_allows_a_safe_command():
    r = run_main('{"tool_name": "Bash", "tool_input": {"command": "git status"}, "cwd": "/tmp"}')
    assert r.returncode == 0 and r.stderr == ""
