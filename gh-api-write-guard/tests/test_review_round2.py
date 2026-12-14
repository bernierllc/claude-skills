"""Rule: review round 2 findings (GAWG-06 to GAWG-09), one regression test each. Each failing input must refuse."""
import os
from unittest import mock

import pytest
from guardlib import FIX, MARKED, WORK, G, check, reset_calls, set_issue, write_config

R = "repos/acme-org/widgets"
URL = f"https://api.github.com/{R}"
RS = f"https://api.github.com/{R}/rulesets/1"


@pytest.fixture(autouse=True)
def fresh():
    reset_calls()
    set_issue()
    write_config()
    yield


# GAWG-06: a clustered -X and every transfer after --next count
@pytest.mark.parametrize("cmd", [
    f"curl -sSX DELETE {RS}",
    f"curl -sSXDELETE {RS}",
    f"curl -sS -X PUT {RS} --next {URL}",
    f"curl -X DELETE {RS} --next -X GET {RS}",
    f"curl -sSX PATCH -d '{{\"default_branch\":\"dev\"}}' {URL}",
])
def test_clustered_method_and_next_transfers_refuse(cmd):
    assert check(cmd), cmd


@pytest.mark.parametrize("cmd", [
    f"curl -sSX GET {URL}",
    f"curl -sS {URL} --next {URL}/branches",
])
def test_clustered_reads_stay_open(cmd):
    assert check(cmd) == [], cmd


# GAWG-07: a parse error near a repository URL fails closed
@pytest.mark.parametrize("cmd", [
    f"curl -X PATCH -d \"${{BODY:-\"{{}}\"}}\" {URL}",
    f"wget --method=PATCH --body-data=\"${{BODY:-\"{{}}\"}}\" {URL}",
])
def test_unparseable_client_write_refuses(cmd):
    assert check(cmd), cmd


# GAWG-08: an inherited GH_HOST refuses the create
def test_inherited_gh_host_refuses_the_create():
    assert check(MARKED) == []
    with mock.patch.dict(os.environ, {"GH_HOST": "fixture.invalid"}):
        out = check(MARKED, extra=None)
    assert out and "GH_HOST" in out[0]


# GAWG-09: a configured binary under the working directory is refused, even without .git and even as a symlink
def test_binary_under_the_working_directory_is_refused(tmp_path):
    exe = os.path.join(WORK, "gh-local")
    with open(exe, "w") as f:
        f.write("#!/bin/sh\nexit 0\n")
    os.chmod(exe, 0o755)
    with mock.patch.object(G, "CWD", WORK):
        path, why = G.resolve_binary(exe, ())
    assert path is None and "working" in why


def test_symlink_in_the_working_directory_is_refused():
    target = os.path.join(FIX, "gh-stub")
    link = os.path.join(WORK, "gh-link")
    if os.path.lexists(link):
        os.remove(link)
    os.symlink(target, link)
    with mock.patch.object(G, "CWD", WORK):
        path, why = G.resolve_binary(link, ())
    assert path is None, why
