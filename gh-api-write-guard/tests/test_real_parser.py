"""Commands are judged as parsed: quoting, chaining, pipes, subshells, env prefixes, variables, heredocs.
Message text naming a protected call is still refused, as in 1.0.1. Also: the version agrees everywhere and an installed copy of this version is byte-identical to the source."""
import hashlib
from pathlib import Path
import json
import os
import shutil
import subprocess
import sys

import pytest
from guardlib import HERE, HOME, HOOK, N, check

R = f"{N}/rulesets/1"
D = f"gh api -X DELETE {R}"

ALLOWED = [
    f"grep -e '{D}' notes.md",
    f"/usr/bin/grep '{D}' notes.md | wc -l",
    # reads and unrelated calls
    f"gh api {R}",
    f"gh api {N}/branches/main/protection --jq .x",
    f"r=rulesets; gh api \"{N}/$r\"",
    f"gh api -X POST {N}/issues/1/comments -f body='see rulesets'",
    f"for p in 1 2; do gh api {N}/pulls/$p; done",
    f"# {D}\nls",
]

BLOCKED = [
    f"'gh' \"api\" -X DELETE {R}",
    f"gh api \\\n -X DELETE {R}",
    f"true && {D}", f"true || {D}", f"ls; {D}", f"echo x | {D}", f"( {D} )", f"x=$({D})", f"echo \"$({D})\"", f"diff <({D}) f",
    f"GH_TOKEN=a {D}", f"env A=1 {D}", f"env -S '{D}'", f"timeout 5 {D}", f"command {D}", f"if true; then {D}; fi",
    f"m=DELETE; gh api -X \"$m\" {R}", f"p={R}; gh api -X DELETE \"$p\"", f"C='{D}'; $C", f"C='{D}'; eval \"$C\"",
    f"bash <<E\n{D}\nE", f"ssh h <<E\n{D}\nE", f"bash <<< '{D}'", f"ssh h '{D}'",
    # text that can run
    f"git commit -F - <<E\n$({D})\nE",
    f"git commit -m \"$(cat <<E\n$({D})\nE\n)\"",
    f"sh -c \"$(cat <<'E'\n{D}\nE\n)\"",
    f"$(cat <<'E'\n{D}\nE\n)",
    f"git -c core.editor=sh commit -F - <<'E'\n{D}\nE",
    f"git commit -F - <<'E' | sh\n{D}\nE",
    f"gh alias set z \"$(cat <<'E'\n!{D}\nE\n)\"",
    f"git commit -m \"$(sh <<'E'\n{D}\nE\n)\"",
    "grep -F 'api eval' x?",
    f"grep() {{ sh -c \"$1\"; }}; grep '{D}'",
    f"grep --label='{D}' -H . f | sh",
    f"grep '{D}' f > x.sh; sh x.sh",
    f"PATH=/tmp grep '{D}'",
    f"./grep '{D}'",
    # round 9: `||` is a conditional list, not two pipes, so it gets no read-only exemption
    f"grep '{D}' f || true",
    f"grep '{D}' f || sh f",
    # continuations inside a word
    f"gh a\\\npi -X DELETE {R}",
    f"gh api -X DEL\\\nETE {R}",
    f"true |\\\n| {D}",
]

# bash 3.2 and/or 5 runs E in each of these
E = "gh repo edit --default-branch dev"
BLOCKED += [t.replace("@", E) for t in (
    # `$((` that is really a subshell in a substitution
    "echo $((@) )", "echo $((@); true)", 'echo "$((@) )"', "x=$((@)\n)", "echo $((@); (true))", "((@) )", "((@); (true))",
    # a heredoc that does not end inside its substitution
    "x=`cat <<E`\n@\nE", "x=$(cat <<E)\n@\nE", 'x="`cat <<E`"\n@\nE', 'x="$(cat <<E)"\n@\nE',
    "diff <(cat <<E) /dev/null\n@\nE", "x=`cat <<-E`\n\t@\n\tE", "x=`cat <<'E'`\n@\nE", "echo `cat <<E` y\n@\nE",
    "x=$(cat <<E; true)\n@\nE", "x=$(true; cat <<E)\n@\nE",
    # a quoted substitution inside arithmetic is still expanded
    "echo $(( '$(@)' ))", 'echo "$(( \'$(@)\' ))"', "echo $(( '`@`' ))", "echo $(( a['$(@)'] ))", "(( '$(@)' ))", "(( '`@`' ))",
    "(( x = '$(@)' ))", "! (( '$(@)' ))", "x=$( (( '$(@)' )) )", "if (( '$(@)' )); then :; fi",
    "while (( '$(@)' )); do break; done", "for (( i='$(@)'; i<0; )); do :; done",
    "for (( i=0; i<'$(@)'; )); do break; done",
)]
ALLOWED += [
    f"echo $(( (1 + 2) * 3 )); gh api {R}",
    f"(( n = (n + 1) % 5 )); for ((i=0; i<(n); i++)); do gh api {R}; done",
    f"echo $((10#$n)); gh api {R}",
    "x=$(cat <<'E'\nhi\nE\n); gh api user",
]


R = "repos/acme-org/acme-chat/rulesets/1"
ALLOWED += [
    "gh alias set co 'pr checkout'",
    "gh alias set rv 'repo view'",
    "gh alias list",
]
BLOCKED += [
    f"gh alias set z '!gh api -X DELETE {R}'; gh z",
    f"gh alias set --shell z 'gh api -X DELETE {R}'",
    f"gh alias set -s z 'gh api -X DELETE {R}'",
    f"gh alias set z 'api -X DELETE {R}'",
    "gh alias set z 'api -X DELETE'",
    "gh alias set z api",
    "gh alias set z repo",
    "gh alias set z 'repo edit --default-branch main'",
    "gh alias set z '$1 -X DELETE $2'",
    "gh alias set z '!sh x'",
    "gh alias set z -",
    'gh alias set z "$body"',
    "gh alias import aliases.yml",
    "env gh alias set z 'api -X DELETE'",
    'bash -c "gh alias import aliases.yml"',
    f"git commit -m 'gh api -X DELETE {R}' | sh",
    f"git -c core.editor='gh api -X DELETE {R}' commit -m x",
    f"git() {{ sh -c \"$3\"; }}; git commit -m 'gh api -X DELETE {R}'",
    f"git() {{ sh; }}; git commit -F - <<'E'\ngh api -X DELETE {R}\nE",
    f"function gh {{ sh; }}; gh issue comment 1 --body-file - <<'E'\ngh api -X DELETE {R}\nE",
    f"bash -c \"git commit -m x; sh -c 'gh api -X DELETE {R}'\"",
]
ALLOWED += [
    '"$g" alias list',
    '"$g" repo edit --description x',
    "gh secret set NAME",
]
BLOCKED += [
    f"g=gh; $g alias set z api; gh z -X DELETE {R}",
    f"GH=gh; $GH alias set z api; gh z -X DELETE {R}",
    "bash -c '$g alias set z api'",
    '"$g" alias import aliases.yml',
    'a=alias; gh "$a" set z api',
    'g=gh; a=alias; $g $a set z api',
    "g=gh; $g repo edit --default-branch dev",
    "bash -c '$g repo edit --default-branch dev'",
    "g=gh; $g alias set z repo; gh z edit --default-branch dev",
    f"gh() {{ sh -c \"$5\"; }}; gh issue comment 1 --body 'gh api -X DELETE {R}'",
    f"f() {{ :; }}; gh issue comment 1 --body 'gh api -X DELETE {R}'",
    f"gh() {{ sh -c \"$5\"; }}; export -f gh; bash -c \"gh issue comment 1 --body 'gh api -X DELETE {R}'\"",
]
ALLOWED += [
    "g='gh alias'; $g list",
    "g='gh repo'; $g view",
    "x='a b'; echo $x",
]
BLOCKED += [
    f"g='gh alias'; $g set z api; gh z -X DELETE {R}",
    "g='gh alias set z api'; $g",
    "g='gh repo edit'; $g --default-branch dev",
    "cmd='gh repo edit --default-branch dev'; $cmd",
    "cmd='gh repo edit --default-branch dev'; ${cmd}",
    "a=gh; g=\"$a alias\"; $g set z api",
    "g=gh; g+=' alias'; $g set z api",
    "a='alias set'; gh $a z api",
    "f='--default-branch dev'; gh repo edit $f",
    "export g='gh alias'; bash -c '$g set z api'",
    "g=ls; [ -n \"$x\" ] && g='gh repo edit'; $g --default-branch dev",
    f"git -c core.editor=sh commit -e -m 'gh api -X DELETE {R}'",
    f"git -c gpg.program=sh commit -S -m 'gh api -X DELETE {R}'",
    f"GIT_EDITOR=sh git commit -e -m 'gh api -X DELETE {R}'",
    f"GIT_EDITOR=sh git commit --edit -F - <<'E'\ngh api -X DELETE {R}\nE",
]
ALLOWED += [
    'gh repo edit o/r --description "$d"',
    'gh repo edit o/r --description="$d"',
    'x=hi; bash -c "echo $x"',
]
BLOCKED += [
    "f='--default-branch'; gh repo edit \"$f\" dev",
    'gh repo edit "$f" dev',
    "gh repo edit o/r --description $d",
    "g='gh alias set z api'; bash -c \"$g\"",
    "C='gh repo edit --default-branch dev'; bash -c \"$C\"",
    "C='gh repo edit --default-branch dev'; bash -lc \"$C\"",
    "C='gh repo edit --default-branch dev'; eval \"$C\"",
    "C='gh alias set z api'; env sh -c \"$C\"",
    "C='gh repo edit --default-branch dev'; bash -c -- \"$C\"",
    "C='gh alias set z api'; sh -c -- \"$C\"",
    'gh repo edit --"$x" dev',
    'gh repo edit --default-"$x" dev',
    "gh repo edit --description=$d",
    f"GIT_EDITOR=sh git commit -m 'gh api -X DELETE {R}'",
    f"GIT_CONFIG_GLOBAL=/tmp/c git commit -m 'gh api -X DELETE {R}'",
]

# Review of a5693378: every heredoc in a substitution needs its own delimiter line after its own opener.
BLOCKED += [t.replace("@", E) for t in (
    "x=`: E\ncat <<E`\n@\nE", "echo `: E\ncat <<E`\n@\nE", "x=`true E\ncat <<E`\n@\nE",
    "x=$(cat <<E\nE)\ncat <<E\n$(@)\nE", "x=`cat <<E\nE)`\ncat <<E\n$(@)\nE",
    "x=$(cat <<-E\n\tE)\ncat <<E\n$(@)\nE", "x=`cat <<-E\n\tE)`\ncat <<E\n$(@)\nE",
    "x=$(cat <<E <<F\nE\nF)\ncat <<F\n$(@)\nF", "diff <(: E\ncat <<E) /dev/null\n@\nE",
    "cat <(: E\ncat <<E)\n@\nE", "x=$( (cat) <<E)\n@\nE", "x=$({ cat; } <<E)\n@\nE", "a=( $(cat <<E) )\n@\nE",
    "x=$(cat <<E\nE)\n(cat <<E)\n@\nE",
    "echo hi;\r@", "echo $((@))", "(( @ ))", "x=$((@))", "a[$((@))]=1", "[[ $((@)) ]]",
    "x=`: #\\\n@`", "echo `: #\\\n@`", "x=`cat <<'E'\nhi\\\nE\n@\nE`",
    "bash -c \"cat <<'E'\nhi\\\nE\n@\nE\"", "eval \"cat <<'E'\nhi\\\nE\n@\nE\"",
)]
ALLOWED += [
    "x=$(cat <<-E\n\thi\n\tE\n); gh api user", "x=$(cat <<E <<F\n1\nE\n2\nF\n); gh api user",
    "x=`cat <<E\nhi\nE\n`; gh api user", "echo $((a + b)) $((x ? y : z)); gh api user",
]


def test_the_skill_pins_the_vendored_parser_digest():
    root = Path(__file__).resolve().parent.parent
    assert hashlib.sha256((root / "scripts" / "parable.py").read_bytes()).hexdigest() in (root / "SKILL.md").read_text()


def test_the_whole_vendored_parser_file_is_pinned():
    # the upstream digest covers only the code below the marker; this one also stops anything added above it
    data = (Path(__file__).resolve().parent.parent / "scripts" / "parable.py").read_bytes()
    assert hashlib.sha256(data).hexdigest() == "cf768550f4e60afe94a5dd19cb7f2005ed22bf7fa071c58f4cfe5bb1ab85051e"


# Review of 9b5238c: the real parser allowed lines 1.1.0 refused and bash runs. 1.1.0's checks are now a floor
# under the parser; these generate the reported families so the class is pinned, not two lines.
PAYLOADS = [
    "gh repo edit --default-branch dev",
    "gh alias set x 'repo edit'",
    "bash -c 'gh repo edit --default-branch dev'",
    f"curl -X DELETE https://ghes.example.com/api/v3/{R}",
    f"wget --method=DELETE https://ghes.example.com/api/v3/{R}",
]
OPENERS = ["<<E", "<<-E", "<< E", "<<\\E", "<<'E'", '<<\\"E\\"', "<<E''", "<<-'E'"]
MULTILINE = ["$(\n)", "$(\n:)", "$(:\n)", "$(echo\n)", "x$(\n)y"]
WRAPPERS = ["x=`{}`", 'echo \\"`{}`\\"', "x=$(echo `{}`)", "x=`echo $({})`"]
SPLIT_WRAPPERS = ["x=$({})", "! x=$({})", "cat >({})", "$({{ {}; }})", "$(if :; then {}\nfi)", "$(for i in 1; do {}\ndone)"]


def _heredoc_families():
    for wrapper in WRAPPERS:
        for opener in OPENERS:
            for h in MULTILINE:
                for payload in PAYLOADS:
                    yield wrapper.format(f"cat {opener} {h}\nE\n{payload}")
    for wrapper in SPLIT_WRAPPERS:
        yield wrapper.format("cat <<E\nE\\\n\n") + "\ncat <<E\n$(gh repo edit --default-branch dev)\nE"


def test_no_generated_heredoc_shape_that_1_1_0_refuses_is_allowed():
    import gh_guard_floor_oracle as old
    lines = list(_heredoc_families())
    refused = [c for c in lines if old.refuses(c)]
    assert len(refused) > len(lines) // 2  # the generator must keep exercising refused shapes
    assert [c for c in refused if not check(c)] == []


def test_the_floor_is_the_released_1_1_0_script_unchanged():
    data = (Path(HOOK).parent / "gh_api_write_guard_v110.py").read_bytes()
    assert hashlib.sha256(data).hexdigest() == "2abbdb0fd22d0d51e3c535cd963051e49e31f87ecd8e34d0a74e486854328fac"


def test_a_copy_without_the_floor_script_fails_closed(tmp_path):
    copy = shutil.copy(HOOK, tmp_path)
    shutil.copy(os.path.join(os.path.dirname(HOOK), "parable.py"), tmp_path)
    assert _hook(copy, D).returncode == 2
    assert _hook(copy, "gh api user").returncode == 2  # allowed by the parser, so the missing floor is what refuses


@pytest.mark.parametrize("cmd", ALLOWED)
def test_allowed(cmd):
    assert not check(cmd), cmd


@pytest.mark.parametrize("cmd", BLOCKED)
def test_blocked(cmd):
    assert check(cmd), cmd


def _version(path):
    return subprocess.run([sys.executable, path, "--version"], capture_output=True, text=True, check=True).stdout.strip()


def test_version_agrees_with_skill_and_manifest():
    with open(os.path.join(HERE, "..", "SKILL.md")) as f:
        assert f"\nversion: {_version(HOOK)}\n" in f.read()
    with open(os.path.join(HERE, "..", "..", "skills-manifest.json")) as f:
        assert json.load(f)["skills"]["gh-api-write-guard"]["version"] == _version(HOOK)


def test_copy_installed_as_documented_behaves_like_the_source(tmp_path):
    copy = shutil.copy(HOOK, tmp_path)
    for name in ("parable.py", "gh_api_write_guard_v110.py"):
        shutil.copy(os.path.join(os.path.dirname(HOOK), name), tmp_path)
    run = _hook(copy, D)
    assert run.returncode == 2 and "ruleset" in run.stderr and _version(copy) == _version(HOOK)
    assert _hook(copy, "ls").returncode == 0


def _hook(path, cmd):
    return subprocess.run([sys.executable, "-I", path], input=json.dumps({"tool_input": {"command": cmd}}),
                          capture_output=True, text=True, timeout=10)


# Review of b3484eb: with a file beside the hook broken, the old crash rule let these through
REPRO_A = 'x=`cat <<E $(\n)\nE\ngh repo "edit" --default-branch dev`'
REPRO_B = "x=$(cat <<E\nE\\\n\n)\ncat <<E\n$(gh repo e''dit --default-branch dev)\nE"


def _install(tmp_path):
    for name in ("parable.py", "gh_api_write_guard_v110.py"):
        shutil.copy(os.path.join(os.path.dirname(HOOK), name), tmp_path)
    return shutil.copy(HOOK, tmp_path)


@pytest.mark.parametrize("cmd", [REPRO_A, REPRO_B])
def test_the_review_repros_are_refused_by_a_full_install(tmp_path, cmd):
    assert _hook(_install(tmp_path), cmd).returncode == 2


@pytest.mark.parametrize("damage", ["missing", "empty", "truncated", "unreadable", "one byte changed"])
@pytest.mark.parametrize("name", ["parable.py", "gh_api_write_guard_v110.py"])
def test_a_broken_file_beside_the_hook_refuses_every_command(tmp_path, name, damage):
    copy, path = _install(tmp_path), tmp_path / name
    if damage == "missing":
        path.unlink()
    elif damage == "unreadable":
        path.chmod(0)
        if os.access(path, os.R_OK):
            pytest.skip("this user reads any file")
    else:
        data = path.read_bytes()
        cut = data[:data.rindex(b"\ndef ")]  # still valid Python
        path.write_bytes({"empty": b"", "truncated": cut, "one byte changed": data[:-1] + b" "}[damage])
    for cmd in (REPRO_A, REPRO_B, "g''h api -X DELETE repos/o/r/rulesets/1", "ls"):
        run = _hook(copy, cmd)
        assert run.returncode == 2 and "could not be loaded" in run.stderr, (cmd, run.stderr)


TEXT_ONLY = "gh issue comment 1 --body 'gh repo edit --default-branch dev'"


@pytest.mark.parametrize("cmd", [
    f"((count++)); {TEXT_ONLY}", f"((i=0)) && {TEXT_ONLY}", f"for ((i=0;i<3;i++)); do :; done; {TEXT_ONLY}",
    f"echo $((1+2)); {TEXT_ONLY}", "$((1+2))", "((i=0))", "for ((i=0;i<3;i++)); do :; done",
])
def test_arithmetic_is_not_a_function_definition(cmd):
    run = _hook(HOOK, cmd)
    assert run.returncode == 0, run.stderr


@pytest.mark.parametrize("cmd", [
    REPRO_A, REPRO_B, "g''h api -X DELETE repos/o/r/rulesets/1", "g''h repo edit --default-branch dev",
])
def test_arithmetic_around_a_write_does_not_hide_it(cmd):
    for line in (f"((n++)); {cmd}", f"{cmd}\n((n++))", f"for ((i=0;i<1;i++)); do :; done; {cmd}"):
        assert _hook(HOOK, line).returncode == 2, line


@pytest.mark.parametrize("cmd", ["ls <#x", "echo a >#o", "[[ a <#b ]]"])
def test_a_redirect_into_a_comment_is_refused_at_the_deadline(cmd):
    run = _hook(HOOK, cmd)
    assert run.returncode == 2 and "seconds" in run.stderr, run.stderr


def test_an_alarm_that_fires_while_being_cancelled_refuses(tmp_path):
    wrapper = tmp_path / "w.py"
    wrapper.write_text(
        "import runpy, signal, sys\n"
        "real = signal.setitimer\n"
        "def setitimer(which, seconds, *a):\n"
        "    real(which, seconds, *a)\n"
        "    if not seconds:\n"
        "        signal.raise_signal(signal.SIGALRM)\n"
        "signal.setitimer = setitimer\n"
        f"sys.argv = [{HOOK!r}]\n"
        f"runpy.run_path({HOOK!r}, run_name='__main__')\n")
    assert _hook(str(wrapper), "ls").returncode == 2


def test_a_copy_without_the_parser_fails_closed(tmp_path):
    copy = shutil.copy(HOOK, tmp_path)
    run = _hook(copy, D)
    assert run.returncode == 2 and "could not be loaded" in run.stderr


@pytest.mark.parametrize("before", [f"{D}; ", ""])  # "": nothing protected on the line, so only the deadline refuses
@pytest.mark.parametrize("opening", ["$(", "<("])
def test_a_line_the_parser_cannot_finish_in_time_is_refused(opening, before):
    run = _hook(HOOK, before + "echo " + opening * 24 + "1" + ")" * 24)
    assert run.returncode == 2 and "seconds" in run.stderr, run.stderr


def test_the_vendored_parser_is_the_pinned_upstream_with_its_licence():
    with open(os.path.join(os.path.dirname(HOOK), "parable.py"), "rb") as f:
        header, _, upstream = f.read().partition(b"# --- upstream ---\n")
    assert b"Copyright" in header and b"Permission is hereby granted" in header
    assert hashlib.sha256(upstream).hexdigest() == "c5b1b1cc72910db56e2eaf2ccb49f97e48216a7f080e42be200bd390d36e7538"


def test_installed_copy_of_this_version_matches_source():
    """Read only. An older installed copy is skipped: installing is a separate, approved step."""
    installed = os.path.join(HOME, ".claude", "hooks", "gh-api-write-guard.py")
    if not os.path.isfile(installed) or _version(installed) != _version(HOOK):
        pytest.skip("no installed copy of this version")
    for source in (HOOK, *(os.path.join(os.path.dirname(HOOK), n) for n in ("parable.py", "gh_api_write_guard_v110.py"))):
        with open(os.path.join(os.path.dirname(installed), os.path.basename(source)), "rb") as a, open(source, "rb") as b:
            assert a.read() == b.read()


def test_a_value_that_doubles_itself_is_still_judged():
    assert check("g=aaaaaaaa; " + "g+=$g; " * 60 + D)


@pytest.mark.parametrize("cmd", [
    "gh api -X DELETE organizations/123/rulesets/1",
    "gh api -X PUT organizations/123/actions/permissions",
    "gh api -X DELETE https://api.github.com/organizations/123/rulesets/1",
    f"gh api -X DELETE https://ghe.example.com/api/v3/{R}",
    f"gh api -X DELETE api/v3/{R}",
    f"gh api -X DELETE API/V3/{R}",
    "gh api https://ghe.example.com/api/graphql -f query='mutation { deleteRepositoryRuleset(input: {}) { x } }'",
    "gh api -X POST api/v3//x",
    "gh api -X DELETE enterprises/e/rulesets/1",
    "gh api -X POST enterprises/e/rulesets --input f.json",
    "gh api -X DELETE https://ghe.example.com/api/v3/enterprises/e/rulesets/1",
])
def test_path_aliases_are_protected(cmd):
    assert check(cmd)


@pytest.mark.parametrize("cmd", [
    "gh api organizations/123/rulesets",
    "gh api enterprises/e/rulesets",
    f"gh api https://ghe.example.com/api/v3/{R}",
    f"gh api -X POST https://ghe.example.com/api/v3/{N}/issues/1/comments -f body=hi",
])
def test_path_alias_reads_and_unrelated_writes_stay_allowed(cmd):
    assert not check(cmd)


DUMMIES = "".join(f"g=v{i}; " for i in range(64))
LONG = "g=" + "a" * 65536 + "; "


@pytest.mark.parametrize("pad", [DUMMIES, LONG])
@pytest.mark.parametrize("tail", [
    "a='gh alias'; b='set z api'; g+=\" $a $b\"; $g",
    "a='gh alias'; b='set z api'; g=\"$a $b\"; $g",
])
def test_a_line_that_hits_an_expansion_cap_is_refused(pad, tail):
    assert check(pad + tail)


def test_a_cap_hit_on_a_line_that_never_names_gh_stays_allowed():
    assert not check(DUMMIES + "g=last; echo $g")


@pytest.mark.parametrize("cmd", [
    "echo ${X:-$(date)}; gh alias set z api",
    "D=${1:-$(pwd)}; gh alias set e 'repo edit'",
    "D=${1:-$(pwd)}; gh alias import x.yml",
    "D=${1:-$(pwd)}; gh repo edit o/r --default-branch main",
    "D=${1:-$(pwd)}; $g repo edit --default-branch main",
    "D=${1:-$(pwd)}; $g alias import aliases.yml",
    "D=${1:-$(pwd)}; $g alias set z repo",
    "D=${1:-$(pwd)}; $g alias set z 'repo edit --default-branch main'",
])
def test_an_unparsable_line_with_alias_or_repo_edit_is_refused(cmd):
    assert check(cmd)


def test_an_unparsable_line_that_only_reads_stays_allowed():
    assert not check("echo ${X:-$(date)}; gh pr view 1")


E = "gh repo edit --default-branch dev"


@pytest.mark.parametrize("end", ["EOF)", "EOF )"])
@pytest.mark.parametrize("wrap", ["echo $({})", 'echo "$({})"', "x=$({})", "a[$({})]=1", "[[ a == $({}) ]]",
                                  "echo $(( $({}) + 1 ))"])
@pytest.mark.parametrize("doc", [f"cat <<EOF\n$({E})\n", f"cat <<'EOF' | sh\n{E}\n"])
def test_a_heredoc_not_closed_on_its_own_line_is_judged_as_commands(doc, wrap, end):
    assert check(wrap.replace("{}", doc + end))


def test_a_substitution_the_word_scan_cannot_follow_counts_as_unparsed():
    # bash 3.2 runs the outer call even though the inner substitution is a syntax error
    assert check('echo "$(gh api -X PATCH r$(foo;;b)=x)"')


@pytest.mark.parametrize("cmd", [
    f"git commit -m \"$(cat <<'EOF'\n{E}\nEOF\n)\"",
    f"git commit -m \"$(cat <<-'EOF'\n\t{E}\n\tEOF\n)\"",
    "x=$(cat <<EOF\nplain text\nEOF)",
])
def test_ordinary_heredocs_in_a_substitution_still_pass(cmd):
    assert not check(cmd)
