"""Rule: `git stash drop` and `git stash clear` destroy stashed work."""
import pytest
from guardlib import G, WT

BLOCKED = ["git stash drop", "git stash clear", "EMPTY=; git stash dr${EMPTY}op"]
ALLOWED = ["git stash pop", "git stash list"]


@pytest.mark.parametrize("cmd", BLOCKED)
def test_blocked(cmd):
    assert G.check(cmd, WT)


@pytest.mark.parametrize("cmd", ALLOWED)
def test_allowed(cmd):
    assert G.check(cmd, WT) is None
