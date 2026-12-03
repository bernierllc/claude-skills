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
    # Codex round 4 on #188: another repository's branch is not looked up
    "git --git-dir=/x/.git push origin HEAD",
    "git --work-tree /x push origin HEAD", "GIT_DIR=/x/.git git push origin HEAD",
    # Codex round 10 on #188: `--repo` names the remote, so every positional is a refspec
    "git push --repo=origin HEAD:main", "git push --repo=origin +HEAD:feat/x", "git push --repo origin HEAD:main",
    "git -c remote.origin.push=+HEAD:main push origin",  # Codex round 11 on #188: config picks the refspec
]
ALLOWED = [
    "git push origin feat/x", "git push -u origin fix/y", "git push --dry-run origin main",
    "git push -n -f origin main", "git push origin \"$(git branch --show-current)\"",
    "B=feat/x; git push origin \"$B\"",
]


@pytest.mark.parametrize("cmd", BLOCKED)
def test_blocked(cmd):
    assert G.check(cmd, WT)


def test_glued_dash_c_reads_that_repos_branch(tmp_path):
    import subprocess
    subprocess.run(["git", "init", "-q", "-b", "main", str(tmp_path)], check=True)
    assert "main" in G.check(f"git -C{tmp_path} push origin HEAD", "/tmp")  # Codex round 4 on #188


def test_branch_lookup_failure_blocks(monkeypatch):
    import subprocess

    def timeout(*a, **k):
        raise subprocess.TimeoutExpired(a[0], 5)
    monkeypatch.setattr(G.subprocess, "run", timeout)
    assert "current branch" in G.check("git push origin HEAD", WT)  # Codex round 7 on #188: unknown is not "not main"


@pytest.mark.parametrize("cmd", ALLOWED)
def test_allowed(cmd):
    assert G.check(cmd, WT) is None


@pytest.mark.parametrize("key,value,blocked", [("remote.origin.push", "+HEAD:main", True),
                                               ("push.default", "matching", True), ("push.default", "simple", False)])
def test_repo_config_that_picks_the_refspec(tmp_path, key, value, blocked):
    # Codex round 11 on #188: with no refspec on the command line, git pushes what config says
    import subprocess
    subprocess.run(["git", "init", "-q", "-b", "feat/x", str(tmp_path)], check=True)
    subprocess.run(["git", "-C", str(tmp_path), "config", key, value], check=True)
    assert bool(G.check("git push origin", str(tmp_path))) is blocked


@pytest.mark.parametrize("cmd, blocked", [
    # Codex round 12 on #188: a config written earlier in the command can choose what a bare push pushes
    ("git config remote.origin.push +HEAD:main && git push origin", True),
    ("git config push.default matching; git push", True),
    ("git con\"fig\" remote.origin.push +HEAD:main && git push origin", True),
    ("git config user.name x && git push origin feat/x", False),
])
def test_push_config_written_earlier_in_the_command(tmp_path, cmd, blocked):
    import subprocess
    subprocess.run(["git", "init", "-q", "-b", "feat/x", str(tmp_path)], check=True)
    assert bool(G.check(cmd, str(tmp_path))) is blocked
