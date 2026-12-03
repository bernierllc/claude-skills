"""Rule: `git push` that forces (any form), pushes every branch, or lands on `main`."""
import pytest
from guardlib import G, WT

BLOCKED = [
    "git push -o -n origin main", "git push --push-option -n origin main",  # -n is the option's value
    "git push --force", "git push -f origin x", "git push --force-with-lease origin x",
    "git push origin +x", "git push origin main", "git push origin HEAD:main",
    "git push origin x:refs/heads/main", "git push --mirror", "FOO=1 git push -f", "env -u X git push -f",
    "timeout 5 git push -f", "git push origin $B:main", "stdbuf -o0 git push -f",
    # --all/--branches push every local branch, main included
    "git push --all origin", "git push --branches", "git push origin --all",
    # a destination the guard cannot read could be main
    "git push origin \"HEAD:$B\"", "git push origin \"$B\"",
    # the last of --dry-run/--no-dry-run wins; wildcard and matching refspecs reach main; abbreviations count
    "git push --dry-run --no-dry-run origin main", "git push -n --no-dry-run origin main",
    "git push origin 'refs/heads/*:refs/heads/*'", "git push origin ':'", "git push --forc origin x",
    "git push --al origin", "git push --force-with-lea origin x",
]
ALLOWED = [
    "git push origin feat/x", "git push -u origin fix/y", "git push --dry-run origin main",
    "git push -n -f origin main", "git push origin \"$(git branch --show-current)\"",
    "B=feat/x; git push origin \"$B\"",
]


@pytest.mark.parametrize("cmd", BLOCKED)
def test_blocked(cmd):
    assert G.check(cmd, WT)


@pytest.mark.parametrize("cmd", ALLOWED)
def test_allowed(cmd):
    assert G.check(cmd, WT) is None
