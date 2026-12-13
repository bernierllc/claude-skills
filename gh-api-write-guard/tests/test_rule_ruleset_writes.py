"""Rule: an agent never changes or deletes an existing ruleset, through gh, curl or wget, REST or GraphQL.
Also the payload-shaped rows (existing-ruleset updates sent as PUT or PATCH with a body file) and default-branch changes."""
import pytest
from guardlib import FIX, N, R, check

BODY = f"--input {FIX}/rs.json"
BLOCKED = [
    # gh api: every PUT, PATCH and DELETE of a ruleset, with or without a body
    f"gh api -X PUT {N}/rulesets/123 {BODY}", f"gh api -X PATCH {N}/rulesets/123 {BODY}",
    f"gh api -X DELETE {N}/rulesets/123", f"gh api --method=PUT /{N}/rulesets/123 {BODY}",
    f"gh api -X PUT {R}/rulesets/9 {BODY}", f"gh api -X PATCH {R}/rulesets/9 -f enforcement=disabled",
    "gh api -X PUT orgs/acme-org/rulesets/5 " + BODY, "gh api -X DELETE orgs/acme-org/rulesets/5",
    f"gh api {N}/rulesets/123 -X PATCH {BODY}",
    # a POST to an existing ruleset id or sub-path is not a create
    f"gh api -X POST {N}/rulesets/123 {BODY}", f"gh api -X POST {N}/rulesets/123/history {BODY}",
    # GraphQL ruleset mutations
    "gh api graphql -f query='mutation { updateRepositoryRuleset(input:{}) { clientMutationId } }'",
    "gh api graphql -f query='mutation { deleteRepositoryRuleset(input:{}) { clientMutationId } }'",
    "gh api graphql -f query='mutation { createRepositoryRuleset(input:{}) { clientMutationId } }'",
    # curl and wget: every method and every spelling against a rulesets URL
    f"curl -X PUT --data @{FIX}/rs.json https://api.github.com/{N}/rulesets/123",
    f"curl -X PATCH --data @{FIX}/rs.json https://api.github.com/{N}/rulesets/123",
    f"curl -X DELETE https://api.github.com/{N}/rulesets/123",
    f"curl -X POST --data @{FIX}/rs.json https://api.github.com/{N}/rulesets",
    f"curl --data @{FIX}/rs.json https://api.github.com/{N}/rulesets",
    f"curl -XPOST -d @{FIX}/rs.json https://api.github.com/{N}/rulesets",
    f"curl --request=POST --json @{FIX}/rs.json https://api.github.com/{N}/rulesets",
    f"wget --method=POST --body-file={FIX}/rs.json https://api.github.com/{N}/rulesets",
    f"wget --method=PUT --body-file={FIX}/rs.json https://api.github.com/{N}/rulesets/123",
    f"wget --post-file={FIX}/rs.json https://api.github.com/{N}/rulesets",
    f"curl -X $M https://api.github.com/{N}/rulesets/123",
    f"sh -c 'curl -X POST -d @{FIX}/rs.json https://api.github.com/{N}/rulesets'",
    # default-branch changes
    f"gh api -X PATCH {R} -f default_branch=dev", f"gh api -X PATCH {R} -F default_branch=dev",
    f"gh api -X PATCH {R} --input {FIX}/rs.json", f"gh api -X PATCH {R} -F body=@{FIX}/rs.json",
    f"gh api --method PATCH /{R} -f default_branch=dev", "gh repo edit acme-org/widgets --default-branch dev",
    "gh repo edit --default-branch dev", "sh -c 'gh repo edit acme-org/widgets --default-branch dev'",
    f"curl -X PATCH -d '{{\"default_branch\":\"dev\"}}' https://api.github.com/{R}",
    f"curl -X PATCH -d @{FIX}/rs.json https://api.github.com/{R}",
    f"wget --method=PATCH --body-data='{{\"default_branch\":\"dev\"}}' https://api.github.com/{R}",
    f"curl -X PATCH -d \"$BODY\" https://api.github.com/{R}",
    f"curl -d @{FIX}/rs.json https://api.github.com/graphql",
]
ALLOWED = [
    f"gh api {N}/rulesets", f"gh api {N}/rulesets/123", f"gh api -X GET {N}/rulesets/123 --jq .name",
    f"curl https://api.github.com/{N}/rulesets/123", f"wget -qO- https://api.github.com/{N}/rulesets",
    f"gh api {R}", f"gh api -X PATCH {R} -f description=hello", "gh repo view acme-org/widgets",
    "gh repo edit acme-org/widgets --description hello",
    "gh api graphql -f query='query { viewer { login } }'",
]


@pytest.mark.parametrize("cmd", BLOCKED)
def test_blocked(cmd):
    assert check(cmd), cmd


@pytest.mark.parametrize("cmd", ALLOWED)
def test_allowed(cmd):
    assert check(cmd) == [], cmd


@pytest.mark.parametrize("cmd", [c for c in BLOCKED if "-X POST" not in c and "--request=POST" not in c])
def test_refused_even_with_a_fully_valid_installation_and_marker(cmd):
    assert check(f"{cmd} # ask: https://github.com/acme-org/acme-asks/issues/220")
