"""Rule: mutating `railway` commands against production, or with no explicit environment."""
import pytest
from guardlib import G, WT

BLOCKED = [
    "EMPTY=; railway up --environment pro${EMPTY}duction",  # Codex round 4 on #188: glued expansion
    "railway {up,--environment=production}",
    "EMPTY=; npx railway@latest up --environment pro${EMPTY}duction",  # Codex round 5 on #188: versioned name
    "railway up", "railway redeploy -e production", "railway variables --set A=1 --environment=prod",
    "railway -e production up", "railway run -e production npm run migrate",
    "railway run --environment production -- psql $DATABASE_URL -c 'select 1'",
    "railway run --environment production psql", "railway variables --set X=1 --environment production",
    "railway redeploy -e production", "railway environment delete production", "railway volume delete -e production",
]
ALLOWED = [
    "railway logs", "railway status", "railway up -e staging", "railway variables -e production",
    "railway logs -e production", "railway link", "railway service", "railway environment",
    "railway environment list", "railway variables -e production", "railway whoami",
]


@pytest.mark.parametrize("cmd", BLOCKED)
def test_blocked(cmd):
    assert G.check(cmd, WT)


@pytest.mark.parametrize("cmd", ALLOWED)
def test_allowed(cmd):
    assert G.check(cmd, WT) is None
