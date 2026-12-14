"""Rule: review round 2 findings (GAWG-06 to GAWG-09), one regression test each. Each failing input must refuse."""
import os
from unittest import mock

import pytest
from guardlib import FIX, MARKED, N, WORK, G, check, reset_calls, set_issue, write_config

R = "repos/acme-org/widgets"
URL = f"https://api.github.com/{R}"
RS = f"https://api.github.com/{R}/rulesets/1"


@pytest.fixture(autouse=True)
def fresh():
    reset_calls()
    set_issue()
    write_config()
    yield


# GAWG-06: a clustered -X and every transfer after --next count
@pytest.mark.parametrize("cmd", [
    f"curl -sSX DELETE {RS}",
    f"curl -sSXDELETE {RS}",
    f"curl -sS -X PUT {RS} --next {URL}",
    f"curl -X DELETE {RS} --next -X GET {RS}",
    f"curl -sSX PATCH -d '{{\"default_branch\":\"dev\"}}' {URL}",
])
def test_clustered_method_and_next_transfers_refuse(cmd):
    assert check(cmd), cmd


@pytest.mark.parametrize("cmd", [
    f"curl -sSX GET {URL}",
    f"curl -sS {URL} --next {URL}/branches",
])
def test_clustered_reads_stay_open(cmd):
    assert check(cmd) == [], cmd


# GAWG-07: a parse error near a repository URL fails closed
@pytest.mark.parametrize("cmd", [
    f"curl -X PATCH -d \"${{BODY:-\"{{}}\"}}\" {URL}",
    f"wget --method=PATCH --body-data=\"${{BODY:-\"{{}}\"}}\" {URL}",
])
def test_unparseable_client_write_refuses(cmd):
    assert check(cmd), cmd


# GAWG-08: an inherited GH_HOST refuses the create
def test_inherited_gh_host_refuses_the_create():
    assert check(MARKED) == []
    with mock.patch.dict(os.environ, {"GH_HOST": "fixture.invalid"}):
        out = check(MARKED, extra=None)
    assert out and "GH_HOST" in out[0]


# GAWG-09: a configured binary under the working directory is refused, even without .git and even as a symlink
def test_binary_under_the_working_directory_is_refused(tmp_path):
    exe = os.path.join(WORK, "gh-local")
    with open(exe, "w") as f:
        f.write("#!/bin/sh\nexit 0\n")
    os.chmod(exe, 0o755)
    with mock.patch.object(G, "CWD", WORK):
        path, why = G.resolve_binary(exe, ())
    assert path is None and "working" in why


def test_symlink_in_the_working_directory_is_refused():
    target = os.path.join(FIX, "gh-stub")
    link = os.path.join(WORK, "gh-link")
    if os.path.lexists(link):
        os.remove(link)
    os.symlink(target, link)
    with mock.patch.object(G, "CWD", WORK):
        path, why = G.resolve_binary(link, ())
    assert path is None, why


# ---- round 3 (GAWG-11 to GAWG-15). DESIGN RESET: a curl/wget write with a repository or GraphQL URL anywhere is refused.
GQL = "https://api.github.com/graphql"


@pytest.mark.parametrize("cmd", [
    f"curl {GQL} --next -X PATCH --json '{{\"default_branch\":\"dev\"}}' {URL}",
    f"curl {URL} --next -X PATCH --json '{{}}' {RS}",
    f"curl -sTpayload.json -X PATCH -H 'Content-Type: application/json' {URL}",
    f"curl -sTpayload.json -X PATCH {URL}",
    f"wget --method=PATCH --body-file=p.json {URL}",
])
def test_client_write_with_repo_url_anywhere_refuses(cmd):
    assert check(cmd), cmd


def test_client_write_elsewhere_stays_open():
    assert check("curl -sS -X POST -d '{}' https://example.com/hook") == []
    # round 5: every curl/wget write aimed at a GitHub host is refused (use gh api); this is stricter than plan item 9
    assert check(f"curl -sS -X POST -d '{{}}' https://api.github.com/{R}/issues")


# GAWG-13: an argument gh api cannot be inspected on a repository write
def test_unreadable_gh_api_field_on_repo_patch_refuses():
    assert check(f'gh api -X PATCH {R} "$field"')


# GAWG-14: a workspace-controlled hop in the middle of a configured path
def test_intermediate_symlink_hop_in_the_workspace_is_refused():
    outside = os.path.join(FIX, "outside")
    os.makedirs(outside, exist_ok=True)
    hop = os.path.join(WORK, "hop")
    link = os.path.join(outside, "link")
    for p in (hop, link):
        if os.path.lexists(p):
            os.remove(p)
    os.symlink(os.path.join(FIX, "gh-stub"), hop)
    os.symlink(hop, link)
    with mock.patch.object(G, "CWD", WORK):
        path, why = G.resolve_binary(link, ())
    assert path is None, why


# GAWG-16 to GAWG-18 and the round 4 P2s: fragment, repository-ID alias, abbreviated options, protected curl paths
@pytest.mark.parametrize("cmd", [
    "gh api -X POST 'repos/acme-org/widgets/rulesets#x' --input p.json",
    "gh api 'graphql#x' -f query='mutation { deleteRepositoryRuleset(input:{}) { clientMutationId } }'",
    "gh api -X DELETE 'repos/acme-org/widgets/branches/main/protection#x'",
    "gh api -X PUT 'orgs#x'",
])
def test_fragment_in_a_write_endpoint_refuses(cmd):
    assert check(cmd)


@pytest.mark.parametrize("cmd", [
    "gh api -X PUT repositories/123/rulesets/4 --input p.json",
    "gh api -X PATCH repositories/123 -f default_branch=dev",
    "curl -X PATCH -d @p https://api.github.com/repositories/123",
])
def test_repository_id_alias_writes_refuse(cmd):
    assert check(cmd)


def test_repository_id_alias_reads_stay_open():
    assert not check("gh api repositories/123")


@pytest.mark.parametrize("cmd", [
    f"wget --meth=DELETE {RS}",
    f"curl --js '{{}}' https://api.github.com/{R}/rulesets",
    f"curl -X PUT -d @f https://api.github.com/{R}/branches/main/protection",
    f"curl -X PATCH -d @p https://api.github.com/{R}/.",
    f"curl -X DELETE https://api.github.com/{R}/%72ulesets/1",
])
def test_curl_wget_abbreviated_or_protected_writes_refuse(cmd):
    assert check(cmd)


# GAWG-19 to GAWG-23: a curl/wget write is judged by where it goes
@pytest.mark.parametrize("cmd", [
    f"u=rulesets; curl -X DELETE https://api.github.com/{R}/$u/1",
    f'curl -X DELETE "https://api.github.com/{R}/$(echo rulesets)/1"',
    f"curl -X DELETE https://api.github.com/{R}/rule${{x}}sets/1",
    f"curl -X DELETE 'https://api.github.com/{R}/rule{{s}}ets/1'",
    f"wget --method=DELETE 'https://api.github.com/{R}/rule{{s}}ets/1'",
    f"curl -X PUT 'https://api.github.com/{R}/branches/main/protectio{{n}}'",
    "curl -X PATCH -d @p 'https://api.github.com/repo{s}/acme-org/widgets'",
    "curl -X PATCH -d @p https://api.github.com/repositories/1/x/..",
    "curl -X PATCH -d @p https://api.github.com/%72epos/acme-org/widgets",
    "curl -X PATCH -d @p 'https://$HOST/repos/acme-org/widgets'",
    "curl --form-string a=b https://api.github.com/repos/acme-org/widgets",
])
def test_curl_wget_write_by_destination_refuses(cmd):
    assert check(cmd)


# Round 6: curl 8.3 expand-* options, an empty port, scheme-less computed hosts, a leading space
@pytest.mark.parametrize("cmd", [
    "curl --expand-request DELETE https://api.github.com/repos/o/r/rulesets/1",
    "curl --expand-request=DELETE https://api.github.com/repos/o/r/rulesets/1",
    "curl --expand-data x=1 https://api.github.com/repos/o/r",
    "curl --expand-json '{}' https://api.github.com/repos/o/r",
    "curl --expand-form a=b https://api.github.com/repos/o/r",
    "curl -X POST -d x https://api.github.com:/repositories/1/environments/prod",
    "curl -X POST -d x https://api.github.com:/orgs/acme",
    "curl -X POST -d x api.%67ithub.com/orgs/acme",
    "curl -X POST -d x api.$H.com/orgs/acme",
    "curl -X POST -d x ' https://api.github.com/orgs/acme'",
])
def test_round6_curl_bypasses_refuse(cmd):
    assert check(cmd), cmd


# Round 7: punctuation in a short cluster, rewritable paths on any host, curl variables, non-ASCII hosts
@pytest.mark.parametrize("cmd", [
    "curl -#XDELETE https://api.github.com/repos/o/r/rulesets/1",
    "curl -#X DELETE https://api.github.com/repos/o/r/rulesets/1",
    "curl -sS#X DELETE https://acme.ghe.com/repos/o/r/branches/main/protection",
    "curl -#d x https://api.github.com/graphql",
    "curl -#F a=b https://api.github.com/repos/o/r/rulesets",
    "curl -#T f https://api.github.com/repos/o/r/rulesets/1",
    "curl -X PATCH https://acme.ghe.com/repos/o/r/. -d x",
    "curl -X PATCH https://acme.ghe.com/repos/o/./r -d x",
    "curl -X PATCH https://acme.ghe.com/repos/o/r// -d x",
    "curl -X PATCH https://acme.ghe.com/Repos/o/r -d x",
    "curl -X POST https://acme.ghe.com/api/GraphQL -d x",
    "curl -X POST https://acme.ghe.com/repo%73/o/r -d x",
    "curl -X DELETE https://acme.ghe.com/api/v3/ruleset%73/1",
    "curl -X DELETE --variable a=https://api.gith --variable b=ub.com/repos/o/r/rule --expand-url '{{a}}{{b}}'",
    "curl -X PATCH --variable p=repos/o/r --expand-url 'https://acme.ghe.com/{{p}}' -d x",
    "curl -X POST -d x https://api.ｇｉｔｈｕｂ.com/orgs/acme",
])
def test_round7_curl_bypasses_refuse(cmd):
    assert check(cmd), cmd


# Round 8: globbing in the path, --url= and --request-target, a graphql path parameter
@pytest.mark.parametrize("cmd", [
    "curl -X DELETE 'https://x.example/repos/o/r/rule[s]ets/1'",
    "curl -X DELETE 'https://x.example/repos/o/r/rule{s}ets/1'",
    "curl -X PUT 'https://x.example/repos/o/r/branches/main/pro[t]ection' -d @q",
    "curl -X PATCH 'https://x.example/re[p]os/o/r' -d @q",
    "curl -X POST 'https://x.example/api/g[r]aphql' -d @q",
    "curl -X DELETE --url=https://x.example/repos/o/r/rule%73ets/1",
    "curl -X POST --url=https://x.example/api/graph%71l -d @q",
    "curl -X DELETE --url=x.example/repos/o/r/rule%73ets/1",
    "curl -X DELETE --request-target /repos/o/r/rule%73ets/1 https://x.example/",
    "curl -X POST --request-target=graphql -d @q https://x.example/",
    "curl -X POST 'https://ghe.corp.example/api/graphql;x' -d @q",
])
def test_round8_curl_bypasses_refuse(cmd):
    assert check(cmd), cmd


# Round 9 (P2): a computed API-shaped path refuses; file paths, IPv6, ${ID} and %20 stay open
@pytest.mark.parametrize("cmd", [
    "K=rulesets; curl -X DELETE https://ghe.example/api/v3/orgs/o/$K/1",
    "K=x; curl -X PUT https://ghe.example/repos/o/r/branches/main/$K -d @x",
    "S=x; curl -X POST https://ghe.example/api/graphql$S -d @q",
    "curl -X PATCH localhost:3000/repos/o/r -d @q",
    # round 10: a computed segment outside the last one, userinfo and IPv6 scheme-less operands, quoted or spaced words
    "R=repos/o/r; curl -X PATCH \"https://api.octo.ghe.com/${R}\" -d x=1",
    "A=repos/o; curl -X PATCH \"https://api.octo.ghe.com/${A}/r\" -d x=1",
    "A=repos/o; curl -X PATCH \"https://api.octo.ghe.com/x/${A}/r\" -d x=1",
    "curl -X PATCH u:p=@api.octo.ghe.com/repos/o/r -d x=1",
    "curl -X PATCH :p@api.octo.ghe.com/repos/o/r -d x=1",
    "curl -X PATCH '[::1]:3000/repos/o/r' -d x=1",
    "curl -X PATCH --url '[::1]/repos/o/r' -d x=1",
    "curl -X PATCH \" https://ghe.corp.example/repos/o/r\" -d x=1",
    # round 11: spaces or quotes inside --url=, several @ in userinfo, an IPv6 zone id, a computed host, pinned over-refusals
    "curl -X PATCH --url=\" ghe.corp.example/repos/o/r\" -d x=1",
    "curl -X PATCH --url=\" https://ghe.corp.example/repos/o/r\" -d x=1",
    "curl -X PATCH -d x u@v@ghe.corp.example/repos/o/r",
    "curl -X PATCH -d x '[fe80::1%25eth0]/repos/o/r'",
    "curl -X PATCH $BASE/repos/o/r -d x",
    "curl -X PATCH \"${BASE}/repos/o/r\" -d x",
    "curl -X POST https://hooks.example.com/${ID} -d x",
    "curl -X POST http://localhost:3000/items/$ID/comments -d x=1",
    # round 12 (GAWG-46, 47): scheme-less dotless, userinfo, port, bracket and computed hosts get the same odd-path checks
    "curl -X DELETE ghe/api/v3/repos/o/r/%72ulesets/1",
    "curl -X DELETE ghe:8443/api/v3/repos/o/r/%72ulesets/1",
    "curl -X DELETE u@ghe.corp.com/repos/o/r/%72ulesets/1",
    "curl -X DELETE u:p@10.0.0.5/repos/o/r/%72ulesets/1",
    "curl -X DELETE '[::1]/repos/o/r/%72ulesets/1'",
    "curl -X DELETE \"$BASE/repos/o/r/%72ulesets/1\"",
    "wget --method=DELETE ghe/api/v3/repos/o/r/%72ulesets/1",
    "curl -X DELETE ghe/repos/o/r/rule%73ets/1",
    "curl -X DELETE ghe/repos/o/r/$K/1",
    "curl -X DELETE $BASE/repos/o/r/$K/1",
    "curl -X DELETE -d x u@ghe.corp.com/repos/o/r/$X/1",
    "curl -X PATCH -d x ghe/repos/x/../o/r",
    "curl -X PATCH -d x u@ghe.corp.com/repos/x/../o/r",
    "curl -X PUT -d x ghe/repos/o/r/branches/main/%70rotection",
    "curl -X PATCH -d x u:p@$BASE/repos/o/r",
    "curl -X POST -d x u:p@ghe/repos/o/r",
    "curl -X PATCH -d x u@localhost:8080/repos/o/r",
    "curl -X POST -d x u@ghe/graphql",
    # pinned over-refusals (GAWG-48): a file operand shaped like repos/o/r is judged as a URL
    "curl -X POST -d x -o repos/o/r http://example.com/up",
    "curl -X POST -T work/repos/o/r http://example.com/up",
])
def test_round9_computed_api_paths_refuse(cmd):
    assert check(cmd), cmd


def test_round12_long_operands_are_linear():
    import time
    t = time.time()
    for w in ("a." * 10000, "a@" * 10000, "x/" * 10000, "$a/" * 7000, "github." * 6000 + "x@x.com/api/x"):
        check(f"curl -X DELETE '{w}'")
    assert time.time() - t < 2, "regex backtracking on a long operand (GAWG-49)"


# GAWG-51 to 54: dotless and file-like hosts with an API-shaped or escaped path are judged like any other URL
@pytest.mark.parametrize("cmd", [
    "curl -X PATCH -d '{\"default_branch\":\"x\"}' 'u:p=@ghe/api/v3/repos/o/r'",
    "curl -X PATCH -d '{\"default_branch\":\"x\"}' '@ghe/api/v3/repos/o/r'",
    "curl -X PATCH -d '{\"default_branch\":\"x\"}' 'x=@ghe/api/v3/repos/o/r'",
    "curl -X DELETE 'u:p=@ghe/api/v3/repos/o/r/%72ulesets/1'",
    "curl -X DELETE 'u:p=@ghe/api/v3/repos/o/r/$X/1'",
    "curl -X DELETE ghe/x/repos/o/r/%72ulesets/1",
    "curl -X DELETE ghe/%61pi/v3/repos/o/r/%72ulesets/1",
    "curl -X DELETE '%67he/api/v3/repos/o/r/%72ulesets/1'",
    "curl -X DELETE '{a,b}/api/v3/repos/o/r/rulesets/1'",
    "curl -X DELETE '$H/x/repos/o/r/%72ulesets/1'",
    "curl -X PATCH -d '{\"default_branch\":\"x\"}' '%67he/api/v3/repos/o/r'",
])
def test_round13_dotless_and_file_like_hosts_refuse(cmd):
    assert check(cmd), cmd


# GAWG-55 to 57: the host is what follows the last @, and path shapes are read after percent-decoding
@pytest.mark.parametrize("cmd", [
    "curl -X PATCH -d '{\"default_branch\":\"x\"}' '@%67he.corp.com/api/v3/repos/o/r'",
    "curl -X PATCH -d '{\"default_branch\":\"x\"}' '@%67he/api/v3/repos/o/r'",
    "curl -X DELETE '@%67he/api/v3/repos/o/r/%72ulesets/1'",
    "curl -X DELETE '=@%67he.corp.com/api/v3/repos/o/r/%72ulesets/1'",
    "curl -X DELETE '@{a,b}/api/v3/repos/o/r/%72ulesets/1'",
    "curl -X DELETE '@[ghe]/api/v3/repos/o/r/%72ulesets/1'",
    "curl -X DELETE '@{a,b}/api/graphql'",
    "wget --method=DELETE '@%67he/api/v3/repos/o/r/%72ulesets/1'",
    "curl -X DELETE --url '@%67he/api/v3/repos/o/r/%72ulesets/1'",
    "curl -X PATCH -d '{\"default_branch\":\"x\"}' '%67he/%61pi/v3/%72epos/o/r'",
    "curl -X PATCH -d '{\"default_branch\":\"x\"}' 'u:p@%67he/%61pi/v3/%72epos/o/r'",
    "curl -X PATCH -d '{\"default_branch\":\"x\"}' '%67he:8443/%61pi/v3/%72epos/o/r'",
    "curl -X DELETE '%67he/%61pi/v3/%72epos/o/r/%72ulesets/1'",
    "curl -X PATCH -d x '{a,b}/%61pi/v3/%72epos/o/r'",
    "curl -X PATCH -d x '%67he/%61pi/graph%71l'",
    "curl -X DELETE 'ghe/%2561pi/v3/%2572epos/o/r/%2572ulesets/1'",
])
def test_round14_empty_userinfo_and_escaped_shapes_refuse(cmd):
    assert check(cmd), cmd


# GAWG-58: a file operand with an escape or a computed head stays open unless it reads as an API path once decoded
@pytest.mark.parametrize("cmd", [
    "curl -X POST -F 'file=@dist/app%2Bv2.tar.gz' https://example.com/upload",
    "curl -X POST -d @payload/%41.json https://hooks.example.com/h",
    "curl -X POST -o logs/run%2F1.txt https://example.com/h -d x",
    "curl -X POST -d x --cacert certs/ca%41.pem https://example.com/h",
])
def test_round14_escaped_file_operands_stay_open(cmd):
    assert not check(cmd), cmd


# GAWG-63: the github host test folds case the way the old regex did (dotless i counts as i)
@pytest.mark.parametrize("cmd", [
    "curl -X DELETE https://u:p@gıthub.com",
    "curl -X DELETE gıthub.com",
    "curl -X DELETE https://a@Gİthub.com",
])
def test_round16_case_folded_github_hosts_refuse(cmd):
    assert check(cmd), cmd


# GAWG-50: a dotless host with an API-shaped path holding an escape or a double slash is refused (documented over-refusal)
@pytest.mark.parametrize("cmd", [
    "curl -X POST -d x localhost/api/items/%7Eme",
    "curl -X POST -d x 'host/api/v1//items'",
])
def test_round13_dotless_escaped_api_paths_are_over_refused(cmd):
    assert check(cmd), cmd


@pytest.mark.parametrize("cmd", [
    "curl -X POST https://example.com/upload -F archive=@build/repos/o/r",
    "curl -X POST https://example.com/h --data-binary @work/repos/acme/widgets",
])
def test_round11_file_operands_stay_open(cmd):
    assert not check(cmd), cmd


@pytest.mark.parametrize("cmd", [
    "curl -X POST -d @/work/repos/proj/out.json https://hooks.example.com/h",
    "curl -T /work/repos/a/b https://up.example.com/f",
    "curl -X POST -o /tmp/graphql -d x https://example.com/h",
    "curl -X POST -d text=/graphql https://example.com/h",
    "curl -X POST -H 'Referer: /graphql' -d x https://example.com/h",
    "curl -X POST 'https://hooks.example.com/services/${ID}' -d x",
    "curl -X POST 'http://[::1]:8080/x' -d x",
    "curl -X POST 'https://example.com/a%20b' -d x",
    "T=abc; curl -X POST https://hooks.example.com/services/$T -d x",
])
def test_round9_ordinary_writes_stay_open(cmd):
    assert not check(cmd), cmd


@pytest.mark.parametrize("cmd", [
    "curl -X POST -d 'url=https://example.com/x' https://hooks.example.com/h",
    "curl -X POST -d '{\"url\":\"https://example.com/x\"}' https://hooks.example.com/h",
    "curl -X POST --json '{\"a\":\"https://b.com/c\"}' https://example.com/h",
    "curl -X POST -H 'X-Url:https://a.com/b' https://hooks.example.com/h",
    "curl -X POST -d 'path=a//b' https://example.com/h",
    "curl -X POST -d 'cwd=src/..' https://example.com/h",
    "curl -T ./a/../b https://up.example.com/f",
    "curl -X POST 'https://api.example.com/v1/items?name=a%20b' -d x",
    "curl -X POST 'https://api.example.com/x?next=https://a.com' -d x",
])
def test_round8_ordinary_writes_stay_open(cmd):
    assert not check(cmd), cmd


@pytest.mark.parametrize("cmd", [
    "curl -X POST -d x https://example.com/orgs/5/invite",
    "curl -X POST -d '{\"text\":\"deploy /environments/prod ok\"}' https://hooks.example.com/services/x",
    "curl -X POST -d x https://example.com/protection-rules",
    "curl -X POST -d x https://hooks.example.com/services/$TOKEN",
])
def test_curl_write_to_an_unrelated_literal_host_stays_open(cmd):
    assert not check(cmd), cmd


@pytest.mark.parametrize("cmd", [
    "gh api -X DELETE 'repos/acme-org/widgets/Rulesets/1'",
    "gh api -X PATCH 'REPOS/acme-org/widgets' -f default_branch=dev",
    "gh api -X POST GraphQL -f query='mutation { deleteRepositoryRuleset(input:{}) { clientMutationId } }'",
])
def test_protected_paths_are_case_insensitive(cmd):
    assert check(cmd)


# GAWG-15: a gh placeholder names no repository the ask could bind
@pytest.mark.parametrize("repo", ["{repo}", ":repo", "wid{gets"])
def test_placeholder_repository_refuses_the_create(repo):
    out = check(MARKED.replace(f"{N}/rulesets", f"'repos/acme-org/{repo}/rulesets'"))
    assert out and "placeholder" in out[0], out
