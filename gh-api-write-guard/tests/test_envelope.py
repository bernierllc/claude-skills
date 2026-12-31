"""Rule: the real PreToolUse envelope. Feed the hook the JSON Claude Code sends on stdin, then act as the harness: run
the command only when the hook exits 0. Stub doppler and gh count sends. Refused forms send nothing; the one allowed
create sends exactly once."""
import json
import os
import subprocess
import sys

import pytest
from guardlib import ASK_URL, CONFIG, FIX, N, WORK, WRAP, write_config

HOOK = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "scripts", "gh-api-write-guard.py")
BIN = os.path.join(FIX, "envbin")
SENDS = os.path.join(FIX, "sends.log")
INSTALL = os.path.join(FIX, "envinstall.json")
DRIVER = os.path.join(FIX, "driver.py")


def _stub(name, body):
    path = os.path.join(BIN, name)
    with open(path, "w") as f:
        f.write("#!/bin/sh\n" + body + "\n")
    os.chmod(path, 0o755)
    return path


def setup_module(_):
    os.makedirs(BIN, exist_ok=True)
    os.chmod(BIN, 0o700)
    # gh: the ask lookup (no -X) answers from the issue; anything else is a send and is counted
    issue = os.path.join(FIX, "env-issue.json")
    with open(issue, "w") as f:
        json.dump({"state": "open", "labels": [{"name": "ask"}], "body": "ruleset: acme-org/acme-chat rs.json"}, f)
    gh = _stub("gh", f'case "$1 $2" in "api repos/acme-org/acme-asks/issues/220") cat "{issue}";; '
                     f'*) echo "SEND gh $*" >> "{SENDS}";; esac')
    aec = _stub("aec", '[ "$5" = admin_agent ] && exit 0; exit 1')
    # doppler: drop everything up to `--`, then run the rest like the real one does
    _stub("doppler", 'while [ "$1" != "--" ]; do shift; done; shift; exec "$@"')
    # curl and wget count as sends too: a refused client write must never reach them
    for client in ("curl", "wget"):
        _stub(client, f'echo "SEND {client} $*" >> "{SENDS}"')
    write_config(dict(CONFIG, gh_path=gh, aec_path=aec), INSTALL)
    # the hook takes the installation path from the account database, so drive its real main() with that one value moved
    with open(DRIVER, "w") as f:
        f.write("import importlib.util, sys\n"
                f"s = importlib.util.spec_from_file_location('g', {os.path.abspath(HOOK)!r}); g = importlib.util.module_from_spec(s)\n"
                f"s.loader.exec_module(g); g.CONFIG_PATH = {INSTALL!r}\n"
                "r = g.main(); sys.exit(r if isinstance(r, int) else 0)\n")


def run(command, actor="admin_agent"):
    """-> (hook exit code, stderr, number of sends the command made after the hook said yes)."""
    if os.path.exists(SENDS):
        os.remove(SENDS)
    env = {"PATH": BIN + ":/usr/bin:/bin", "AEC_ACTOR": actor, "LANG": "C.UTF-8"}
    payload = json.dumps({"hook_event_name": "PreToolUse", "tool_name": "Bash", "tool_input": {"command": command}})
    hook = subprocess.run([sys.executable, "-I", DRIVER], input=payload, capture_output=True, text=True, env=env, cwd=WORK)
    if hook.returncode == 0:
        subprocess.run(["/bin/sh", "-c", command], env=env, cwd=WORK, capture_output=True)
    sent = 0
    if os.path.exists(SENDS):
        with open(SENDS) as f:
            sent = len(f.read().splitlines())
    return hook.returncode, hook.stderr, sent


PAYLOAD = f"{FIX}/rs.json"
CREATE = f"{WRAP}gh api -X POST {N}/rulesets --input {PAYLOAD} # ask: {ASK_URL}"


def test_the_allowed_create_sends_exactly_once():
    code, err, sent = run(CREATE)
    assert (code, sent) == (0, 1), err


@pytest.mark.parametrize("command", [
    f"gh api -X PUT {N}/rulesets/1 --input {PAYLOAD}",
    f"gh api -X PATCH {N}/rulesets/1 --input {PAYLOAD}",
    f"gh api -X DELETE {N}/rulesets/1",
    f"gh api -X POST {N}/rulesets --input {PAYLOAD}",
    f"{WRAP}gh api -X POST {N}/rulesets --input {PAYLOAD}",
    f"gh repo edit acme-org/widgets --default-branch dev",
    f"curl -X POST -d @{PAYLOAD} https://api.github.com/{N}/rulesets",
    f"wget --method=PUT --body-file={PAYLOAD} https://api.github.com/{N}/rulesets/1",
    f"wget --post-file={PAYLOAD} https://api.github.com/{N}/rulesets",
    f"curl -X PATCH -d'{{\"default_branch\":\"dev\"}}' https://api.github.com/repos/acme-org/widgets",
    f"curl -sS -d@{PAYLOAD} https://api.github.com/repos/acme-org/widgets",
    f"curl -X \"$M\" https://api.github.com/repos/acme-org/widgets",
    f"gh api -X PATCH repos/acme-org/widgets -f default_branch=dev",
    f"gh api graphql -f 'query=mutation {{ createRuleset(input: {{}}) {{ clientMutationId }} }}'",
    f"gh api graphql -f \"$F\"",
    f"{WRAP}gh api -X PUT {N}/rulesets/1 --input {PAYLOAD} # ask: {ASK_URL}",
])
def test_refused_forms_send_nothing(command):
    code, err, sent = run(command)
    assert code == 2 and sent == 0, err
    assert err.startswith("gh-api-write-guard: blocked")


def test_the_create_is_refused_when_the_actor_is_not_agent_level():
    code, err, sent = run(CREATE, actor="author")
    assert (code, sent) == (2, 0), err


def test_the_hook_environment_cannot_choose_the_installation_file():
    # the real hook, unpatched, reads the account database: a HOME pointing at our files changes nothing
    home = os.path.join(FIX, "fakehome", ".config", "gh-api-write-guard")
    os.makedirs(home)
    write_config(dict(CONFIG, gh_path=os.path.join(BIN, "gh"), aec_path=os.path.join(BIN, "aec")),
                 os.path.join(home, "install.json"))
    env = {"PATH": BIN + ":/usr/bin:/bin", "AEC_ACTOR": "admin_agent", "HOME": os.path.join(FIX, "fakehome")}
    payload = json.dumps({"tool_name": "Bash", "tool_input": {"command": CREATE}})
    hook = subprocess.run([sys.executable, "-I", HOOK], input=payload, capture_output=True, text=True, env=env, cwd=WORK)
    assert hook.returncode == 2, hook.stderr


@pytest.mark.parametrize("payload", [
    json.dumps({"tool_name": "Read", "tool_input": {"file_path": "/etc/hosts"}}),
    json.dumps({"tool_name": "Bash", "tool_input": {"command": "ls"}}),
    json.dumps({"tool_name": "Bash", "tool_input": {"command": "gh api repos/acme-org/acme-chat/rulesets"}}),
])
def test_unrelated_tool_calls_pass(payload):
    hook = subprocess.run([sys.executable, "-I", HOOK], input=payload, capture_output=True, text=True, cwd=WORK)
    assert hook.returncode == 0, hook.stderr


def test_an_unreadable_envelope_fails_closed():
    hook = subprocess.run([sys.executable, "-I", HOOK], input="{not json", capture_output=True, text=True, cwd=WORK)
    assert hook.returncode == 2, hook.stderr


def test_version_flag():
    hook = subprocess.run([sys.executable, "-I", HOOK, "--version"], capture_output=True, text=True)
    assert hook.returncode == 0 and hook.stdout.strip() == "1.2.2"
