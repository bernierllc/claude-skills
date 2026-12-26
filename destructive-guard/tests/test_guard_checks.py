"""Guard-level checks that belong to no single rule: speed on pathological input and the case totals."""
import time

import pytest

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
    assert sum(len(m.BLOCKED) for m in RULE_MODULES) == 321  # 131 + 17 Codex round-2 + 17 round-3 + 22 round-4 + 16 round-5 + 8 round-6 + 2 round-7 + 5 round-8 + 4 round-9 + 8 round-10 + 4 round-11 + 2 round-12 + 2 round-13 + 1 round-14 + 1 round-15 + 3 round-16 + 3 round-17 + 1 round-18 + 3 round-19 + 5 round-20 + 5 round-21 + 4 round-22 + 3 round-23 + 4 round-24 + 3 round-25 + 6 round-26 + 3 round-27 + 4 round-28 + 5 round-29 + 5 round-30 + 4 round-31 + 5 round-32 + 3 round-33 + 3 round-34 + 3 round-35 + 2 round-36 + 4 round-38 cases on #188
    assert sum(len(m.ALLOWED) for m in RULE_MODULES) == 114  # + 2 round-8 + 3 round-10 + 3 round-20 + 1 round-21 + 2 round-22 + 2 round-23 + 2 round-25 + 2 round-26 + 1 round-27 + 3 round-28 + 2 round-29 + 2 round-30 + 3 round-31 (one moved to BLOCKED) + 3 round-32 + 2 round-33 + 1 round-34 + 1 round-38 on #188


# bash starts a comment only at an unquoted `#`, and ends it at the newline even after a backslash
QUOTED_HASH = [
    ("gh issue create --title t \\\n  --body 'see #479 for context' \\\n  --label x",
     ["gh", "issue", "create", "--title", "t", "--body", "see #479 for context", "--label", "x"]),
    ('gh issue comment 1 --body "line one #479\nline two" \\\n  -R o/r',
     ["gh", "issue", "comment", "1", "--body", "line one #479\nline two", "-R", "o/r"]),
]
REAL_COMMENT = ["echo hi # note \\\ngit reset --hard", 'echo "a" # c \\\ngit reset --hard']


@pytest.mark.parametrize("cmd, words", QUOTED_HASH)
def test_quoted_hash_is_not_a_comment(cmd, words):
    assert G.check(cmd, WT) is None
    # the body and what follows it are still there
    assert [w.translate(G._unhide) for w in next(iter(G.segments(G.resolve(G.join_continuations(cmd)), raw=True)))] == words


@pytest.mark.parametrize("cmd", REAL_COMMENT)
def test_command_after_a_comment_ending_in_a_backslash_is_checked(cmd):
    assert "git reset --hard" in (G.check(cmd, WT) or "")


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


@pytest.mark.parametrize("stdin", [
    '{"tool_name": "Bash", "tool_input": {}}', '{"tool_name": "Bash", "tool_input": {"command": 42}}',
    '{"tool_name": "Bash", "tool_input": "git reset --hard"}', '{"tool_name": "Bash"}',
])
def test_main_blocks_bash_input_without_a_string_command(stdin):
    r = run_main(stdin)
    assert r.returncode == 2 and "tool_input.command" in r.stderr


def test_block_message_names_no_maintainer_script():
    msg = G.decide("git branch -D x", WT)[1]
    # the advice is the user's own command, not a script this repo does not ship
    assert ".sh" not in msg and "scripts/" not in msg and "! git branch -D x" in msg


def test_main_ignores_other_tools():
    assert run_main('{"tool_name": "Read", "tool_input": {"file_path": "/x"}}').returncode == 0


def test_main_blocks_with_the_user_command():
    r = run_main('{"tool_name": "Bash", "tool_input": {"command": "git branch -D x"}, "cwd": "/tmp"}')
    assert r.returncode == 2 and "`! git branch -D x`" in r.stderr


def test_main_allows_a_safe_command():
    r = run_main('{"tool_name": "Bash", "tool_input": {"command": "git status"}, "cwd": "/tmp"}')
    assert r.returncode == 0 and r.stderr == ""
