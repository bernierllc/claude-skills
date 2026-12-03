"""Rule: `git reset --hard` discards uncommitted work."""
import pytest
from guardlib import G, WT

BLOCKED = [
    "EMPTY=; git res${EMPTY}et --hard", "X=' --hard'; git reset HEAD${X}",  # glued expansions
    "git reset --hard", "git -C ../a reset --hard origin/main", "nice -n 5 git reset --hard",
    "env -S 'git reset --hard'",
    # git takes unique prefixes of long options; an expansion glued to a word could hide one
    "git reset --har", "git reset --ha", "EMPTY=; git${EMPTY} reset --hard", "git reset --${EMPTY}hard",
    "git reset ${X}--hard",
    # Codex round 4 on #188: bash rewrites braces and globs, and an alias runs another command
    "git {reset,--hard}", "/usr/bin/g?t reset --hard", "sudo g?t reset --hard",
    "git -c alias.wipe='!git reset --hard' wipe", "git -calias.wipe=reset wipe",
    "git --config-env=alias.wipe=X wipe",
    # Codex round 5 on #188: an include, or a config in the environment, can define the alias too
    "git -c include.path=/tmp/guard-git-config wipe", "git -cinclude.path=/tmp/c wipe",
    "GIT_CONFIG_GLOBAL=/tmp/c git wipe", "GIT_CONFIG_PARAMETERS=x git wipe",
    # Codex round 6 on #188: a backslash-newline is a line continuation
    "git reset \\\n--hard", "git reset --ha\\\nrd", "echo \"a\\\nb\"; git reset \\\n --hard",
]
ALLOWED = ["git reset --soft HEAD~1", "git reset HEAD file"]


@pytest.mark.parametrize("cmd", BLOCKED)
def test_blocked(cmd):
    assert G.check(cmd, WT)


@pytest.fixture
def aliased(tmp_path):
    import subprocess
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    for k, v in (("wipe", "reset --hard"), ("nuke", "!git reset --hard"), ("st", "status")):
        subprocess.run(["git", "-C", str(tmp_path), "config", f"alias.{k}", v], check=True)
    return str(tmp_path)


@pytest.mark.parametrize("cmd", ["git wipe", "git nuke", "git -C . wipe HEAD~1"])
def test_config_alias_is_checked_as_what_it_runs(aliased, cmd):
    assert "reset --hard" in G.check(cmd, aliased)


@pytest.mark.parametrize("cmd", [
    # Codex round 12 on #188: the alias lookup reads config from before the command runs
    "git config alias.reviewwipe 'reset --hard' && git reviewwipe",
    "git config --file .git/config alias.x 'reset --hard'; git x",
    "echo '[alias] x = reset --hard' >> .git/config; git x",
    "git config alias.y 'reset --hard' && bash -c 'git y'",
    # Codex round 13: quote removal makes these `git config`
    "git con\"fig\" alias.round13wipe 'reset --hard' && git round13wipe",
    "git $'con'fig alias.z 'reset --hard'; git z",
    # Codex round 14: a continuation inside the word, used from a substitution checked before the segments
    "git con\\\nfig alias.round14wipe 'reset --hard'; echo \"$(git round14wipe)\"",
])
def test_alias_defined_earlier_in_the_command(aliased, cmd):
    assert G.check(cmd, aliased)


def test_config_change_does_not_block_builtins(aliased):
    assert G.check("git config user.name x && git status", aliased) is None
    assert G.check("git st", aliased) is None


def test_harmless_alias_and_unknown_dir(aliased):
    assert G.check("git st", aliased) is None
    assert G.check("cd \"$d\"; git st", aliased)  # the alias cannot be looked up without the directory


@pytest.mark.parametrize("cmd", ALLOWED)
def test_allowed(cmd):
    assert G.check(cmd, WT) is None
