"""Shared fixtures for the per-rule test files: the guard module, a synthetic installation and stub binaries.

Everything here uses made-up names (acme-org, acme-asks, acme-ops). Fixture files live under a directory in the
real home, not /tmp: the guard's trust check walks every directory above a path, and /tmp is world-writable."""
import atexit
import importlib.util
import json
import os
import pwd
import shutil
import stat
import tempfile
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
HOOK = os.path.join(HERE, "..", "scripts", "gh-api-write-guard.py")
HOME = pwd.getpwuid(os.getuid()).pw_dir


def load_guard(path=HOOK):
    spec = importlib.util.spec_from_file_location("gh_api_write_guard", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


G = load_guard()

ORG = "acme-org"
ASK_REPO = "acme-org/acme-asks"
ASK_URL = f"https://github.com/{ASK_REPO}/issues/220"
R = f"repos/{ORG}/widgets"
N = f"repos/{ORG}/acme-chat"

# Directly under HOME: the trust check walks every parent, and ~/.cache may be a symlink into a shared folder.
FIX = tempfile.mkdtemp(prefix=".gawg-tests-", dir=HOME)
atexit.register(shutil.rmtree, FIX, ignore_errors=True)
os.chmod(FIX, 0o700)
WORK = os.path.join(FIX, "work")  # the pretend working directory: the stubs live beside it, never under it (GAWG-09)
os.mkdir(WORK)

for _name, _target in (("rs.json", "branch"), ("main.json", "branch"), ("tags.json", "tag")):
    with open(os.path.join(FIX, _name), "w") as _f:
        json.dump({"name": "main", "target": _target, "enforcement": "active"}, _f)
with open(os.path.join(FIX, "notjson.json"), "w") as _f:
    _f.write("{")


def script(name, body):
    """An executable stub under FIX."""
    path = os.path.join(FIX, name)
    with open(path, "w") as f:
        f.write("#!/bin/sh\n" + body + "\n")
    os.chmod(path, 0o755)
    return path


LOG = os.path.join(FIX, "calls.log")


def calls():
    try:
        with open(LOG) as f:
            return f.read().splitlines()
    except FileNotFoundError:
        return []


def reset_calls():
    if os.path.exists(LOG):
        os.remove(LOG)


ISSUE = {"state": "open", "labels": [{"name": "ask"}],
         "body": "Please apply.\nruleset: acme-org/acme-chat rs.json\nthanks"}
ISSUE_FILE = os.path.join(FIX, "issue.json")


def set_issue(**over):
    data = dict(ISSUE)
    data.update(over)
    with open(ISSUE_FILE, "w") as f:
        json.dump(data, f)


set_issue()
# the configured gh: answers the ask lookup from issue.json and logs every call; any other call fails
GH_STUB = script("gh-stub", f'echo "LOOKUP $*" >> "{LOG}"\n'
                            f'case "$2" in repos/{ASK_REPO}/issues/220) cat "{ISSUE_FILE}";; *) exit 1;; esac')
# the configured aec: agent-level only for the actor "admin_agent"; logs its arguments
AEC_STUB = script("aec-stub", f'echo "AEC $*" >> "{LOG}"\n[ "$5" = admin_agent ] && exit 0; exit 1')

CONFIG = {"doppler_project": "acme-ops", "doppler_config": "prd", "owner": ORG, "ask_repository": ASK_REPO,
          "authority_key": "ruleset-apply.acme-org.prod", "gh_path": GH_STUB, "aec_path": AEC_STUB}
CONFIG_FILE = os.path.join(FIX, "install.json")


def write_config(cfg=None, path=CONFIG_FILE, mode=0o600):
    with open(path, "w") as f:
        json.dump(CONFIG if cfg is None else cfg, f)
    os.chmod(path, mode)
    return path


write_config()

WRAP = "doppler run --only-secrets GH_TOKEN -p acme-ops -c prd -- "
CREATE = f"{WRAP}gh api -X POST {N}/rulesets --input {FIX}/rs.json"
MARKED = f"{CREATE} # ask: {ASK_URL}"


def check(cmd, config=CONFIG_FILE, actor="admin_agent", acl=None, extra=None):
    """The guard's violations for one command, with the installation file and the stubs wired in.
    acl: what the ACL reader returns for every path (default none, so a fixture does not depend on getfacl)."""
    env = {"AEC_ACTOR": actor} if actor is not None else {}
    patches = [mock.patch.object(G, "CONFIG_PATH", config), mock.patch.object(G, "CWD", WORK),
               mock.patch.object(G, "_used_markers", set()), mock.patch.object(G, "_started", G.time.monotonic()),
               mock.patch.object(G, "_acl_lines", lambda p: list(acl or [])), mock.patch.dict(os.environ, env)]
    for p in patches:
        p.start()
    try:
        if actor is None:
            os.environ.pop("AEC_ACTOR", None)
        return G.violations(cmd)
    finally:
        for p in reversed(patches):
            p.stop()
