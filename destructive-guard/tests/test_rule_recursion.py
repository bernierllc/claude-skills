"""Rule: commands run through `bash -c`, `eval`, `$( )`, backticks, heredocs and here-strings are checked too.

The allowed cases are text that only looks like a command: quoted strings and heredoc bodies no shell runs.
"""
import pytest
from guardlib import G, WT

BLOCKED = [
    "echo ok; bash -c 'git reset --hard'", "bash -lc 'git reset --hard'", "zsh -ic 'git push -f'",
    "eval 'git reset --hard'", "echo \"$(git reset --hard)\"", "echo `git stash clear`",
    'echo "use `git push -f`"', "eval eval eval eval eval eval eval git reset --hard", "echo " + "$(" * 30,
    "git commit -m \"don't $(rm -rf /) won't\"", "cat <<EOF\n$(rm -rf src)\nEOF",
    "git commit -F - <<EOF\nfix `git reset --hard` handling\nEOF", "bash <<'EOF'\ngit reset --hard\nEOF",
    "ssh x bash <<EOF\ngit push -f\nEOF",
    'bash<<EOF\ngit reset --hard\nEOF',
    "bash <<< 'git reset --hard'",
    'sh <<< "git reset --hard"',
    "ssh h 'bash -s' <<EOF\ngit reset --hard\nEOF",
    "echo '<<X'\nbash <<EOF\ngit reset --hard\nEOF",
    'bash -s <<EOF\ngit reset --hard\nEOF',
    'sh - <<EOF\ngit reset --hard\nEOF',
    'true;bash <<EOF\ngit reset --hard\nEOF',
    'cat <<EOF | bash\ngit reset --hard\nEOF',
    'source /dev/stdin <<EOF\ngit reset --hard\nEOF',
    "bash <<'END-1'\ngit reset --hard\nEND-1",
    'cat <<A <<B\nx\nA\n$(git reset --hard)\nB',
    'echo $(bash <<EOF\ngit reset --hard\nEOF\n)',
    # malformed shell: the guard cannot tell what runs, so it blocks
    "echo $(", "env -S \"x", "echo 'unterminated",
    # $'...' is decoded only approximately: \x61 is `a`
    "bash -c $'git reset --h\\x61rd'",
    # the script's words come from positional parameters the guard cannot read
    "bash -c 'git \"$@\"' -- reset --hard", "eval \"$CMD\"", "\"$GIT\" reset --hard", "sudo \"$X\" reset --hard",
    "git $SUB --hard", "git push origin \"$B\"", "rm -rf \"$DIR\"",
    # Codex round 5 on #188: options and `--` between -c and the script; `builtin` runs eval
    "bash -c -- 'git reset --hard'", "bash -c -e 'git reset --hard'", "bash -c -o pipefail 'git reset --hard'",
    "builtin eval 'git reset --hard'", "command builtin eval 'git reset --hard'",
    # Codex round 6 on #188: upper-case options in the -c cluster; -O takes a value like -o
    "bash -Eec 'git reset --hard'", "bash -Ec 'git reset --hard'", "bash -cO extglob 'git reset --hard'",
    "bash -c -O extglob 'git reset --hard'",
    # Codex round 10 on #188: xargs appends arguments the guard cannot see
    "printf '%s\\n' --hard | xargs git reset", "printf '%s\\n' -rf /Users/x/projects/victim | xargs rm",
    "ls | xargs git -C /x reset", "ls | xargs -0 rm -r --",
    # Codex round 11 on #188: -I puts input anywhere, `--` included; config from the environment
    "printf '%s\\n' -rf | xargs -I{} rm {} -- /Users/x/projects/victim", "ls | xargs -I% git % --hard",
    "GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=remote.origin.push GIT_CONFIG_VALUE_0=+HEAD:main git push origin",
    # Codex round 12 on #188: env -S rebuilds the words, which must not drop the xargs in front
    "printf '%s\\n' --hard | xargs -I{} env -S 'git reset {}'", "ls | xargs env -S 'rm -r'",
    # Codex round 13 on #188: the replace string can be the command name itself
    "printf '%s\\n' git | xargs -I{} env -S '{} reset --hard'", "echo git | xargs -I X X reset --hard",
    # Codex round 14: the last -I wins in xargs
    "printf '%s\\n' git | xargs -I X -I Y env -S 'Y reset --hard'",
    # Codex round 15: -Iz is the value of -E, so the replace string is still g
    "printf 'git\\n' | xargs -I g -E -Iz env -S 'g reset --hard'",
    # Codex round 16: -0Ig (a digit in the cluster), -iI (I is -i's value), --rep (an abbreviation of --replace)
    "printf 'git\\0' | xargs -0Ig env -S 'g reset --hard'",
    "printf 'git\\n' | xargs -iI env -S 'I reset --hard'",
    "printf 'git\\n' | xargs --rep=g env -S 'g reset --hard'",
    # Codex round 17: xargs replaces a wrapper word, and env's attached -S / --split-string= forms
    "printf 'git\\n' | xargs -I env env reset --hard",
    "printf 'git\\n' | xargs -I X env -S'X reset --hard'",
    "printf 'git\\n' | xargs -I X env --split-string='X reset --hard'",
    # Codex round 18: a wrapper option that looks like an xargs replace option is still rewritten
    "printf 'git\\n' | xargs -I -i env -i reset --hard",
    # Codex round 19: a value-taking option at the end of a cluster takes the next word (-0P 1, -0R 2, -0S 1000)
    "printf 'git\\0' | xargs -0P 1 -I -i env -i reset --hard",
    "printf 'git\\0' | xargs -0R 2 -I -i env -i reset --hard",
    "printf 'git\\0' | xargs -0S 1000 -I -i env -i reset --hard",
    # Codex round 20: env -iS and watch -td clusters, shell-string wrappers (npx -c, watch's sh -c)
    "CMD=git env -iS '${CMD} reset --hard'",
    "watch -td git reset --hard",
    "watch -td git push --force",
    "npx --offline -c 'git reset --hard'",
    "watch -n 1 'git reset --hard'",
    # Codex round 21: npx -c=/-c<val>, watch --interval value, watch -d's attached value, unknown watch options
    "npx --offline -c='git reset --hard'",
    "npx -c'git reset --hard'",
    "watch --interval 1 'git reset --hard'",
    "watch -dx 'git reset --hard'",
    "watch -q 1 git reset --hard",
    # Codex round 22: an npx option value hides the call, and a later -c call wins
    "npx --cache /tmp/npm-cache -c 'git reset --hard'",
    "npx -c 'echo safe' -c 'git reset --hard'",
    # Codex round 23: npm expands -yc to --yes --call; two calls joined could hide the last one
    "npx --offline -yc 'git reset --hard'",
    "npx --offline -c 'echo safe \\' -c 'git reset --hard'",
    "npx -cy 'git reset --hard'",
    # Codex round 24: npm expands the abbreviation --c (and --ca, --cal) to --call
    "npx --c 'git reset --hard'",
    "npx --c='git reset --hard'",
    "npx --call 'echo safe' --c 'git reset --hard'",
    "npx --cal 'git reset --hard'",
    # Codex round 25: npm strips extra hyphens, so ---call is --call
    "npx --offline ---call 'git reset --hard'",
    "npx --offline ---call='git reset --hard'",
    "npx --CALL 'git reset --hard'",
    # Codex round 26: npm reads -call= as --call, and npm exec / npm x is npx
    "npx --offline -call='git reset --hard'",
    "npm exec --offline --call 'git reset --hard'",
    "npm x -c 'git reset --hard'",
    "npm --offline exec -- git reset --hard",
    # Codex round 27: a -c inside the command, and an option value read as the command, hid git
    "npm exec -- git -c color.ui=false reset --hard",
    "npx --offline --cache /dev/null git reset --hard",
    "npx -p foo git reset --hard",
    "npx @railway/cli@latest up --environment production",  # Codex round 28: a scoped package runs as its scope
    "npm exec -- @railway/cli up --environment production",
    "npx --cache /dev/null g?t reset --hard",  # a glob that can still name git
    "npx --cache /dev/null {x,g}it reset --hard",
]
ALLOWED = [
    "env -u GIT_CONFIG git status",  # Codex round 20: an unset is not a config override
    "watch -n 5 git status",
    "npx -c 'ls -l'",
    "watch --help",  # Codex round 22: help runs no payload
    "watch -v",
    "npx -yc 'ls'",  # Codex round 23: a readable cluster ending in c
    "npx eslint -c .eslintrc.js src",
    "npx --cache /tmp/npm-cache --color=always eslint .",  # Codex round 25: other --c* options pass
    "npx jest --coverage --config jest.config.js",
    "npm exec -- tsc --noEmit",  # Codex round 26
    "npm run build -- -c x",
    "npx prettier --write src",  # Codex round 27: every word read as the command, still allowed
    "npx eslint 'src/**/*.ts'",  # Codex round 28: a glob that cannot name a guarded command is no command
    "npx prettier --write 'src/**/*.{ts,tsx}'",
    "npx @railway/cli@latest up --environment staging",
    "git commit -m 'never git reset --hard'",
    "git commit -F - <<'EOF'\ngit push --force\nrm -rf /\nEOF",
    "gh pr create --body-file - <<'EOF'\n`git reset --hard` and $(rm -rf src)\nEOF",
    "cat <<\\EOF\n$(rm -rf src)\nEOF", "cat <<EOF\ndon't run git reset --hard\nEOF",
    "cat <<< 'x' && echo 'a <<EOF b'",
    "grep -c reset <<< 'git reset --hard'",
    'cat > f.md <<EOF\nprice \\$(rm -rf x)\nEOF',
    'psql <<SQL\nselect 1;\nSQL',
    'echo $((1<<3))',
    "cat <<A <<'B'\nx\nA\n$(rm -rf src)\nB",
    "git commit -F - <<'EOF'\nexample: bash <<EOF2\ngit reset --hard\nEOF2\nEOF",
    "grep -n 'git push -f' file  # mention only",
    "gh pr create --title x --body 'use `git push -f` carefully'",
    "gh pr create --body \"$(cat <<'EOF'\nnever `git push -f` here\nEOF\n)\"",
    "echo \"it's fine\" 'a $(git push -f) b'",
    # unreadable words outside a rule's deciding positions are fine
    "echo \"$HOME\"", "git log \"$REF\"", "git commit -m \"$(date)\"", "ls \"$d\"",
    "git push origin \"$(git branch --show-current)\"",
    "find . -name '*.pyc' | xargs rm --", "git ls-files -m | xargs git add", "ls | xargs echo",  # xargs with nothing it can turn destructive
]


@pytest.mark.parametrize("cmd", BLOCKED)
def test_blocked(cmd):
    assert G.check(cmd, WT)


@pytest.mark.parametrize("cmd", ALLOWED)
def test_allowed(cmd):
    assert G.check(cmd, WT) is None


def test_xargs_replace_string_outside_the_command_name_still_allowed():
    assert G.check("ls | xargs -I{} echo {}", WT) is None
    assert G.xargs_replstrs(["-I", "X"]) == {"X"} and G.xargs_replstrs(["-I", "X", "-IY"]) == {"X", "Y"}
    assert G.xargs_replstrs(["--replace"]) == {"{}"} and G.xargs_replstrs(["-n1"]) == set()
    assert G.xargs_replstrs(["-0Ig"]) == {"g"} and G.xargs_replstrs(["-iI", "env"]) == {"I", "env"}
    assert G.xargs_replstrs(["--rep=g"]) == {"g"} and G.xargs_replstrs(["--rep"]) == {"{}"}
    assert G.xargs_optwords(["xargs", "-I", "-i", "env", "-i"]) == {0, 1, 2}
    assert G.xargs_optwords(["xargs", "-0", "-n", "1", "-I{}", "echo"]) == {0, 1, 2, 3, 4}
    assert G.unwrap(["xargs", "-P", "4", "echo"]) == ["echo"] and G.unwrap(["xargs", "-P4", "-0", "echo"]) == ["echo"]
    assert G.unwrap(["watch", "-n", "1", "ls", "-l"]) == ["sh", "-c", "ls -l"]
    assert G.unwrap(["watch", "-x", "ls", "-l"]) == ["ls", "-l"]
    # npx: every word not starting with - is read as the command (Codex round 27), the call script last
    assert G.unwrap(["npx", "-c", "ls"]) == ["sh", "-c", "ls\nls"]
    assert G.npx_script(["--cache", "/dev/null", "git", "reset"]) == "/dev/null git reset\ngit reset\nreset"
    assert G.npx_bin("@railway/cli@latest") == "railway" and G.npx_bin("eslint@9") == "eslint@9"
    assert not G.may_name_strict("src/**/*.ts") and G.may_name_strict("g?t") and G.may_name_strict("{x,g}it")
    assert G.unwrap(["npm", "--offline", "exec", "--", "tsc"]) == ["sh", "-c", "tsc"]
    assert G.unwrap(["watch", "--interval", "1", "ls"]) == ["sh", "-c", "ls"]
    assert G.unwrap(["watch", "-tx", "ls", "-l"]) == ["ls", "-l"] and G.unwrap(["watch", "-d", "ls"]) == ["sh", "-c", "ls"]
    for bad in (["xargs", "-0P", "1", "echo"], ["env", "-iS", "x"], ["watch", "-tn", "1", "ls"],
                ["watch", "-dx", "ls"], ["watch", "-q", "1", "ls"], ["npx", "-cy", "ls"],
                ["npx", "-c", "ls", "-c", "pwd"]):
        with pytest.raises(ValueError):
            G.unwrap(bad)
