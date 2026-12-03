"""Rule: `rm -r` (with or without -f) only inside a .worktrees/ entry, a temp/scratchpad dir, or a regenerable dir."""
import os

import pytest
from guardlib import G, WT

BLOCKED = [
    # Codex round 3 on #188: a cd that may not run, or not alone, leaves the directory unknown
    "false && cd /tmp; rm -r important", "true || cd /tmp; rm -r important", "cd /tmp extra; rm -r important",
    "cd /tmp >/nonexistent-dir-dg/file; rm -r important", "cd /tmp | cat; rm -r important",
    "if false; then cd /tmp; fi; rm -r important",
    "rm -rf src", "rm -fr ~/projects", "rm -r -f build", "sudo rm --recursive --force /",
    "rm -rf .worktrees", "rm -rf $HOME/x", "cd /tmp && cd ~/p && rm -rf lib",
    "ls | xargs rm -rf", "ls | xargs -n 1 rm -rf", "xargs -I {} rm -rf {}", "sudo -u root rm -rf src",
    "find . -name x -exec rm -rf {} +", "rm -rf .worktrees/*", "rm -rf ~/p/.worktrees/*",
    r"find . -execdir rm -rf x \;", "doas rm -rf /",
    # -r alone deletes every writable file; -f only adds the read-only ones
    "rm -r dir", "rm -r /important", "rm -R src",
    # `cd -` and bare `cd` move the directory too, so later relative paths are not the old ones
    "cd /tmp; cd -; rm -rf important", "cd /tmp; cd; rm -rf important",
    # a failed `cd` leaves the shell where it was, and `;` still runs the rm there
    "cd /tmp/nonexistent-destructive-guard-r2; rm -r important",
    # a directory the guard cannot follow makes relative paths unknown
    'cd "$d"; rm -rf .worktrees/x', "pushd /tmp; rm -rf x",
    # Codex round 4 on #188: braces, a cd option, and a binding another builtin can change
    "rm -{r,f} src", "rm -r{,f} src", "rm -r -- {a,b}", "cd -@ /tmp; rm -r important", "cd -P /tmp; rm -r x",
    "d=/tmp/x; eval 'd=/Users/x/projects'; rm -rf \"$d\"", "d=/tmp/x; read d; rm -rf \"$d\"",
    "d=/tmp/x; . ./env.sh; rm -rf \"$d\"", "d=/tmp/x; source env.sh; rm -rf \"$d\"",
    # Codex round 5 on #188: `--` ends options, not brace expansion; a quoted builtin is still that builtin
    "rm -rf -- /tmp/{..,..}/Users/x/projects/victim", "rm -r -- /tmp/{a,b}",
    "v=d; d=/tmp/x; r'ead' \"$v\" <<< /Users/x/projects; rm -r \"$d\"",
    "d=/tmp/x; \\read d; rm -r \"$d\"", "d=/tmp/x; builtin read d; rm -r \"$d\"",
    "rm -r\\\nf /Users/x/projects/victim",  # Codex round 6 on #188: line continuation inside a word
    # Codex round 7 on #188: a comment ends at the newline even after a backslash; find runs every -exec action
    "# rm -rf \\\nrm -rf /Users/x/projects/victim",
    r"find /Users/x/projects -type d -name old -exec echo {} \; -exec rm -rf {} +",
    # Codex round 8 on #188: options before find's roots; -execdir runs in an unknown directory; a comment
    # backslash inside a quoted heredoc or `bash -c` script, where the quoting can't be followed
    "find -H /Users/x/projects -type d -name old -exec rm -rf {} +",
    # Codex round 9 on #188: an option the guard doesn't know hides the roots; no root at all is not assumed `.`
    "find -s /Users/x/projects -type d -name old -exec rm -rf {} +",
    "find -x -E /Users/x/projects -name old -exec rm -rf {} +",
    "find -f /Users/x/projects -name old -exec rm -rf {} +",
    "find -name old -exec rm -rf {} +",
    r"find -L /Users/x/projects -name old -exec rm -rf {} \;",
    r"find /Users/x/projects -type d -name old -execdir rm -rf ./cache \;",
    "bash <<'EOF'\n# cleanup \\\nrm -rf /Users/x/projects/victim\nEOF",
    "echo $(date); bash -c '# c \\\nrm -rf /Users/x/projects/victim'",
    "rm -rf -- -important /Users/x/projects/y",  # Codex round 10 on #188: after `--`, `-x` is a path
]
ALLOWED = [
    "# tidy up \\\necho done", r"find . -name x -exec echo {} \; -exec ls {} +",
    "find -H /tmp/scratchx -name '*.o' -exec rm -f {} +", "ls \\\n  -la",
    "cd /tmp && rm -rf important",
    "rm -rf .worktrees/x", "rm -rf ~/projects/a/.worktrees/x", "rm -rf /tmp/foo",
    f"rm -rf {os.environ.get('CLAUDE_JOB_DIR', '/tmp')}/y", "rm -f file",
    "rm -rf node_modules", "rm -rf .next", "rm -rf .worktrees/x/*", "cd /tmp; rm -rf important",
    "d=$(mktemp -d); rm -rf \"$d\"", "d=/tmp/x; rm -rf \"$d\"",
]


@pytest.mark.parametrize("cmd", BLOCKED)
def test_blocked(cmd):
    assert G.check(cmd, WT)


def test_glob_that_matches_an_option(tmp_path):
    (tmp_path / "-rf").write_text("")
    (tmp_path / "keep").write_text("")
    assert "starts with `-`" in G.check("rm *", str(tmp_path))
    assert G.check("rm -- *", str(tmp_path)) is None
    assert G.check("rm k*", str(tmp_path)) is None
    assert G.check("cd \"$d\"; rm *.log", str(tmp_path))  # unknown directory: matches unknown


@pytest.mark.parametrize("cmd", ALLOWED)
def test_allowed(cmd):
    assert G.check(cmd, WT) is None


def test_find_reads_its_start_paths_not_the_cwd():
    # Codex round 7 on #188: `{}` is a path under find's start path, whatever directory find runs in
    assert G.check(r"find /Users/x/projects -exec echo {} \; -exec rm -rf {} +", "/tmp")
    assert G.check("find . -name '*.o' -exec rm -rf {} +", "/tmp") is None
