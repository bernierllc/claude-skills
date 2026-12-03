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
