"""Rule: removing a worktree that holds more than 10 MB of git-ignored data (data a merge never carried).

Only `# data-ok: <reason>` clears this gate. The gate cases run through decide() against real repos.
"""
import json
import os
import subprocess

import pytest
from guardlib import G, WT

BLOCKED = []
ALLOWED = ["git worktree remove .worktrees/x"]

GATE_CASES = [
    ("git worktree remove {big}", 2), ("git worktree remove {big} # data-ok: disposable", 0),
    ("git worktree remove {big} # destructive-ok: x", 2), ("git -C {td} worktree remove .worktrees/big", 2),
    ("git worktree remove --force {big}", 2), ("rm -rf {big}", 2), ("rm -rf {big} # data-ok: disposable", 0),
    ("git worktree remove {small}", 0), ("rm -rf {small}", 0), ("git worktree remove /nonexistent", 0),
    ("git worktree remove {td}", 0),  # a non-worktree-root directory: no opinion
    ("rm -rf {big}/data", 0),  # a path inside a worktree: no opinion
    ("rm -r {big}", 2),  # -r without -f deletes the same data
    ("wt={big}; git worktree remove --force \"$wt\"", 2),  # a literal assignment is followed
    ("git worktree remove \"$wt\"", 2), ("git worktree remove \"$base/big\"", 2),  # unknown target: fail closed
    ("cd \"$d\"; git worktree remove .worktrees/big", 2),  # relative to a directory the guard could not follow
]


@pytest.fixture(scope="module")
def repos(tmp_path_factory):
    td = str(tmp_path_factory.mktemp("wt"))

    def repo(name, size):
        d = os.path.join(td, ".worktrees", name)
        os.makedirs(os.path.join(d, "data"))
        subprocess.run(["git", "init", "-q", d], check=True)
        with open(os.path.join(d, ".gitignore"), "w") as f:
            f.write("data/\n")
        with open(os.path.join(d, "data", "blob"), "wb") as f:
            f.truncate(size)
        return d

    return {"td": td, "big": repo("big", 11 * 2**20), "small": repo("small", 10)}


@pytest.mark.parametrize("cmd", ALLOWED)
def test_allowed(cmd):
    assert G.check(cmd, WT) is None


@pytest.mark.parametrize("template,want", GATE_CASES)
def test_gate(repos, template, want):
    cmd = template.format(**repos)
    assert G.decide(cmd, WT)[0] == want, cmd


def test_unreadable_worktree_fails_closed(tmp_path):
    d = tmp_path / ".worktrees" / "corrupt"
    subprocess.run(["git", "init", "-q", str(d)], check=True)
    (d / ".git" / "index").write_bytes(b"not an index")  # git status fails; the data is still on disk
    assert G.worktree_data_blocks(str(d))


def test_data_ok_is_logged(repos):
    logs = G.decide("git worktree remove {big} # data-ok: x".format(**repos), WT)[2]
    assert any(entry.get("event") == "worktree_data_ok" for entry in logs), logs


def test_data_block_message_offers_data_ok_and_the_user_command(repos):
    cmd = "git worktree remove {big}".format(**repos)
    code, msg, _ = G.decide(cmd, WT)
    assert code == 2
    assert "data-ok" in msg and f"`! {cmd}`" in msg
    assert "destructive-ok" not in msg


def test_log_event_writes_to_configured_file(tmp_path, monkeypatch):
    log = tmp_path / "sub" / "guard.jsonl"
    monkeypatch.setenv("DESTRUCTIVE_GUARD_LOG", str(log))
    G.log_event({"event": "worktree_data_ok"}, "git worktree remove x # data-ok: y", str(tmp_path))
    entry = json.loads(log.read_text().splitlines()[-1])
    assert entry["event"] == "worktree_data_ok" and entry["cwd"] == str(tmp_path)
