"""Rule: an indirect-exec word (xargs, eval, exec, source, -exec) blocks only where the shell would run it. Inside a plain
reader's own arguments (a grep pattern, a file name) it is data. Every command that can run what it is given keeps the
strict check, so no true positive is lost."""
import pytest
from guardlib import FIX, N, check

MSG = "fed by xargs/eval/exec/source"

# False positives reported by EEA (FRICTION work:gh-api-write-guard-false-positive): read-only greps.
ALLOWED = [
    "/usr/bin/grep -n 'api eval' notes.md",
    "grep -il 'issues api' plans/*.md | head",
    "grep -il 'webhook' plans/a.md; grep -il 'source of truth' plans/a.md",
    "grep -n 'xargs\\|eval\\|exec' hooks/gh-api-write-guard.py",
    "grep -n \"xargs\" ~/.claude/hooks/gh-api-write-guard.py",
    "cat notes-on-xargs-and-api.md",
    "ls | grep -c 'api eval'",
    # echo/printf only print their arguments, and a shell comment is not a word the shell runs.
    # Both were judged false positives in the denial corpus; a printf feeding a pipe still blocks (test_e2_scope.py).
    "printf %s 'grep \"gh api -X DELETE repos/example/demo/rulesets/1\"'",
    "grep() { sh -c \"$1\"; }; printf %s 'grep \"gh api -X DELETE repos/a/b/rulesets/1\"'",
    "cat notes.md # api eval",
]

# True positives that must still block: the word is in command position, behind a wrapper, or reaches a runner.
BLOCKED = [
    f"echo 'api -X DELETE {N}/rulesets/1' | xargs gh",
    f"xargs gh api -X DELETE {N}/rulesets/1",
    f"eval 'gh api -X DELETE {N}/rulesets/1'",
    f"eval \"gh api -X DELETE {N}/rulesets/1\"",
    f"exec gh api -X DELETE {N}/rulesets/1",
    f"source {FIX}/x.sh; gh api repos/a/b",
    "find . -exec gh api repos/a/b \\;",
    "find . -execdir gh api repos/a/b \\;",
    "sudo xargs gh api repos/a/b",
    "env xargs gh api repos/a/b",
    "FOO=1 xargs gh api repos/a/b",
    "parallel gh api repos/a/b ::: x",
    "gh api repos/a/b $(xargs echo)",
    "grep x $(xargs gh api repos/a/b)",
    "grep() { bash -c \"$1\"; }; grep 'eval \"printf api\"'",
    "bash -c 'e\"val\" \"$@\"' _ printf api",
    "bash -s -- printf api <<< 'eval \"$@\"'",
    "./tools/grep -F 'api eval' notes.md",
    "tools/ls -l 'api xargs'",
    "printf '' | grep -F 'api rulesets $@'",
    "cat < 'api eval'",
    "/usr/bin/grep -F 'api eval' /dev/null | | /bin/cat /dev/null",
    "/usr/bin/grep -F 'api eval' /dev/null ; ; /bin/cat /dev/null",
    "| /usr/bin/grep -F 'api eval' /dev/null",
    "/usr/bin/grep -F 'api eval' /dev/null |",
    "/usr/bin/grep -F 'api eval' /dev/null || /bin/ls -d /dev/null",
    "/bin/cat /dev/null\n/usr/bin/grep -F 'api eval' /dev/null",
    "/usr/bin/grep -F 'api eval' ~root/null",
    "/usr/bin/grep -F 'api eval' ~+/null",
    "/bin/cat /dev/null |\\\n& /usr/bin/grep -F 'api eval'",
    "/bin/cat /dev/null & /usr/bin/grep -F 'api eval'",
    "/usr/bin/grep -F 'api gh repo \"edit\" --default-branch main' notes.md",
    "/usr/bin/grep -F 'api cu\"rl\" -X POST https://example.invalid/repos/example/demo' notes.md",
    "/usr/bin/cat notes.md |& /usr/bin/grep -F 'api eval'",
    "grep\r -F 'api eval' notes.md",
    "/usr/bin/grep -F 'gh repo edit --default-branch main' notes.md",
    "echo x | grep y; xargs gh api repos/a/b",
    "$READER xargs gh api repos/a/b",
    "bash -c 'xargs gh api repos/a/b'",
    f"grep x f; bash -c 'gh api -X DELETE {N}/rulesets/1'",
    f"grep -c x f | sh -c 'gh api -X DELETE {N}/rulesets/1'",
    f"env grep x f; gh api -X DELETE {N}/rulesets/1",
    f"gh api -X DELETE {N}/rulesets/1 | grep x",
]


@pytest.mark.parametrize("cmd", ALLOWED)
def test_reader_with_indirect_words_is_allowed(cmd):
    assert not check(cmd), cmd


@pytest.mark.parametrize("cmd", BLOCKED)
def test_runner_with_indirect_words_still_blocks(cmd):
    assert check(cmd), cmd
