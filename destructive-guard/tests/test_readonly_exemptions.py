"""Read-only exemptions: `railway run` probes whose payload only reads, and read-only git commands."""
import pytest
from guardlib import G, SCRAPINGBEE, WT

BLOCKED = [
    SCRAPINGBEE.replace("rm -f", "rm -rf"), SCRAPINGBEE.replace("rm -f", "psql -c 'drop table x'; rm -f"),
    SCRAPINGBEE.replace("rm -f", "echo x > /tmp/out; rm -f"), SCRAPINGBEE.replace("'f=", "'$(psql -c x); f="),
    SCRAPINGBEE.replace("python3 -c", "python3 x.py; python3 -c"),
    "railway run -e production -- bash -c 'railway up'",
    "railway run -e production -- bash -c 'cat <<EOF\nx\nEOF'",
]
ALLOWED = [
    SCRAPINGBEE, SCRAPINGBEE.replace("-- bash -c", "-- bash -lc"),
    "railway run -e production -- curl -s https://x.test/health | jq .",
    "railway run -e production -- bash -c 'curl -s \"https://x.test\" | head -c 100 2>/dev/null'",
    "git log --oneline", "git status", "git diff", "git show HEAD",
]


@pytest.mark.parametrize("cmd", BLOCKED)
def test_blocked(cmd):
    assert G.check(cmd, WT)


@pytest.mark.parametrize("cmd", ALLOWED)
def test_allowed(cmd):
    assert G.check(cmd, WT) is None
