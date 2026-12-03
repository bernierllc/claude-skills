"""Rule: `supabase db reset|push` against the linked (remote) database."""
import pytest
from guardlib import G, WT

BLOCKED = [
    "EMPTY=; supabase db pu${EMPTY}sh --linked", "supabase db {push,--linked}",  # Codex round 4 on #188
    "EMPTY=; npx supabase@latest db pu${EMPTY}sh --linked",  # Codex round 5 on #188: versioned name
    "supabase db reset --linked", "npx supabase db push --linked", "supabase --workdir x db reset --linked",
    "supabase db reset --linked=true", "npx supabase@latest db push --linked", "supabase db push --db-url postgres://x",
    "supabase db reset --remote --yes",  # Codex round 30 on #188: the documented remote selector
    # Codex round 31 on #188: fail closed. push needs --local or --dry-run (it defaults to the linked project);
    # reset passes only with local-only flags
    "supabase db reset --project-ref abcdefghijklmnopqrst --yes", "npx supabase@2 db push",
    "supabase db push --linked=false",
    # Codex round 32 on #188: exemptions read the effective flag: the last value wins, words after `--` are not
    # flags, and a word that may be the previous flag's value is not a flag
    "supabase db push --dry-run --dry-run=false --linked --yes", "supabase db reset --linked --yes -- --local",
    "supabase db push --workdir --local --linked",
    # Codex round 33 on #188: a disabling form anywhere wins; global flags between db and push/reset are skipped
    "supabase db push --dry-run --skip-vault --dry-run=false", "supabase db --debug push",
    "supabase db --debug reset --linked",
    # Codex round 34 on #188: a flag's value between db and push/reset
    "supabase db --output json push --linked --yes", "supabase db --workdir /tmp reset --linked --yes",
    "npx supabase db --output json push",
    # Codex round 35 on #188: a `reset` that may be a flag's value never exempts a push
    "supabase db --workdir reset push", "npx supabase db --workdir reset push",
]
ALLOWED = [
    "supabase db reset", "supabase db push --local", "supabase db push --dry-run --linked",
    "supabase db reset --no-seed --yes", "supabase status",  # round 31: local-only reset flags
    "supabase db push --dry-run=true",  # round 32
    "supabase db --debug reset", "supabase db push --skip-vault --dry-run",  # round 33
    "supabase db --workdir /tmp reset",  # round 34
]


@pytest.mark.parametrize("cmd", BLOCKED)
def test_blocked(cmd):
    assert G.check(cmd, WT)


@pytest.mark.parametrize("cmd", ALLOWED)
def test_allowed(cmd):
    assert G.check(cmd, WT) is None
