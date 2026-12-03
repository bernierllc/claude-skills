"""Rule: a `curl` that sends a body or a method other than GET/HEAD changes the remote resource.

Inside `railway run` (production credentials) a curl that picks any method or writes a file is not a read-only
probe either; outside it, a standalone or nested curl write is blocked the same way.
"""
import pytest
from guardlib import G, SCRAPINGBEE, WT

BLOCKED = [
    SCRAPINGBEE.replace("curl -s", "curl -s -X POST"), SCRAPINGBEE.replace("curl -s", "curl -s -d x=1"),
    SCRAPINGBEE.replace("curl -s", "curl -s --request DELETE"), SCRAPINGBEE.replace("curl -s", "curl -s -F a=@b"),
    SCRAPINGBEE.replace('-o "$f"', "-o /etc/x"),
    "curl -X DELETE https://example.com/resource", "curl -XPOST https://example.com", "curl -d x=1 https://example.com",
    "curl --data-raw x https://example.com", "curl -F a=@b https://example.com", "curl -T f https://example.com",
    "curl --json '{}' https://example.com", "curl --request=PUT https://example.com", "curl -sK cfg https://x",
    "echo $(curl -X POST https://example.com)", "bash -c 'curl -s -X PATCH https://example.com'",
]
ALLOWED = [
    "curl -s https://example.com", "curl -X GET https://example.com", "curl -X HEAD https://example.com",
    "curl -I https://example.com", "curl -sS -o /tmp/x https://example.com", "curl -H 'X-Data: 1' https://x",
]


@pytest.mark.parametrize("cmd", BLOCKED)
def test_blocked(cmd):
    assert G.check(cmd, WT)
