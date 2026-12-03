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
    # Codex round 29 on #188: only known read-only subcommands pass; aliases and unknown subcommands mutate
    "bunx @railway/cli up --environment production", "railway env delete production --yes",
    "railway service source disconnect --service api --environment production",
    "printf '%s' x | railway variable --set-from-stdin API_KEY --environment production",
    "railway frobnicate -e production",
    # Codex round 30 on #188: delete aliases and edit write; a child's --help / --environment is not railway's
    "railway variable rm API_KEY -e production", "railway variable edit -e production --yes",
    "railway ssh -e production -- bash -c 'psql \"$DATABASE_URL\" -c \"DROP TABLE users\"' --help",
    "railway run -e production -- bash -c 'psql \"$DATABASE_URL\" -c \"DROP TABLE users\"' --environment=staging",
    # Codex round 31 on #188: a `--` after the child command is the child's, not railway's separator
    "railway run -e production node migrate.js --environment staging -- --verbose",
    # Codex round 32 on #188: `railway run` runs its child here, so the child's own rules apply in any environment
    "railway run -e staging -- git reset --hard", "railway run -e staging git reset --hard",
    # Codex round 35 on #188: init creates a remote project
    "railway init --name review-probe --workspace example --json",
    # Codex round 36 on #188: `local` is an alias of `run`, so the child's --environment is the child's
    "railway local -e production node migrate.js --environment staging",
    "npx @railway/cli local -e production node migrate.js --environment staging",
    # Codex round 38 on #188: a positional is never read as the environment; deleting any environment blocks
    "railway environment delete --2fa-code 123456 production --yes",
    "railway environment edit --service-config api deploy.numReplicas 0 --json",
    "railway environment delete production -e staging --yes", "railway env delete staging --yes",
]
ALLOWED = [
    "railway logs", "railway status", "railway up -e staging", "railway variables -e production",
    "railway logs -e production", "railway link", "railway service", "railway environment",
    "railway environment list", "railway variables -e production", "railway whoami",
    "railway up --help", "railway env",  # Codex round 29 on #188: help only prints usage
    "railway environment config --environment production --json", "railway service link api",  # round 30
    "railway run -e staging -- npm test -- --watch=false",  # round 31: the child's own `--`
    "railway run -e staging -- git status",  # round 32: a harmless child passes
    "railway environment edit -e staging --service-config api deploy.numReplicas 0",  # round 38
    "railway ssh -e staging -- git reset --hard",  # round 32: ssh runs its child in the staging container
]


@pytest.mark.parametrize("cmd", BLOCKED)
def test_blocked(cmd):
    assert G.check(cmd, WT)


@pytest.mark.parametrize("cmd", ALLOWED)
def test_allowed(cmd):
    assert G.check(cmd, WT) is None
