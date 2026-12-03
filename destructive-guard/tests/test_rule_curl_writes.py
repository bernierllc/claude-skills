"""Rule: a `curl` that sends a body, picks a method or writes a file is not a read-only probe."""
import pytest
from guardlib import G, SCRAPINGBEE, WT

BLOCKED = [
    SCRAPINGBEE.replace("curl -s", "curl -s -X POST"), SCRAPINGBEE.replace("curl -s", "curl -s -d x=1"),
    SCRAPINGBEE.replace("curl -s", "curl -s --request DELETE"), SCRAPINGBEE.replace("curl -s", "curl -s -F a=@b"),
    SCRAPINGBEE.replace('-o "$f"', "-o /etc/x"),
]
ALLOWED = []


@pytest.mark.parametrize("cmd", BLOCKED)
def test_blocked(cmd):
    assert G.check(cmd, WT)
