"""Rule: `rm -r -f` only inside a .worktrees/ entry, a temp/scratchpad dir, or a regenerable dir."""
import os

import pytest
from guardlib import G, WT

BLOCKED = [
    "rm -rf src", "rm -fr ~/projects", "rm -r -f build", "sudo rm --recursive --force /",
    "rm -rf .worktrees", "rm -rf $HOME/x", "cd /tmp && cd ~/p && rm -rf lib",
    "ls | xargs rm -rf", "ls | xargs -n 1 rm -rf", "xargs -I {} rm -rf {}", "sudo -u root rm -rf src",
    "find . -name x -exec rm -rf {} +", "rm -rf .worktrees/*", "rm -rf ~/p/.worktrees/*",
    r"find . -execdir rm -rf x \;", "doas rm -rf /",
]
ALLOWED = [
    "rm -rf .worktrees/x", "rm -rf ~/projects/a/.worktrees/x", "rm -rf /tmp/foo",
    f"rm -rf {os.environ.get('CLAUDE_JOB_DIR', '/tmp')}/y", "rm -f file", "rm -r dir",
    "rm -rf node_modules", "rm -rf .next", "rm -rf .worktrees/x/*",
]


@pytest.mark.parametrize("cmd", BLOCKED)
def test_blocked(cmd):
    assert G.check(cmd, WT)


@pytest.mark.parametrize("cmd", ALLOWED)
def test_allowed(cmd):
    assert G.check(cmd, WT) is None
