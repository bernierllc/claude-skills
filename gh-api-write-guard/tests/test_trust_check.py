"""Rule: one trust check covers gh, aec and the installation file. Owner root or the current user, no group or other
write bit, no write-granting ACL on the file or any directory above it. An unreadable ACL means refuse. No fallback."""
import os
import stat

import pytest
from guardlib import CONFIG, CONFIG_FILE, FIX, GH_STUB, MARKED, G, check, reset_calls, script, write_config
from unittest import mock

WRITE_ACLS = [
    " 0: group:everyone allow write",
    " 0: user:someone-else allow write,delete",
    " 0: group:staff allow add_file",
    " 0: group:staff allow append",
    " 0: group:staff allow writeattr",
    "user:someone-else:rw-",
    "group:staff:-w-",
]
HARMLESS_ACLS = [
    " 0: group:everyone deny delete",
    " 0: user:someone-else allow read,execute",
    " 0: user:root allow write",
    "user::rw-", "group::r--", "mask::r-x", "other::---", "# file: x", "user:someone-else:r--",
]


def with_acl(fn):
    return mock.patch.object(G, "_acl_lines", fn)


def test_a_clean_file_in_clean_directories_is_trusted():
    with with_acl(lambda p: []):
        assert G.untrusted_reason(CONFIG_FILE) is None


@pytest.mark.parametrize("line", WRITE_ACLS)
def test_write_granting_acl_on_the_file_refuses(line):
    with with_acl(lambda p: [line] if p == CONFIG_FILE else []):
        assert "ACL" in G.untrusted_reason(CONFIG_FILE)


@pytest.mark.parametrize("line", WRITE_ACLS)
def test_write_granting_acl_on_the_parent_directory_refuses(line):
    with with_acl(lambda p: [line] if p == FIX else []):
        assert "ACL" in G.untrusted_reason(CONFIG_FILE)


@pytest.mark.parametrize("line", HARMLESS_ACLS)
def test_read_only_or_deny_acl_entries_do_not_refuse(line):
    with with_acl(lambda p: [line]):
        assert G.untrusted_reason(CONFIG_FILE) is None


@pytest.mark.parametrize("name,fn", {
    "reader raises": lambda p: (_ for _ in ()).throw(OSError("boom")),
    "unparseable entry": lambda p: ["this is not an acl entry"],
}.items())
def test_unreadable_acl_refuses(name, fn):
    with with_acl(fn):
        assert "cannot be read" in G.untrusted_reason(CONFIG_FILE) or "ACL" in G.untrusted_reason(CONFIG_FILE), name


@pytest.mark.parametrize("bit", [stat.S_IWGRP, stat.S_IWOTH])
def test_group_or_other_write_bit_on_the_file_refuses(bit):
    path = write_config(CONFIG, os.path.join(FIX, "bits.json"), 0o600 | bit)
    with with_acl(lambda p: []):
        assert "writable by group or others" in G.untrusted_reason(path)


def test_group_writable_parent_directory_refuses():
    d = os.path.join(FIX, "loose")
    os.makedirs(d)
    os.chmod(d, 0o770)
    path = write_config(CONFIG, os.path.join(d, "install.json"))
    with with_acl(lambda p: []):
        assert "writable by group or others" in G.untrusted_reason(path)


def test_symlink_into_a_loose_directory_refuses():
    loose = os.path.join(FIX, "loose2")
    os.makedirs(loose)
    os.chmod(loose, 0o777)
    target = write_config(CONFIG, os.path.join(loose, "install.json"))
    link = os.path.join(FIX, "link.json")
    os.symlink(target, link)
    with with_acl(lambda p: []):
        assert G.untrusted_reason(link)


@pytest.mark.parametrize("path", ["relative/install.json", "/a/../b/install.json", "/a//b"])
def test_relative_or_unnormalized_path_refuses(path):
    assert "absolute, normalized" in G.untrusted_reason(path)


def test_missing_file_refuses():
    assert "cannot be inspected" in G.untrusted_reason(os.path.join(FIX, "nope"))


def test_file_owned_by_someone_else_refuses():
    real = os.stat
    me = os.getuid()

    def fake(p, *a, **k):
        st = real(p, *a, **k)
        if p == CONFIG_FILE:
            return os.stat_result((st.st_mode, st.st_ino, st.st_dev, st.st_nlink, me + 1, st.st_gid, st.st_size,
                                   int(st.st_atime), int(st.st_mtime), int(st.st_ctime)))
        return st
    with with_acl(lambda p: []), mock.patch.object(G.os, "stat", fake):
        assert "not owned" in G.untrusted_reason(CONFIG_FILE)


# end to end: the failing check turns a valid create into a refusal, whichever file it fails on

def test_untrusted_installation_file_refuses_the_create():
    assert check(MARKED, acl=[" 0: group:everyone allow write"])


def test_untrusted_gh_refuses_the_create_with_no_fallback():
    loose = script("gh-loose", "exit 0")
    os.chmod(loose, 0o777)
    cfg = write_config(dict(CONFIG, gh_path=loose), os.path.join(FIX, "loosegh.json"))
    reset_calls()
    assert check(MARKED, config=cfg)
    assert G.resolve_binary(loose, [GH_STUB])[0] is None, "a configured path never falls back to the system list"


def test_untrusted_aec_refuses_the_create():
    loose = script("aec-loose", "exit 0")
    os.chmod(loose, 0o777)
    cfg = write_config(dict(CONFIG, aec_path=loose), os.path.join(FIX, "looseaec.json"))
    assert check(MARKED, config=cfg)


def test_executable_with_a_write_granting_acl_refuses():
    with with_acl(lambda p: [" 0: group:everyone allow write"] if p == GH_STUB else []):
        path, why = G.resolve_binary(GH_STUB, [])
    assert path is None and "ACL" in why


def test_unconfigured_binary_is_taken_only_from_the_fixed_system_list():
    with with_acl(lambda p: []):
        path, _ = G.resolve_binary(None, [GH_STUB])
    assert path == GH_STUB
    path, why = G.resolve_binary(None, [os.path.join(FIX, "not-there")])
    assert path is None and "not an executable file" in why
