"""Rule: `git clean -f` (without -n) deletes untracked files."""
import pytest
from guardlib import G, WT

BLOCKED = ["git clean -fd", "git clean -xdf", "git clean -nf --no-dry-run", "git clean --forc"]
ALLOWED = ["git clean -n", "git clean -nfd"]


@pytest.mark.parametrize("cmd", BLOCKED)
def test_blocked(cmd):
    assert G.check(cmd, WT)


@pytest.mark.parametrize("cmd", ALLOWED)
def test_allowed(cmd):
    assert G.check(cmd, WT) is None
