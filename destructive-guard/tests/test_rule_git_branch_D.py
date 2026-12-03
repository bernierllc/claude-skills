"""Rule: `git branch -D` (or -d with --force) deletes a branch that may be unmerged."""
import pytest
from guardlib import G, WT

BLOCKED = ["git branch -D x", "git branch -d -f x", "git branch --delete --force x",
           "git branch --delete --forc feat/x", "git branch --d --f x"]
ALLOWED = ["git branch -d merged", "git branch --list"]


@pytest.mark.parametrize("cmd", BLOCKED)
def test_blocked(cmd):
    assert G.check(cmd, WT)


@pytest.mark.parametrize("cmd", ALLOWED)
def test_allowed(cmd):
    assert G.check(cmd, WT) is None
