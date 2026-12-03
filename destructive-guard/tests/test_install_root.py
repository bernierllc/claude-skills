"""install-root.sh against a temp root: real generated files through the real validator, no sudo.

AGENT_GUARD_TEST_ROOT puts every path under a temp directory and lets the current user stand in for
root and SUDO_USER. The release comes from a throwaway git repo with two tags, A and B.
"""
import json
import os
import shutil
import stat
import subprocess
import zlib

import pytest

GUARD_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
RELEASES = "usr/local/libexec/agent-guard/releases"
SETTINGS = "Library/Application Support/ClaudeCode/managed-settings.json"
GIT = ["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", "-c", "commit.gpgsign=false",
       "-c", "tag.gpgsign=false", "-c", "core.hooksPath=/dev/null"]


def cmd_for(sha):
    return f"/usr/bin/python3 -I -S /usr/local/libexec/agent-guard/releases/{sha}/destructive-guard.py"


def handler(sha):
    return {"type": "command", "command": cmd_for(sha), "timeout": 10, "onFailure": "block"}


def git(repo, *args):
    return subprocess.run(GIT + ["-C", repo] + list(args), check=True, capture_output=True, text=True).stdout.strip()


@pytest.fixture(scope="module")
def repo(tmp_path_factory):
    """A git repo carrying this skill, tagged A, then B with a changed guard."""
    d = str(tmp_path_factory.mktemp("repo"))
    git(d, "init", "-q")
    dst = os.path.join(d, "destructive-guard")
    os.makedirs(os.path.join(dst, "scripts"))
    for name in ("destructive-guard.py", "vendored_pr_guard.py"):
        shutil.copy(os.path.join(GUARD_DIR, "scripts", name), os.path.join(dst, "scripts", name))
    for name in ("install-root.sh", "install_root.py"):
        shutil.copy(os.path.join(GUARD_DIR, name), os.path.join(dst, name))
    git(d, "add", "-A")
    git(d, "commit", "-qm", "a")
    git(d, "tag", "A")
    with open(os.path.join(dst, "scripts", "destructive-guard.py"), "a") as f:
        f.write("# release B\n")
    git(d, "commit", "-qam", "b")
    git(d, "tag", "B")
    return {"dir": d, "A": git(d, "rev-parse", "A^{commit}"), "B": git(d, "rev-parse", "B^{commit}")}


@pytest.fixture
def root(tmp_path):
    r = tmp_path / "root"
    r.mkdir(mode=0o755)
    return str(r)


def install(repo, root, *args, **env):
    e = dict(os.environ, AGENT_GUARD_TEST_ROOT=root, AGENT_GUARD_TEST_CLAUDE_VERSION="2.1.325 (Claude Code)")
    e.update(env)
    return subprocess.run([os.path.join(repo["dir"], "destructive-guard", "install-root.sh")] + list(args),
                          capture_output=True, text=True, env=e, timeout=60)


def settings_path(root):
    return os.path.join(root, SETTINGS)


def read_settings(root):
    with open(settings_path(root)) as f:
        return json.load(f)


def write_settings(root, data):
    os.makedirs(os.path.dirname(settings_path(root)), exist_ok=True)
    with open(settings_path(root), "w") as f:
        json.dump(data, f)


def raw(root):
    with open(settings_path(root), "rb") as f:
        return f.read()


def ok(r):
    assert r.returncode == 0, r.stdout + r.stderr
    return r


def test_first_install(repo, root):
    ok(install(repo, root, "A", repo["A"]))
    assert read_settings(root) == {"hooks": {"PreToolUse": [{"matcher": "Bash", "hooks": [handler(repo["A"])]}]}}
    rel = os.path.join(root, RELEASES, repo["A"])
    assert sorted(os.listdir(rel)) == ["MANIFEST.sha256", "destructive-guard.py", "vendored_pr_guard.py"]
    assert stat.S_IMODE(os.stat(rel).st_mode) == 0o755
    assert stat.S_IMODE(os.stat(os.path.join(rel, "destructive-guard.py")).st_mode) == 0o755
    assert stat.S_IMODE(os.stat(os.path.join(rel, "vendored_pr_guard.py")).st_mode) == 0o644
    assert not os.path.exists(rel + ".tmp")
    # the installed hook command runs and blocks
    p = subprocess.run(["/usr/bin/python3", "-I", "-S", os.path.join(rel, "destructive-guard.py")],
                       input='{"tool_name": "Bash", "tool_input": {"command": "git reset --hard"}}',
                       capture_output=True, text=True)
    assert p.returncode == 2 and f"release {repo['A']}" in p.stderr


def test_a_b_a_by_reinstalling(repo, root):
    ok(install(repo, root, "A", repo["A"]))
    ok(install(repo, root, "B", repo["B"]))
    assert read_settings(root)["hooks"]["PreToolUse"][0]["hooks"] == [handler(repo["B"])]
    r = ok(install(repo, root, "A", repo["A"]))
    assert "reusing" in r.stdout
    assert read_settings(root)["hooks"]["PreToolUse"] == [{"matcher": "Bash", "hooks": [handler(repo["A"])]}]
    assert {repo["A"], repo["B"]} <= set(os.listdir(os.path.join(root, RELEASES)))


def test_installing_a_twice_changes_nothing(repo, root):
    ok(install(repo, root, "A", repo["A"]))
    before, mtime = raw(root), os.stat(settings_path(root)).st_mtime_ns
    r = ok(install(repo, root, "A", repo["A"]))
    assert "nothing to switch" in r.stdout
    assert raw(root) == before and os.stat(settings_path(root)).st_mtime_ns == mtime


def test_killed_between_temp_write_and_rename(repo, root):
    ok(install(repo, root, "A", repo["A"]))
    before = raw(root)
    r = install(repo, root, "B", repo["B"], AGENT_GUARD_TEST_KILL_BEFORE_RENAME="1")
    assert r.returncode == 137
    assert raw(root) == before  # still release A
    assert os.path.exists(settings_path(root) + ".tmp")
    ok(install(repo, root, "B", repo["B"]))
    assert read_settings(root)["hooks"]["PreToolUse"][0]["hooks"] == [handler(repo["B"])]
    assert not os.path.exists(settings_path(root) + ".tmp")


def user_hook(root, present=True, command="python3 ~/.claude/hooks/destructive-guard.py"):
    home = os.path.join(root, "home")
    os.makedirs(os.path.join(home, ".claude", "hooks"), exist_ok=True)
    script = os.path.join(home, ".claude", "hooks", "destructive-guard.py")
    with open(script, "w") as f:
        f.write("# user copy\n")
    hooks = [{"matcher": "Bash", "hooks": [{"type": "command", "command": command}]}]
    with open(os.path.join(home, ".claude", "settings.json"), "w") as f:
        json.dump({"hooks": {"PreToolUse": hooks if present else []}}, f)


def test_uninstall_before_migration_removes_handler_and_empty_file(repo, root):
    ok(install(repo, root, "A", repo["A"]))
    user_hook(root)
    ok(install(repo, root, "--uninstall"))
    assert not os.path.exists(settings_path(root))
    assert "nothing to uninstall" in ok(install(repo, root, "--uninstall")).stdout


def test_uninstall_keeps_everything_else(repo, root):
    audit = {"type": "command", "command": "/usr/bin/python3 -I -S /usr/local/libexec/agent-guard/releases/"
             + "0" * 40 + "/audit.py"}
    write_settings(root, {"autoCompactWindow": 300000,
                          "hooks": {"PreToolUse": [{"matcher": "Bash", "hooks": [handler(repo["A"]), audit]}]}})
    ok(install(repo, root, "A", repo["A"]))
    user_hook(root)
    ok(install(repo, root, "--uninstall"))
    assert read_settings(root) == {"autoCompactWindow": 300000,
                                   "hooks": {"PreToolUse": [{"matcher": "Bash", "hooks": [audit]}]}}


def test_uninstall_refused_after_migration(repo, root):
    ok(install(repo, root, "A", repo["A"]))
    user_hook(root, present=False)
    before = raw(root)
    r = install(repo, root, "--uninstall")
    assert r.returncode == 1 and "unguarded" in r.stderr
    assert raw(root) == before


def test_uninstall_refused_when_user_guard_is_not_under_bash(repo, root):
    ok(install(repo, root, "A", repo["A"]))
    user_hook(root)
    path = os.path.join(root, "home", ".claude", "settings.json")
    with open(path) as f:
        data = json.load(f)
    data["hooks"]["PreToolUse"][0]["matcher"] = "Write"
    with open(path, "w") as f:
        json.dump(data, f)
    before = raw(root)
    r = install(repo, root, "--uninstall")
    assert r.returncode == 1 and "unguarded" in r.stderr
    assert raw(root) == before


@pytest.mark.parametrize("command", [
    "echo ~/.claude/hooks/destructive-guard.py",  # names the script but does not run it
    "python3 ~/.claude/hooks/destructive-guard.py || true",  # runs it but discards its block
    "cat ~/.claude/hooks/destructive-guard.py",
    # Codex round 3 on #188: these name the guard but python never runs it
    "python3 -V ~/.claude/hooks/destructive-guard.py", "python3 --version ~/.claude/hooks/destructive-guard.py",
    "python3 -c pass ~/.claude/hooks/destructive-guard.py", "python3 ~/.claude/hooks/destructive-guard.py --selftest",
    # Codex round 4 on #188: single quotes keep $HOME literal, so this path never exists
    "python3 '${HOME}/.claude/hooks/destructive-guard.py'", 'python3 "$HOME/.claude/hooks/destructive-guard.py"',
    "python3 \\$HOME/.claude/hooks/destructive-guard.py",
])
def test_uninstall_refused_when_user_hook_does_not_run_the_guard(repo, root, command):
    ok(install(repo, root, "A", repo["A"]))
    user_hook(root, command=command)
    before = raw(root)
    r = install(repo, root, "--uninstall")
    assert r.returncode == 1 and "unguarded" in r.stderr
    assert raw(root) == before


@pytest.mark.parametrize("command", ["/usr/bin/env python3 -I $HOME/.claude/hooks/destructive-guard.py",
                                     "~/.claude/hooks/destructive-guard.py"])
def test_uninstall_accepts_a_hook_that_runs_the_guard(repo, root, command):
    ok(install(repo, root, "A", repo["A"]))
    user_hook(root, command=command)
    ok(install(repo, root, "--uninstall"))


def test_uninstall_refused_when_user_script_missing(repo, root):
    ok(install(repo, root, "A", repo["A"]))
    user_hook(root)
    os.unlink(os.path.join(root, "home", ".claude", "hooks", "destructive-guard.py"))
    assert install(repo, root, "--uninstall").returncode == 1


@pytest.mark.parametrize("name,settings", [
    ("duplicate guard handler", lambda a: {"hooks": {"PreToolUse": [
        {"matcher": "Bash", "hooks": [handler(a)]}, {"matcher": "Bash", "hooks": [handler(a)]}]}}),
    ("guard under a Write matcher", lambda a: {"hooks": {"PreToolUse": [{"matcher": "Write", "hooks": [handler(a)]}]}}),
    ("guard under a widened matcher", lambda a: {"hooks": {"PreToolUse": [{"matcher": "Bash|Write", "hooks": [handler(a)]}]}}),
    ("non-exact guard handler", lambda a: {"hooks": {"PreToolUse": [{"matcher": "Bash", "hooks": [
        {"type": "command", "command": cmd_for(a) + " --verbose"}]}]}}),
    ("user-path guard handler", lambda a: {"hooks": {"PreToolUse": [{"matcher": "Bash", "hooks": [
        {"type": "command", "command": "python3 ~/.claude/hooks/destructive-guard.py"}]}]}}),
])
def test_ambiguous_settings_refused_unchanged(repo, root, name, settings):
    write_settings(root, settings(repo["A"]))
    before = raw(root)
    r = install(repo, root, "B", repo["B"])
    assert r.returncode == 1 and "fix it by hand" in r.stderr, name
    assert raw(root) == before
    assert not os.path.exists(os.path.join(root, RELEASES, repo["B"]))  # refused before anything changed


def test_unrelated_handlers_and_keys_survive(repo, root):
    audit = {"type": "command", "command": "/usr/bin/python3 -I -S /usr/local/libexec/agent-guard/releases/"
             + "1" * 40 + "/audit.py"}
    sibling = {"type": "command", "command": "/usr/local/bin/other-hook", "timeout": 5}
    write_settings(root, {"autoCompactWindow": 300000, "model": "x", "hooks": {
        "PreToolUse": [{"matcher": "Write", "hooks": [audit]},
                       {"matcher": "Bash", "hooks": [sibling, handler(repo["A"])]}],
        "PostToolUse": [{"matcher": "Bash", "hooks": [sibling]}]}})
    ok(install(repo, root, "B", repo["B"]))
    assert read_settings(root) == {"autoCompactWindow": 300000, "model": "x", "hooks": {
        "PreToolUse": [{"matcher": "Write", "hooks": [audit]},
                       {"matcher": "Bash", "hooks": [sibling, handler(repo["B"])]}],
        "PostToolUse": [{"matcher": "Bash", "hooks": [sibling]}]}}


def test_guard_added_as_its_own_bash_block(repo, root):
    write_settings(root, {"autoCompactWindow": 300000})
    ok(install(repo, root, "A", repo["A"]))
    assert read_settings(root) == {"autoCompactWindow": 300000,
                                   "hooks": {"PreToolUse": [{"matcher": "Bash", "hooks": [handler(repo["A"])]}]}}


def test_tag_must_resolve_to_sha(repo, root):
    r = install(repo, root, "A", repo["B"])
    assert r.returncode == 1 and "not " + repo["B"] in r.stderr
    assert not os.path.exists(settings_path(root))


def test_old_claude_code_refused(repo, root):
    r = install(repo, root, "A", repo["A"], AGENT_GUARD_TEST_CLAUDE_VERSION="2.1.294 (Claude Code)")
    assert r.returncode == 1 and "older than 2.1.295" in r.stderr


def test_writable_ancestor_refused(repo, root):
    os.makedirs(os.path.join(root, "usr", "local"))
    os.chmod(os.path.join(root, "usr", "local"), 0o775)
    r = install(repo, root, "A", repo["A"])
    assert r.returncode == 1 and "writable" in r.stderr
    assert not os.path.exists(os.path.join(root, "usr", "local", "libexec"))


def test_tampered_release_is_not_reused(repo, root):
    ok(install(repo, root, "A", repo["A"]))
    path = os.path.join(root, RELEASES, repo["A"], "vendored_pr_guard.py")
    with open(path, "a") as f:
        f.write("# tampered\n")
    r = install(repo, root, "A", repo["A"])
    assert r.returncode == 1 and "does not match its manifest" in r.stderr


def test_altered_git_object_refused(repo, root, tmp_path):
    # a copy of the repo whose blob for vendored_pr_guard.py at A holds other bytes under the same id
    d = str(tmp_path / "repo")
    shutil.copytree(repo["dir"], d)
    oid = git(d, "rev-parse", f"{repo['A']}:destructive-guard/scripts/vendored_pr_guard.py")
    obj = os.path.join(d, ".git", "objects", oid[:2], oid[2:])
    os.chmod(obj, 0o644)
    body = b"print('not the guard')\n"
    with open(obj, "wb") as f:
        f.write(zlib.compress(b"blob %d\0" % len(body) + body))
    r = install({"dir": d}, root, "A", repo["A"])
    assert r.returncode == 1 and "does not hash to its id" in r.stderr
    assert not os.path.exists(os.path.join(root, RELEASES, repo["A"]))


def test_reused_release_must_hold_the_fetched_files(repo, root):
    # release A's directory holding release B's files under B's own (self-consistent) manifest
    ok(install(repo, root, "B", repo["B"]))
    rel = os.path.join(root, RELEASES)
    os.rename(os.path.join(rel, repo["B"]), os.path.join(rel, repo["A"]))
    r = install(repo, root, "A", repo["A"])
    assert r.returncode == 1 and "differ from release" in r.stderr
