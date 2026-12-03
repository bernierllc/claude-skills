"""Approval/prod gate cases through decide(), at the expectations of the copied guard.

Temporary: Section 3 (no self-approval) moves these into test_no_override.py with every marker case blocking.
"""
import datetime

import pytest
from guardlib import G, SCRAPINGBEE, WT

NOW = datetime.datetime.now().astimezone()


def iso(h=0):
    return (NOW - datetime.timedelta(hours=h)).isoformat(timespec="seconds")


RW = "railway variables --set X=1 --environment production"
CASES = [
    (f"{RW} # destructive-ok: because", 2), (f"{RW} # destructive-ok: approved {iso()} because", 0),
    (f"{RW} # destructive-ok: approved {iso(3)} because", 2), (f"{RW} # destructive-ok: approved {iso()}", 2),
    (f"{RW} # destructive-ok: approved {iso(-1)} because", 2),
    (f"{RW} # destructive-ok: approved {NOW.astimezone(datetime.timezone.utc):%Y-%m-%dT%H:%M:%SZ} because", 0),
    (f"{RW} # destructive-ok: approved garbage because", 2),
    ("supabase db push --linked # destructive-ok: because", 2),
    (f"supabase db push --linked # destructive-ok: approved {iso()} because", 0),
    ("railway up # destructive-ok: approved " + iso() + " because", 0),
    ("git reset --hard # destructive-ok: because", 0), ("git push -f # destructive-ok: because", 0),
    (SCRAPINGBEE, 0), (SCRAPINGBEE.replace("curl -s", "curl -s -X POST"), 2),
]


@pytest.mark.parametrize("cmd,want", CASES)
def test_gate(cmd, want):
    assert G.decide(cmd, WT, NOW)[0] == want


def test_approved_timestamp_is_logged():
    logs = G.decide(f"{RW} # destructive-ok: approved {iso()} because", WT, NOW)[2]
    assert logs[-1].get("approved") == iso()
