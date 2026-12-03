"""Rule: `git reset --hard` discards uncommitted work."""
import pytest
from guardlib import G, WT

BLOCKED = [
    "git reset --hard", "git -C ../a reset --hard origin/main", "nice -n 5 git reset --hard",
    "env -S 'git reset --hard'",
]
ALLOWED = ["git reset --soft HEAD~1", "git reset HEAD file"]


@pytest.mark.parametrize("cmd", BLOCKED)
def test_blocked(cmd):
    assert G.check(cmd, WT)


@pytest.mark.parametrize("cmd", ALLOWED)
def test_allowed(cmd):
    assert G.check(cmd, WT) is None
