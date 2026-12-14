"""Rule: review round 1 findings (GAWG-01 to GAWG-04), one regression test each. Each failing input must refuse, and the
allowed create must stay exactly one literal shape."""
import io
import json
import os
import sys
from unittest import mock

import pytest
from guardlib import ASK_URL, FIX, GH_STUB, AEC_STUB, MARKED, N, WRAP, G, check, reset_calls, set_issue, write_config, CONFIG

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import install_config  # noqa: E402

R = "repos/acme-org/widgets"


@pytest.fixture(autouse=True)
def fresh():
    reset_calls()
    set_issue()
    write_config()
    yield


# GAWG-01: an inspection failure never reads as a read
@pytest.mark.parametrize("cmd", [
    f"curl -sS -d@{FIX}/rs.json https://api.github.com/{R}",
    f"curl -X PATCH -d'{{\"default_branch\":\"dev\"}}' https://api.github.com/{R}",
    f"curl -sSd'{{\"default_branch\":\"dev\"}}' https://api.github.com/{R}",
    f"curl -X \"$M\" https://api.github.com/{R}",
    f"curl -X \"$M\" https://api.github.com/graphql",
    "gh api graphql -f \"$F\"",
    "gh api graphql -f \"q$x=1\"",
    "gh api graphql -f \"$name=mutation\"",
])
def test_inspect_failure_refuses(cmd):
    assert check(cmd), cmd


@pytest.mark.parametrize("cmd", [
    "gh api graphql -f owner=\"$o\" -f query='{ viewer { login } }'",
    f"curl -sS https://api.github.com/{R}",
    "curl -X \"$M\" https://example.com/x",
])
def test_reads_and_unrelated_calls_stay_open(cmd):
    assert check(cmd) == [], cmd


# GAWG-02: one literal shape, and a glob is not a literal
@pytest.mark.parametrize("name,cmd", {
    "glob in payload": f"{WRAP}gh api -X POST {N}/rulesets --input {FIX}/r*.json # ask: {ASK_URL}",
    "question mark glob": f"{WRAP}gh api -X POST {N}/rulesets --input {FIX}/r?.json # ask: {ASK_URL}",
    "bracket glob": f"{WRAP}gh api -X POST {N}/rulesets --input {FIX}/[r]s.json # ask: {ASK_URL}",
    "long method": f"{WRAP}gh api --method POST {N}/rulesets --input {FIX}/rs.json # ask: {ASK_URL}",
    "input first": f"{WRAP}gh api --input {FIX}/rs.json -X POST {N}/rulesets # ask: {ASK_URL}",
    "endpoint first": f"{WRAP}gh api {N}/rulesets -X POST --input {FIX}/rs.json # ask: {ASK_URL}",
    "redirection": f"{WRAP}gh api -X POST {N}/rulesets --input {FIX}/rs.json 2>/dev/null # ask: {ASK_URL}",
    "input redirection": f"{WRAP}gh api -X POST {N}/rulesets --input {FIX}/rs.json < /dev/null # ask: {ASK_URL}",
}.items())
def test_create_is_one_literal_shape(name, cmd):
    assert check(cmd), name


def test_the_literal_shape_still_passes():
    assert check(MARKED) == []


# GAWG-03: a hostile payload cannot hang or crash the hook, and nothing is opened before the ask is verified
def _payload_dir(name):
    d = os.path.join(FIX, name)
    os.makedirs(d, exist_ok=True)
    return os.path.join(d, "rs.json")


def test_a_named_pipe_payload_refuses_without_blocking():
    path = _payload_dir("fifo")
    if not os.path.exists(path):
        os.mkfifo(path)
    out = check(f"{WRAP}gh api -X POST {N}/rulesets --input {path} # ask: {ASK_URL}")
    assert out and "not a regular file" in " ".join(out)


def test_deeply_nested_payload_refuses():
    path = _payload_dir("deep")
    with open(path, "w") as f:
        f.write("[" * 200000 + "]" * 200000)
    out = check(f"{WRAP}gh api -X POST {N}/rulesets --input {path} # ask: {ASK_URL}")
    assert out and "unreadable" in " ".join(out)


def test_payload_is_not_opened_before_the_ask_is_verified():
    path = _payload_dir("unasked")
    with open(path, "w") as f:
        json.dump({"target": "branch"}, f)
    with mock.patch.object(G, "payload_is_branch_ruleset", side_effect=AssertionError("opened too early")):
        out = check(f"{WRAP}gh api -X POST {N}/rulesets --input {path} # ask: https://github.com/other-org/x/issues/1")
    assert out and "ask" in " ".join(out)


def _main(command):
    payload = json.dumps({"tool_name": "Bash", "tool_input": {"command": command}})
    with mock.patch.object(sys, "stdin", io.StringIO(payload)), mock.patch.object(sys, "stderr", io.StringIO()) as err:
        return G.main(), err.getvalue()


def test_an_unexpected_exception_near_gh_api_exits_2():
    with mock.patch.object(G, "violations", side_effect=RuntimeError("boom")):
        code, err = _main(f"gh api -X DELETE {N}/rulesets/1")
    assert code == 2 and err.startswith("gh-api-write-guard: blocked")


def test_an_unexpected_exception_on_an_unrelated_command_stays_open():
    with mock.patch.object(G, "violations", side_effect=RuntimeError("boom")):
        code, _ = _main("ls -la")
    assert code == 0


def test_deeply_nested_substitution_exits_2_not_1():
    code, err = _main("gh api -X DELETE " + "$(" * 5000 + "x" + ")" * 5000)
    assert code == 2, err


# GAWG-04: every symlink hop is part of the trust chain, and an installed binary is not a repository file
def test_an_untrusted_directory_in_a_symlink_hop_refuses():
    open_dir, safe_dir = os.path.join(FIX, "hopA"), os.path.join(FIX, "hopB")
    for d in (open_dir, safe_dir):
        os.makedirs(d, exist_ok=True)
        os.chmod(d, 0o700)
    target = os.path.join(safe_dir, "file")
    with open(target, "w") as f:
        f.write("#!/bin/sh\n")
    os.chmod(target, 0o755)
    for link, to in ((os.path.join(open_dir, "x"), target), (os.path.join(FIX, "lnk"), os.path.join(open_dir, "x"))):
        if not os.path.lexists(link):
            os.symlink(to, link)
    with mock.patch.object(G, "_acl_lines", lambda p: []):
        assert G.untrusted_reason(os.path.join(FIX, "lnk")) is None
        os.chmod(open_dir, 0o777)
        try:
            why = G.untrusted_reason(os.path.join(FIX, "lnk"))
        finally:
            os.chmod(open_dir, 0o700)
    assert why and open_dir in why and "writable" in why


def test_a_binary_inside_a_git_working_tree_is_refused():
    repo = os.path.join(FIX, "repo")
    os.makedirs(os.path.join(repo, ".git"), exist_ok=True)
    os.makedirs(os.path.join(repo, "bin"), exist_ok=True)
    gh = os.path.join(repo, "bin", "gh")
    with open(gh, "w") as f:
        f.write("#!/bin/sh\nexit 0\n")
    os.chmod(gh, 0o755)
    with mock.patch.object(G, "_acl_lines", lambda p: []):
        found, why = G.resolve_binary(gh, ())
        assert found is None and "git working tree" in why
        target = os.path.join(FIX, "inst-repo", ".config", "gh-api-write-guard", "install.json")
        with mock.patch.object(install_config, "load_hook", lambda: G):
            msg = install_config.install(dict(CONFIG, gh_path=gh, aec_path=AEC_STUB), target, G)
    assert msg and "git working tree" in msg
    assert not os.path.exists(target)
