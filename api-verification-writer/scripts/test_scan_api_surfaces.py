#!/usr/bin/env python3
"""Self-check for scan-api-surfaces.py. Run: python3 test_scan_api_surfaces.py

Behavior under test: spec, MCP dump and code routes are merged; disagreements
between them become findings; path params normalize across frameworks.
"""

import importlib.util
import json
import sys
import tempfile
from pathlib import Path

_spec = importlib.util.spec_from_file_location("scan_api_surfaces", Path(__file__).with_name("scan-api-surfaces.py"))
sas = importlib.util.module_from_spec(_spec)
sys.modules["scan_api_surfaces"] = sas
_spec.loader.exec_module(sas)


def build_repo(root: Path) -> None:
    (root / "openapi.json").write_text(json.dumps({
        "security": [{"bearer": ["events.read"]}],
        "paths": {
            "/v1/events": {"get": {"summary": "List events"}},
            "/v1/health": {"get": {"security": []}},
            "/v1/ghost": {"get": {}},
        }}))
    (root / "src").mkdir()
    (root / "src/routes.ts").write_text(
        "app.get('/v1/events', h)\napp.post('/v1/secret/:id', h)\napp.get('/health', h)\n")
    (root / "app/v1/events/[id]").mkdir(parents=True)
    (root / "app/v1/events/[id]/route.ts").write_text("export async function DELETE() {}\n")
    (root / "tools.json").write_text(json.dumps({"tools": [
        {"name": "send_email", "description": "Send", "annotations": {"destructiveHint": True}, "outputSchema": {}},
        {"name": "mystery"}]}))


def run(root: Path) -> dict:
    out = []
    import io, contextlib
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        assert sas.main(["--root", str(root), "--mcp-tools", str(root / "tools.json")]) == 0
    return json.loads(buf.getvalue())


def test_normalize():
    assert sas.normalize("/a/:id/[slug]/<int:n>/{x}/") == "/a/{id}/{slug}/{n}/{x}"


def test_findings():
    with tempfile.TemporaryDirectory() as d:
        root = Path(d)
        build_repo(root)
        res = run(root)
        mcp = {f["kind"]: f for f in res["findings"] if f["kind"].startswith("mcp-")}
        assert mcp["mcp-no-description"]["tools"] == ["mystery"] and mcp["mcp-no-annotations"]["tools"] == ["mystery"]
        assert "send_email" not in mcp["mcp-no-annotations"]["tools"]
        assert mcp["mcp-no-output-schema"]["tools"] == ["send_email", "mystery"]  # empty outputSchema counts as missing
        assert mcp["mcp-no-output-schema"]["mutating_tools"] == ["send_email"]
        assert sas.MUTATING_RE.match("delete_sender") and not sas.MUTATING_RE.match("list_domains")
        kinds = {(f["kind"], f["id"]) for f in res["findings"] if not f["kind"].startswith("mcp-")}
        assert ("undocumented-route", "POST /v1/secret/{id}") in kinds, kinds
        assert ("undocumented-route", "DELETE /v1/events/{id}") in kinds, kinds
        assert ("spec-without-route", "GET /v1/ghost") in kinds, kinds
        # /health in code matches the spec's /v1/health by suffix; global security covers /v1/events
        assert ("undocumented-route", "GET /health") not in kinds
        ops = {(o["method"], o["path"]): o for o in res["operations"]}
        assert ops[("GET", "/v1/events")]["scopes"] == ["events.read"]
        assert ops[("GET", "/v1/health")]["explicitly_public"] is True


def scan(root: Path, *extra: str) -> tuple[int, dict]:
    import io, contextlib
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(io.StringIO()):
        code = sas.main(["--root", str(root), *extra])
    return code, (json.loads(buf.getvalue()) if buf.getvalue() else {})


def test_wrong_spec_gives_one_finding_not_noise():
    with tempfile.TemporaryDirectory() as d:
        root = Path(d)
        (root / "openapi.json").write_text(json.dumps({"security": [], "paths": {"/legacy/a": {"get": {}}}}))
        (root / "src").mkdir()
        (root / "src/r.ts").write_text("".join(f"app.get('/api/v1/r{i}', h)\n" for i in range(5)))
        _, res = scan(root)
        assert [f["kind"] for f in res["findings"]] == ["spec-code-mismatch"], res["findings"]


def test_routes_without_any_spec_are_flagged():
    with tempfile.TemporaryDirectory() as d:
        root = Path(d)
        (root / "src").mkdir()
        (root / "src/r.ts").write_text("app.get('/api/v1/a', h)\n")
        _, res = scan(root)
        assert [f["kind"] for f in res["findings"]] == ["spec-missing"], res["findings"]


def test_empty_security_alternative_is_public_and_scoped_no_spec_gives_one_finding():
    with tempfile.TemporaryDirectory() as d:
        root = Path(d)
        (root / "openapi.json").write_text(json.dumps({"paths": {"/api/v1/x": {"get": {"security": [{}, {"k": []}]}}}}))
        _, res = scan(root)
        assert res["operations"][0]["explicitly_public"] is True
    with tempfile.TemporaryDirectory() as d:
        root = Path(d)
        (root / "src").mkdir()
        (root / "src/r.ts").write_text("app.get('/api/v1/a', h)\n")
        _, res = scan(root, "--prefix", "/api/v1")
        assert [f["kind"] for f in res["findings"]] == ["spec-missing"], res["findings"]


def test_prefix_scopes_out_internal_routes():
    with tempfile.TemporaryDirectory() as d:
        root = Path(d)
        (root / "openapi.json").write_text(json.dumps({"security": [{"k": []}], "paths": {"/api/v1/a": {"get": {}}}}))
        (root / "src").mkdir()
        (root / "src/r.ts").write_text("app.get('/api/v1/a', h)\napp.get('/api/staff/x', h)\napp.get('/api/v1/b', h)\n")
        _, res = scan(root)
        assert {f["id"] for f in res["findings"]} == {"GET /api/staff/x", "GET /api/v1/b"}
        _, res = scan(root, "--prefix", "/api/v1")
        assert {f["id"] for f in res["findings"]} == {"GET /api/v1/b"}, res["findings"]


def test_directory_spec_is_a_clear_error_and_remote_url_refused():
    with tempfile.TemporaryDirectory() as d:
        root = Path(d)
        (root / "spec").mkdir()
        assert scan(root, "--openapi", str(root / "spec"))[0] == 1
        assert scan(root, "--openapi", "https://api.example.com/openapi.json")[0] == 1


def test_test_named_dir_is_scanned_nested_checkout_skipped_dupes_and_options_dropped():
    with tempfile.TemporaryDirectory() as d:
        root = Path(d)
        (root / "openapi.json").write_text(json.dumps({"security": [], "paths": {"/api/v1/x/test": {"post": {}}}}))
        (root / "app/api/v1/x/test").mkdir(parents=True)
        (root / "app/api/v1/x/test/route.ts").write_text("export async function POST() {}\nexport async function OPTIONS() {}\n")
        (root / "src").mkdir()
        (root / "src/a.test.ts").write_text("app.get('/api/v1/from-test-file', h)\n")
        (root / "src/mcp.ts").write_text("app.post('/api/v1/mcp', h)\n")
        stale = root / ".claude/worktrees/old"
        (stale / "app/api/v1/x/test").mkdir(parents=True)
        (stale / ".git").write_text("gitdir: elsewhere")
        (stale / "app/api/v1/x/test/route.ts").write_text("export async function POST() {}\n")
        (stale / "app/api/v1/marketing").mkdir()
        (stale / "app/api/v1/marketing/route.ts").write_text("export async function GET() {}\n")
        _, res = scan(root)
        assert res["skipped_nested_repos"] == [".claude/worktrees/old"]
        assert [(r["method"], r["path"]) for r in res["code_routes"] if "x/test" in r["path"]] == [("POST", "/api/v1/x/test")]
        assert not any("from-test-file" in r["path"] or "marketing" in r["path"] for r in res["code_routes"])
        assert {f["id"] for f in res["findings"]} == {"POST /api/v1/mcp"}, res["findings"]
        _, res = scan(root, "--exclude", "/api/v1/mcp")
        assert res["findings"] == [], res["findings"]


def test_fastify_typed_shorthand_and_route_object_are_scanned():
    with tempfile.TemporaryDirectory() as d:
        root = Path(d)
        (root / "src").mkdir()
        (root / "src/plugin.ts").write_text(
            "export default async (app) => {\n"
            "  app.get<{ Params: { id: string } }>('/items/:id', h)\n"
            "  app.post<{\n    Body: { name: string }\n    Reply: { ok: boolean }\n  }>('/items', h)\n"
            "  app.route({ method: 'PUT', url: '/items/:id', schema: { url: '/not-a-route', method: 'GET' }, handler })\n"
            "  app.route<{ Body: B }>({ url: '/multi', method: ['GET', 'DELETE'], handler })\n"
            "}\n")
        got = {(r["method"], r["path"]) for r in sas.scan_code(root, [])}
        assert got == {("GET", "/items/{id}"), ("POST", "/items"), ("PUT", "/items/{id}"),
                       ("GET", "/multi"), ("DELETE", "/multi")}, got


def test_fastify_scanner_ignores_fakes_and_keeps_real_routes():
    def routes(src):
        return sorted(sas.js_routes(src))

    # spaced and typed shorthand, HEAD like the route-object form
    assert routes("app.get<{ Params: P; Reply: R }>('/typed', h)\napp.get<P> ('/spaced', h)\napp.head<P>('/head', h)") \
        == [("get", "/spaced"), ("get", "/typed"), ("head", "/head")]
    # a comparison or JSX text is not a generic call
    assert routes("x = app.get < limit; y = a > ('/ghost')\n<div>{app.get < limit}<span>('/jsx')</span></div>") == []
    # commented-out keys, "}" inside strings and a long object before the keys must not fake or hide the route
    assert routes("app.route({ /* method: 'POST', url: '/decoy' */ method: 'GET', url: '/real', handler })") \
        == [("GET", "/real")]
    assert routes("app.route({ handler: () => '}', method: 'GET', url: '/after-brace' })") == [("GET", "/after-brace")]
    assert routes("app.route({ config: { note: '" + "x" * 5000 + "' }, method: 'GET', url: '/late' })") == [("GET", "/late")]
    assert routes("app.route({ method: ['GET', /* 'POST', */ 'PUT'], url: '/arr' })") == [("GET", "/arr"), ("PUT", "/arr")]
    # an interpolated or computed URL is unknown, so no route is invented
    assert routes("app.route({ method: 'GET', url: `/v1/${name}` })\napp.route({ method: 'GET', url: base + '/x' })") == []
    assert routes("app.get(`/v1/${name}`, h)\napp.get('/a' + b, h)") == []
    # round 2: arithmetic comparison, computed method arrays, spreads, regex literals, nested templates, `as const`
    assert routes("const x = app.get < limit + 1 > ('/ghost');") == []
    assert routes("fastify.route({ method: ['GET'].map(() => 'POST'), url: '/real', handler })") == []
    assert routes("fastify.route({ method: 'GET', url: '/real', ...overrides })") == []
    assert routes("const quote = /'/; router.get('/real', h);") == [("get", "/real")]
    assert routes("const c = /[/*]/;\nrouter.get('/a', h);\nconst d = 1; /* x */ router.get('/b', h)") \
        == [("get", "/a"), ("get", "/b")]
    assert routes("const t = `a ${`b ${c} app.get('/ghost', h)`}`; app.get('/real', h)") == [("get", "/real")]
    assert routes("router.get('/asserted' as const, h)") == [("get", "/asserted")]
    assert routes("app.get<{ Body: { " + "".join(f"p{i}: string; " for i in range(110)) + "} }>('/big', h)") \
        == [("get", "/big")]
    assert routes("const a = b / c; app.get('/div', h); const e = f / g") == [("get", "/div")]


def test_param_names_next_groups_non_dict_spec_and_client_calls():
    assert sas.normalize("(api)/v1/users/[id]/@modal") == "/v1/users/{id}"
    assert sas.same_route("/v1/users/{userId}", "/v1/users/{id}")
    assert sas.local_host("127.0.0.1") and not sas.local_host("169.254.169.254")
    with tempfile.TemporaryDirectory() as d:
        root = Path(d)
        (root / "openapi.json").write_text("[]")
        assert scan(root)[0] == 1
        (root / "openapi.json").write_text(json.dumps({"security": [], "paths": {"/u": {"get": {}}}}))
        (root / "src").mkdir()
        (root / "src/c.ts").write_text("const r = await api.get('/u2')\napp.get('/u', h)\n")
        assert scan(root)[1]["findings"] == []


def test_exclude_of_only_spec_operation_still_reports_other_code_routes():
    with tempfile.TemporaryDirectory() as d:
        root = Path(d)
        (root / "openapi.json").write_text(json.dumps({"security": [], "paths": {"/api/v1/mcp": {"post": {}}}}))
        (root / "src").mkdir()
        (root / "src/r.ts").write_text("app.get('/api/v1/other', h)\n")
        _, res = scan(root, "--exclude", "/api/v1/mcp")
        assert [f["kind"] for f in res["findings"]] == ["undocumented-route"], res["findings"]


def test_exclude_also_drops_mount_prefixed_code_route_of_excluded_spec_op():
    with tempfile.TemporaryDirectory() as d:
        root = Path(d)
        (root / "openapi.json").write_text(json.dumps({"security": [], "paths": {"/api/v1/mcp": {"post": {}}, "/api/v1/ok": {"get": {}}}}))
        (root / "src").mkdir()
        (root / "src/r.ts").write_text("app.post('/mcp', h)\napp.get('/api/v1/ok', h)\n")
        _, res = scan(root, "--exclude", "/api/v1/mcp")
        assert res["findings"] == [], res["findings"]


def test_exclude_drops_mounted_code_route_when_the_spec_omits_it():
    with tempfile.TemporaryDirectory() as d:
        root = Path(d)
        (root / "openapi.json").write_text(json.dumps({"security": [], "paths": {"/api/v1/ok": {"get": {}}}}))
        (root / "src").mkdir()
        (root / "src/r.ts").write_text("app.post('/mcp', h)\napp.get('/api/v1/ok', h)\n")
        _, res = scan(root, "--exclude", "/api/v1/mcp")
        assert res["findings"] == [], res["findings"]


def test_exclude_keeps_code_route_that_a_kept_spec_op_documents():
    with tempfile.TemporaryDirectory() as d:
        root = Path(d)
        (root / "openapi.json").write_text(json.dumps({"security": [], "paths": {"/api/v1/admin/users": {"get": {}}, "/users": {"get": {}}, "/ok": {"get": {}}}}))
        (root / "src").mkdir()
        (root / "src/r.ts").write_text("app.get('/users', h)\napp.get('/ok', h)\n")
        _, res = scan(root, "--exclude", "/api/v1/admin")
        assert res["findings"] == [], res["findings"]


def test_exclude_matches_by_method_so_other_methods_stay_undocumented():
    with tempfile.TemporaryDirectory() as d:
        root = Path(d)
        (root / "openapi.json").write_text(json.dumps({"security": [], "paths": {"/api/v1/admin/users": {"get": {}}, "/ok": {"get": {}}}}))
        (root / "src").mkdir()
        (root / "src/r.ts").write_text("app.post('/users', h)\napp.get('/ok', h)\n")
        _, res = scan(root, "--exclude", "/api/v1/admin")
        assert [(f["kind"], f["id"]) for f in res["findings"]] == [("undocumented-route", "POST /users")], res["findings"]


def test_exclude_keeps_bare_param_route_and_rejects_empty_prefix():
    with tempfile.TemporaryDirectory() as d:
        root = Path(d)
        (root / "openapi.json").write_text(json.dumps({"security": [], "paths": {"/api/v1/admin/{id}": {"get": {}}, "/ok": {"get": {}}}}))
        (root / "src").mkdir()
        (root / "src/r.ts").write_text("app.get('/{id}', h)\napp.get('/ok', h)\n")
        _, res = scan(root, "--exclude", "/api/v1/admin")
        assert [(f["kind"], f["id"]) for f in res["findings"]] == [("undocumented-route", "GET /{id}")], res["findings"]
        try:
            scan(root, "--exclude", "/")
        except SystemExit as e:
            assert e.code == 2
        else:
            raise AssertionError("--exclude / must be rejected")


def test_exclude_silences_spec_without_route_for_that_path():
    with tempfile.TemporaryDirectory() as d:
        root = Path(d)
        (root / "openapi.json").write_text(json.dumps({"security": [], "paths": {"/api/v1/a": {"get": {}}, "/api/v1/openapi.json": {"get": {}}}}))
        (root / "src").mkdir()
        (root / "src/r.ts").write_text("app.get('/api/v1/a', h)\n")
        _, res = scan(root)
        assert [f["id"] for f in res["findings"]] == ["GET /api/v1/openapi.json"], res["findings"]
        _, res = scan(root, "--exclude", "/api/v1/openapi.json")
        assert res["findings"] == [], res["findings"]


def test_exclude_drops_security_finding_and_never_suffix_matches_short_paths():
    with tempfile.TemporaryDirectory() as d:
        root = Path(d)
        (root / "openapi.json").write_text(json.dumps({"paths": {"/api/v1/mcp": {"post": {}}, "/users": {"get": {}}, "/{id}": {"get": {}}}}))
        (root / "src").mkdir()
        _, res = scan(root, "--exclude", "/api/v1/mcp", "--exclude", "/api/v1/admin/users", "--exclude", "/api/v1/users/{id}")
        assert {f["id"] for f in res["findings"]} == {"GET /users", "GET /{id}"}, res["findings"]


def test_exclude_of_a_mount_prefix_keeps_route_a_kept_spec_op_documents():
    with tempfile.TemporaryDirectory() as d:
        root = Path(d)
        (root / "openapi.json").write_text(json.dumps({"security": [], "paths": {"/users": {"get": {}}, "/a": {"get": {}}}}))
        (root / "src").mkdir()
        (root / "src/r.ts").write_text("app.get('/users', h)\napp.get('/a', h)\n")
        _, res = scan(root, "--exclude", "/api/v1/admin/users")
        assert res["findings"] == [], res["findings"]  # the kept GET /users documents the mounted route; not a spec-without-route


if __name__ == "__main__":
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    for t in tests:
        t()
    print(f"ok — {len(tests)} tests passed")
