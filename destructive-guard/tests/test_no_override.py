"""No self-approval: text the agent writes into its own command never unblocks it."""
import pytest
from guardlib import G, WT

MUST_BLOCK = ["git reset --hard  # destructive-ok: user asked"]


@pytest.mark.parametrize("cmd", MUST_BLOCK)
def test_rule_still_matches(cmd):
    assert G.check(cmd, WT)
