"""Rule: the table ported from the interim guard, on synthetic names. Every old refusal still refuses; every old
allowance that is not a ruleset create still passes. The creates that the interim guard allowed are listed in
INTENTIONAL and are now refused when the call is bare or the installation file is missing."""
import json
import os

import pytest
from guardlib import FIX, check

with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "ported_rows.json")) as f:
    ROWS = json.load(f)

# allowed by the interim guard, refused now: a create needs the installation file, the doppler shape, a payload
# file, a verified ask line and an agent-level authority answer (all of which these bare commands lack)
INTENTIONAL = [k for k, v in ROWS["ALLOWED"].items()
               if " -X POST" in v and "rulesets" in v or "--method=POST" in v or "implicit POST" in k
               or "curl POST create" in k]
BLOCKED = {k: v.replace("@PAYLOADS@", FIX) for k, v in ROWS["BLOCKED"].items()}
ALLOWED = {k: v.replace("@PAYLOADS@", FIX) for k, v in ROWS["ALLOWED"].items() if k not in INTENTIONAL}
REFUSED_NOW = {k: v.replace("@PAYLOADS@", FIX) for k, v in ROWS["ALLOWED"].items() if k in INTENTIONAL}


@pytest.mark.parametrize("name", sorted(BLOCKED))
def test_blocked(name):
    assert check(BLOCKED[name]), BLOCKED[name]


@pytest.mark.parametrize("name", sorted(ALLOWED))
def test_allowed(name):
    assert check(ALLOWED[name]) == [], ALLOWED[name]


@pytest.mark.parametrize("name", sorted(REFUSED_NOW))
def test_bare_create_the_interim_guard_allowed_is_now_refused(name):
    assert check(REFUSED_NOW[name]), REFUSED_NOW[name]
    assert check(REFUSED_NOW[name], config="/nonexistent/install.json"), "no installation file means refuse"


def test_table_is_not_empty():
    assert len(BLOCKED) > 100 and len(ALLOWED) > 25 and len(REFUSED_NOW) >= 6
