"""Rule: `git clean` (without -n) deletes untracked files; -f is not needed when clean.requireForce is false."""
import pytest
from guardlib import G, WT

BLOCKED = [
    "git -c clean.requireForce=false clean -d",  # Codex round 26: no -f needed when so configured
    "git clean -d",
    "git clean -e -h -f",  # Codex round 22: -h is the exclude value, not help
    "git clean --exclude --help -f",
    "git clean -fd", "git clean -xdf", "git clean -nf --no-dry-run", "git clean --forc",
           # a -n that is the value of -e/--exclude is a pattern, not a dry run
           "git clean -e -n -f", "git clean --exclude -n -f", "git clean --excl -n -f", "git clean --f"]
ALLOWED = ["git clean -n", "git clean -nfd", "git clean -e x -n -f", "git clean -f -h"]  # -h: Codex round 21, usage only


@pytest.mark.parametrize("cmd", BLOCKED)
def test_blocked(cmd):
    assert G.check(cmd, WT)


@pytest.mark.parametrize("cmd", ALLOWED)
def test_allowed(cmd):
    assert G.check(cmd, WT) is None
