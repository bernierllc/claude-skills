"""Rule: the installer writes a file the hook accepts, or nothing."""
import json
import os
import stat

import pytest
from guardlib import CONFIG, FIX, GH_STUB, AEC_STUB, G
from unittest import mock

import sys
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import install_config  # noqa: E402

ARGS = ["--doppler-project", "acme-ops", "--doppler-config", "prd", "--owner", "acme-org",
        "--ask-repository", "acme-org/acme-asks", "--authority-key", "ruleset-apply.acme-org.prod",
        "--gh-path", GH_STUB, "--aec-path", AEC_STUB]


@pytest.fixture
def target():
    d = os.path.join(FIX, "inst-%d" % len(os.listdir(FIX)), ".config", "gh-api-write-guard")
    return os.path.join(d, "install.json")


@pytest.fixture(autouse=True)
def no_acl():
    with mock.patch.object(G, "_acl_lines", lambda p: []):
        yield


def run(argv, target):
    # load_hook returns a fresh module each time; patch the ACL reader on it too
    return install_config.main(argv, config_path=target)


def test_writes_a_file_the_hook_accepts_with_private_modes(target):
    with mock.patch.object(install_config, "load_hook", lambda: G):
        assert run(ARGS, target) == 0
        assert stat.S_IMODE(os.stat(target).st_mode) == 0o600
        assert stat.S_IMODE(os.stat(os.path.dirname(target)).st_mode) == 0o700
        with open(target) as f:
            assert json.load(f) == CONFIG
        old, G.CONFIG_PATH = G.CONFIG_PATH, target
        try:
            assert G.load_config()[1] is None
        finally:
            G.CONFIG_PATH = old


def test_rerun_replaces_the_file(target):
    with mock.patch.object(install_config, "load_hook", lambda: G):
        assert run(ARGS, target) == 0
        assert run(ARGS[:1] + ["other"] + ARGS[2:], target) == 0
        with open(target) as f:
            assert json.load(f)["doppler_project"] == "other"


@pytest.mark.parametrize("name,argv", {
    "missing value": ARGS[2:],
    "bad owner": ARGS + ["--owner", "bad owner"],
    "bad ask repository": ARGS + ["--ask-repository", "nope"],
    "relative gh path": ARGS + ["--gh-path", "gh"],
    "gh path that is not there": ARGS + ["--gh-path", os.path.join(FIX, "missing")],
}.items())
def test_bad_input_writes_nothing_and_keeps_the_old_file(name, argv, target):
    with mock.patch.object(install_config, "load_hook", lambda: G):
        assert run(ARGS, target) == 0
        with open(target) as f:
            before = f.read()
        try:
            code = run(argv, target)
        except SystemExit as e:  # argparse: a missing value is exit 2
            code = e.code
        assert code != 0, name
        with open(target) as f:
            assert f.read() == before
        assert not os.path.exists(target + ".new")


def test_untrusted_gh_is_not_written(target):
    with mock.patch.object(install_config, "load_hook", lambda: G), \
            mock.patch.object(G, "_acl_lines", lambda p: [" 0: group:everyone allow write"] if p == GH_STUB else []):
        assert run(ARGS, target) == 1
    assert not os.path.exists(target)


def test_remove_turns_creation_off(target):
    with mock.patch.object(install_config, "load_hook", lambda: G):
        assert run(ARGS, target) == 0
        assert run(["--remove"], target) == 0
    assert not os.path.exists(target)
