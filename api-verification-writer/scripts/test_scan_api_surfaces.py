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


def test_prefix_covering_no_spec_operation_gives_a_spec_code_mismatch_not_per_route_noise():
    with tempfile.TemporaryDirectory() as d:
        root = Path(d)
        (root / "openapi.json").write_text(json.dumps({"security": [], "paths": {"/legacy/a": {"get": {}}}}))
        (root / "src").mkdir()
        (root / "src/r.ts").write_text("".join(f"app.get('/api/v1/r{i}', h)\n" for i in range(3)))
        _, res = scan(root, "--prefix", "/api/v1")  # same two findings as origin/main: no per-route undocumented-route noise
        assert [f["kind"] for f in res["findings"]] == ["spec-code-mismatch", "spec-missing"], res["findings"]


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


def test_plain_shorthand_survives_text_the_lexer_misreads():
    for src in ("const r = 10 / 2; app.get('/a', h) // x/\n",
                "const x = n++ / 2; app.get('/a', h); y = 1/1\n",
                "if (a) /[/*]/.test(s); app.get('/a', h) /* z */\n"):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root / "r.ts").write_text(src)
            got = {(r["method"], r["path"]) for r in sas.scan_code(root, [])}
            assert got == {("GET", "/a")}, (src, got)


def test_unreadable_route_calls_are_reported_and_fail_the_run():
    cases = [
        'const r = 10 / 2; app.get<P>("/typed", h)',
        'const r = 10 / 2; app.route({ method: "GET", url: "/typed" })',
        'const r = 10 / 2; app.head<P>("/typed", h)',
        'if (a) /[/*]/.test(s);\napp.get<P>("/typed", h)\n/* c */',
        'const x = <div>hi</div>; app.get<P>("/typed", h)',
        "app.route({ method: 'GET', url: '/x', ...overrides })",
        "app.route({ method: ['GET'].map(f), url: '/x' })",
        "app.route({ method: 'GET', url: `/v1/${name}` })",
        "app.route({ method: 'GET', path: '/x' })",
        "app.route({ method: 'GET', url: base + '/x' })",
        "app.route({ method, url })",
        "app.get(`/v1/${name}`, h)",
        "app.get('/a' + b, h)",
        "app.get(PATHS.users, h)",
        "router.route('/x').get(h)",
        "app.get<G<T = any>>('/x', h)",
        "app.route({ method: 'GET', url: '/x', url })",
        "app.route({ method: 'GET', url: '/x', method })",
        "app.route({ method: 'GET', url: '/x', [key]: v })",
        "app.route({ method: 'GET', url: '/x', url: base })",
        "app.route({ method: 'GET', url: '/x', method: verb })",
        "app.route({ method: 'GET', url: '/x', get url() { return u } })",
        "app.route({..",
        "app.post(path, h, 'https://docs/#api-scan-ignore')",
        "app.get(name, '// api-scan-ignore')",
        "app.get(name) // api-scan-ignore-next-line",
        "app.get(name) // do NOT api-scan-ignore this",
        "// api-scan-ignore\napp.get(name)",
        "app.get(name, 'api-scan-ignore')",
    ]
    for src in cases:
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root / "r.ts").write_text(src + "\n")
            code, res = scan(root, "--fail-on-findings")  # no spec, often no route either
            found = [f for f in res["findings"] if f["kind"] == "unparsed-route-call"]
            assert code == 2 and len(found) == 1 and found[0]["file"] == "r.ts", (src, code, res["findings"])


def test_readable_route_calls_are_not_reported():
    for src in (
        "app.get('/a', h)",
        "app.get<{ Params: P; Reply: R }>('/a', h)",
        "app.route<{ Params: P; Reply: R }>({ method: 'GET', url: '/a', handler })",
        "app.route({schema: {description: 'a } character'}, method: 'GET', url: '/a', handler})",
        "app.route({ method: 'GET' as const, url: '/a' as const, handler })",
        "app.route({ method: ['GET'] as const, url: '/a' satisfies string })",
        "app.get('/a' satisfies string, h)",
        "const r = 10 / 2; app.get('/a', h) // x/",
    ):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root / "r.ts").write_text(src + "\n")
            findings: list = []
            got = {(r["method"], r["path"]) for r in sas.scan_code(root, [], findings)}
            assert got == {("GET", "/a")} and findings == [], (src, got, findings)


def test_api_scan_ignore_comment_acknowledges_only_its_own_line():
    src = ("app.route('/api', sub) // api-scan-ignore: sub-app mount\n"
           "app.get(name) /* api-scan-ignore */\n"
           "// app.get<P>('/old', h) // api-scan-ignore\n"
           "app.route({ // api-scan-ignore\n  method: 'GET', url: base,\n})\n"
           "app.get('/b', h) // api-scan-ignore\n"
           "// app.get('/dead', h) // api-scan-ignore\n"
           "app.get('/a/' + id, h) /* api-scan-ignore */\n"
           "app.get('/a', h)\n")
    with tempfile.TemporaryDirectory() as d:
        root = Path(d)
        (root / "r.ts").write_text(src)
        findings: list = []
        got = {(r["method"], r["path"]) for r in sas.scan_code(root, [], findings)}
        assert got == {("GET", "/a")} and findings == [], (got, findings)


def test_partial_url_is_not_inventoried_and_truncated_files_do_not_crash():
    for src in ("app.get('/a/' + id, h)", "app.get(`/a/${id}`, h)"):
        findings: list = []
        assert sas.express_routes(src, findings, "r.ts") == [] and len(findings) == 1, (src, findings)
    sample = "app.route<{ P: Q }>({ ...o, method: ['GET'], get url() {}, url: `/x` }) // api-scan-ignore\n/a[/]/"
    for end in range(len(sample) + 1):
        sas.express_routes(sample[:end], [], "r.ts")
        sas.express_routes(sample[:end].replace("...o, ", ""), [], "r.ts")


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


def test_next_route_reexporting_its_handlers_counts_as_a_route():
    with tempfile.TemporaryDirectory() as d:
        root = Path(d)
        for rel, body in {
            "src/app/v1/x/route.ts": 'export { GET, POST } from "@/app/api/v1/x/route";\n',
            "src/app/v1/y/route.ts": 'export { handler as DELETE, helper, PUT as PATCH } from "./h";\n',
            "src/app/v1/c/route.ts": 'export { GET, // note\n  /* x */ POST } from "./h";\n// export { DELETE } from "./h";\n',
            "src/app/v1/d/route.ts": '// export function POST() {}\nexport { GET } from "./h";\n',
            "src/app/v1/m/route.ts": 'export {\n  handler as\n  DELETE } from "./h";\n',
            "src/app/v1/z/route.ts": 'export * from "./h";\nexport { lower as get } from "./h";\n',
        }.items():
            (root / rel).parent.mkdir(parents=True)
            (root / rel).write_text(body)
        got = {(r["method"], r["path"]) for r in sas.scan_code(root, [])}
        # the name after `as` is what the file exports; `export *` and non-method names are not routes
        assert got == {("GET", "/v1/x"), ("POST", "/v1/x"), ("DELETE", "/v1/y"), ("PATCH", "/v1/y"), ("GET", "/v1/c"), ("POST", "/v1/c"), ("GET", "/v1/d"), ("DELETE", "/v1/m")}, got


def test_next_route_text_in_strings_and_local_export_lists():
    with tempfile.TemporaryDirectory() as d:
        root = Path(d)
        for rel, body in {
            # code-looking text inside a string or template literal is not a route
            "src/app/v1/s/route.ts": 'const s = "export { DELETE } from \\"./h\\"";\nconst t = `export async function POST() {}`;\n',
            # an import followed by a local export list (no `from`) is a route
            "src/app/v1/l/route.ts": 'import { GET, POST } from "./h";\nexport { GET, POST };\n',
            # a type-only specifier is not a value export, and neither is an `export type {}` list
            "src/app/v1/t/route.ts": 'export { type Foo as POST, GET } from "./h";\nexport type { DELETE } from "./h";\n',
            # a comment between `from` and the module path does not hide the route
            "src/app/v1/c/route.ts": 'export { GET } from /* c */ "./h";\n',
            # a `//` inside a string does not hide a re-export on the next line
            "src/app/v1/u/route.ts": 'const u = "http://x";\nexport { PUT } from "./h";\n',
            # quotes inside regex literals do not swallow the handler that follows
            "src/app/v1/r/route.ts": 'const a = raw.replace(/"/g, "");\nconst b = raw.replace(/\'/g, "").replace(/["\']/g, "");\nexport async function POST() {}\n',
            # a string export name and `export let` are routes
            "src/app/v1/q/route.ts": 'export { h as "DELETE" } from "./h";\nexport let PATCH = h;\n',
        }.items():
            (root / rel).parent.mkdir(parents=True)
            (root / rel).write_text(body)
        got = {(r["method"], r["path"]) for r in sas.scan_code(root, [])}
        assert got == {("GET", "/v1/l"), ("POST", "/v1/l"), ("GET", "/v1/t"), ("GET", "/v1/c"), ("PUT", "/v1/u"), ("POST", "/v1/r"), ("DELETE", "/v1/q"), ("PATCH", "/v1/q")}, got


def test_next_export_list_comments_bom_and_unicode_space():
    # a `}` inside a comment in the list body does not end the list
    assert sas.next_methods('export {\n  GET, // GET /v1/mail/{id}\n  POST\n} from "./h";\n') == ["GET", "POST"]
    assert sas.next_methods('export { GET, /* maps {id} */ POST } from "./h";\n') == ["GET", "POST"]
    assert sas.next_methods('export { GET, h as PUT /* a / b */ } from "./h";\n') == ["GET", "PUT"]
    # a lone `}` still closes the list, so a later export is not swallowed
    assert sas.next_methods('export { GET };\nexport { POST };\n') == ["GET", "POST"]
    # form feed and no-break space before `export` still match, as on main
    assert sas.next_methods("\fexport async function GET() {}\n\u00a0export async function POST() {}\n") == ["GET", "POST"]
    # a UTF-8 BOM does not hide the first handler
    with tempfile.TemporaryDirectory() as d:
        root = Path(d)
        f = root / "src/app/v1/b/route.ts"
        f.parent.mkdir(parents=True)
        f.write_bytes(b"\xef\xbb\xbfexport async function GET() {}\nexport async function POST() {}\n")
        got = {(r["method"], r["path"]) for r in sas.scan_code(root, [])}
        assert got == {("GET", "/v1/b"), ("POST", "/v1/b")}, got


def test_next_export_after_tokens_on_same_line_and_type_specifiers():
    nm = sas.next_methods
    assert nm("export async function GET() {} export async function POST() {}\n") == ["GET", "POST"]
    assert nm('"use strict"; export async function POST() {}\n') == ["POST"]
    assert nm('/* c */ export { GET } from "./h";\n') == ["GET"]
    assert nm("export { GET }; export { POST };\n") == ["GET", "POST"]
    # still not routes: `export` after other code, or in a line comment
    assert nm("const a = 1 export function GET() {}\n") == []
    assert nm("// export function GET() {}\n") == []
    # `type` is a legal value name; only a type modifier makes a specifier type-only
    assert nm('export { type as GET } from "./h";\n') == ["GET"]
    assert nm("export { type GET };\n") == []
    assert nm("export { type Foo as GET };\n") == []
    assert nm("export { type as as GET };\n") == []
    assert nm("export { type GET, POST };\n") == ["POST"]
    assert nm("export { type };\n") == []
    assert nm("export { type, GET };\n") == ["GET"]


def test_next_export_scan_is_linear_and_pins_known_limits():
    import time
    nm = sas.next_methods
    # unclosed comment or list: must end the scan, not rescan per later `export {`
    for text in ("export { GET, /* " + "a " * 200000, "export { /* x\n" * 20000, "export { GET,\n" * 20000,
                 "export { GET // " + "a" * 200000):
        t0 = time.monotonic()
        nm(text)
        assert time.monotonic() - t0 < 2, f"slow on {text[:20]!r}"
    assert nm("export { GET, /* never closed\nexport { POST };\n") == []
    assert nm("export {" + "/*" * 50 + "\n") == []
    # one huge line, many same-line exports: linear, not quadratic
    for text in ("export { GET }; " * 16000, "export async function GET() {}; " * 10000):
        t0 = time.monotonic()
        got = nm(text)
        assert time.monotonic() - t0 < 2, f"slow on {text[:20]!r}"
        assert got and set(got) == {"GET"}
    # KNOWN LIMITS (see the shortcut comment): a same-line `export` inside a string, template literal,
    # regex literal or `//` comment invents a route. A false positive is the safe direction; a dropped real route is not.
    assert nm('const s = "x; export function GET() {}";\n') == ["GET"]
    assert nm("const s = 'a } export { POST }';\n") == ["POST"]
    assert nm('const s = `x; export async function PUT() {}`;\n') == ["PUT"]
    assert nm('const s = "x */ export function PUT() {}";\n') == ["PUT"]
    assert nm("const r = /; export function GET()/;\n") == ["GET"]
    assert nm("const x = 1; // note; export function GET() {}\n") == ["GET"]
    # real routes are never dropped by quotes earlier on the line
    assert nm('const s = "a"; export async function GET() {}\n') == ["GET"]
    assert nm('const s = "a\\"b"; export async function POST() {}\n') == ["POST"]
    assert nm("/* don't */ export { DELETE };\n") == ["DELETE"]
    assert nm('const s = "don\'t"; export async function GET() {}\n') == ["GET"]
    assert nm("const t = `a${x + \"'\"}c`; export async function PUT() {}\n") == ["PUT"]
    assert nm('"use strict";const s="don\'t";export async function GET(){}\n') == ["GET"]


def test_same_file_const_path_is_resolved_and_unsafe_ones_are_reported():
    def run(src):
        findings: list[dict] = []
        return sas.express_routes(src, findings, "a.ts"), [f["kind"] for f in findings]

    ok = "const H = '/v1/x/healthz';\napp.get(H, async () => 1);\napp.route({ method: 'GET', url: H, handler })\n"
    assert run(ok) == ([("get", "/v1/x/healthz"), ("GET", "/v1/x/healthz")], [])
    assert run("const H = '/a' as const;\napp.get(H, h)\n") == ([("get", "/a")], [])
    # shadowed twice, extended by an operator, or declared elsewhere: never guess a path
    assert run("const H = '/a';\nfunction f() { const H = '/b'; }\napp.get(H, h)\n") == ([], ["unparsed-route-call"])
    assert run("const H = '/a' + id;\napp.get(H, h)\n") == ([], ["unparsed-route-call"])
    assert run("import { H } from './p';\napp.get(H, h)\n") == ([], ["unparsed-route-call"])
    # a parameter, let, var or destructured name can shadow the constant at the call: no route, a finding
    assert run("const P = '/a';\nfunction f(P) { app.get(P, h) }\n") == ([], ["unparsed-route-call"])
    assert run("const P = '/a';\nconst g = (P) => { app.get(P, h) }\n") == ([], ["unparsed-route-call"])
    assert run("const P = '/a';\nlet Q = 1;\nfunction f() { var P = x; app.get(P, h) }\n") == ([], ["unparsed-route-call"])
    assert run("const P = '/a';\nfunction f(o) { const { P } = o; app.get(P, h) }\n") == ([], ["unparsed-route-call"])
    # a settings read is not a route: the constant must be a path
    assert run("const K = 'userId';\nrouter.get(K)\n") == ([], ["unparsed-route-call"])
    # an unrelated parameter elsewhere does not hide a top-level constant
    assert run("const P = '/a';\nconst f = (x) => x;\napp.get(P, h)\n") == ([("get", "/a")], [])
    # every occurrence must be the declaration or a route use: typed, template, call, let, loop, second declarator, EOF
    assert run("const P = '/a';\nfunction f(P) { app.get(P, h) }\n") == ([], ["unparsed-route-call"])
    assert run("const P: string = '/a';\napp.get(P, h)\n") == ([], ["unparsed-route-call"])
    assert run("const P = '/a';\nconst Q = 1, P2 = 2;\nfor (const x of y) { foo(P); }\napp.get(P, h)\n") == ([], ["unparsed-route-call"])
    assert run("const P = '/a' as string + id;\napp.get(P, h)\n") == ([], ["unparsed-route-call"])
    assert run("app.get(P, h)\nconst P = '/a'") == ([("get", "/a")], [])
    # a cast does not end the value when an operator follows it: the literal is only part of the path
    assert run("const P = '/a';\napp.route({ method: 'GET', url: P as string + id })\n") == ([], ["unparsed-route-call"])
    assert run("app.get('/a' as string + id, h)\n") == ([], ["unparsed-route-call"])
    assert run("app.route({ method: 'GET', url: '/a' as string + id })\n") == ([], ["unparsed-route-call"])
    assert run("app.route({ method: 'GET', url: '/a' satisfies string + id })\n") == ([], ["unparsed-route-call"])
    # a lexer misread cannot hide a second binding: the name is counted in the raw text
    assert run("const P = '/a';\nif (x) /`/.test(s);\nfunction reg(P) {\n // `\n app.get(P, h) }\n") == ([], ["unparsed-route-call"])
    # a const in a for header is scoped to the loop, not top level
    assert run("for (const P = '/a'; x;) {}\napp.get(P, h)\n") == ([], ["unparsed-route-call"])
    # a mention in a template or comment drops the name (safe direction)
    assert run("const P = '/a';\nlog(`${P}`);\napp.get(P, h)\n") == ([], ["unparsed-route-call"])
    # an ignored call still uses the name: the other route resolves and the ignored line yields nothing
    assert run("const P = '/a';\napp.get(P, h) // api-scan-ignore\napp.post(P, h)\n") == ([("post", "/a")], [])
    assert run("const P = '/a';\napp.get<{ Params: X }>(P, h)\n") == ([("get", "/a")], [])
    # a shape the neighbouring tokens look like a route use but is a binding: url rename, method-named function or class member
    for src in (
        "function f(req) { const { url: P } = req; app.get(P, h) }",
        "const f = ({ url: P }) => { app.get(P, h) }",
        "for (const { url: P } of list) { app.route({ method: 'GET', url: P, handler: h }) }",
        "function get(P, h) { app.get(P, h) }",
        "class R { delete(P, h) { router.delete(P, h) } }",
        "function f<T>(P, h) { app.get(P, h) }",
        "const f = <T,>(P, h) => { app.get(P, h) }",
    ):
        got = run("const P = '/a';\n" + src + "\n")
        assert got[0] == [] and got[1] == ["unparsed-route-call"], (src, got)
    # two real uses of one constant both resolve
    assert run("const P = '/a';\napp.get(P, h)\napp.post(P, h)\n") == ([("get", "/a"), ("post", "/a")], [])
    # one row per remaining shape: call-result, dynamic template, second declarator, loop var, cross-scope, block scope, EOF
    assert run("const P = mk('/a');\napp.get(P, h)\n") == ([], ["unparsed-route-call"])
    assert run("const P = `/a/${x}`;\napp.get(P, h)\n") == ([], ["unparsed-route-call"])
    assert run("const A = 1, P = '/a';\napp.get(P, h)\n") == ([], ["unparsed-route-call"])
    assert run("const P = '/a';\nfor (const P of xs) { app.get(P, h) }\n") == ([], ["unparsed-route-call"])
    assert run("function f() { const P = '/a'; }\nfunction g() { app.get(P, h) }\n") == ([], ["unparsed-route-call"])
    assert run("{ const P = '/a'; }\napp.get(P, h)\n") == ([], ["unparsed-route-call"])
    assert run("const P = `/a`;\napp.get(P, h)\n") == ([("get", "/a")], [])


def _mounted(root: Path, spec_paths: dict, routers: dict[str, str], *extra: str) -> dict:
    """A repo with one file per router (each `router.<verb>('/items')`) plus a spec; returns the scan result."""
    (root / "openapi.json").write_text(json.dumps({"security": [{"k": []}], "paths": spec_paths}))
    (root / "src").mkdir(exist_ok=True)
    for name, body in routers.items():
        (root / "src" / name).write_text(body)
    (root / "src/app.ts").write_text("app.use('/v1/hello/a', a)\napp.use('/v1/hello/b', b)\n")
    return scan(root, *extra)[1]


def test_two_routers_sharing_a_relative_path_are_both_inventoried_and_the_undocumented_mount_is_drift():
    both = {"a.ts": "router.get('/items', h)\n", "b.ts": "router.get('/items', h)\n"}
    with tempfile.TemporaryDirectory() as d:
        res = _mounted(Path(d), {"/v1/hello/a/items": {"get": {}}}, both)
        assert sorted(r["file"] for r in res["code_routes"]) == ["src/a.ts", "src/b.ts"], res["code_routes"]
        # one grouped finding naming every router that shares the path: the scan cannot tell which mount is undocumented
        assert [(f["kind"], f["id"], f["files"]) for f in res["findings"]] == [("undocumented-route", "GET /items", ["src/a.ts", "src/b.ts"])]
        assert "api-scan-ignore" in res["findings"][0]["detail"] and "--exclude" not in res["findings"][0]["detail"]
    with tempfile.TemporaryDirectory() as d:  # fully documented pair is clean, whichever order the spec lists it
        for paths in ({"/v1/hello/a/items": {"get": {}}, "/v1/hello/b/items": {"get": {}}},
                      {"/v1/hello/b/items": {"get": {}}, "/v1/hello/a/items": {"get": {}}}):
            assert _mounted(Path(d), paths, both)["findings"] == []
    with tempfile.TemporaryDirectory() as d:  # a third router with nothing documented is still drift
        res = _mounted(Path(d), {"/v1/hello/a/items": {"get": {}}, "/v1/hello/b/items": {"get": {}}},
                       {**both, "c.ts": "router.get('/items', h)\n"})
        assert [(f["kind"], f["files"]) for f in res["findings"]] == [("undocumented-route", ["src/a.ts", "src/b.ts", "src/c.ts"])]
    with tempfile.TemporaryDirectory() as d:  # file order must not decide which router is blamed: swapping the names gives the same finding
        res = _mounted(Path(d), {"/v1/hello/a/items": {"get": {}}}, {"a.ts": "router.get('/items', h)\n", "0.ts": "router.get('/items', h)\n"})
        assert [f["files"] for f in res["findings"]] == [["src/0.ts", "src/a.ts"]]


def test_duplicate_spec_entries_do_not_fill_two_slots():
    """The same endpoint in openapi.json and swagger.json is one operation, so it documents one router, not two."""
    with tempfile.TemporaryDirectory() as d:
        root = Path(d)
        (root / "swagger.json").write_text(json.dumps({"security": [{"k": []}], "paths": {"/v1/hello/a/items": {"get": {}}}}))
        res = _mounted(root, {"/v1/hello/a/items": {"get": {}}}, {"a.ts": "router.get('/items', h)\n", "b.ts": "router.get('/items', h)\n"})
        assert [f["kind"] for f in res["findings"]] == ["undocumented-route"], res["findings"]


def test_exclude_does_not_flag_a_documented_pair_and_next_reexports_are_one_route():
    both = {"a.ts": "router.get('/items', h)\n", "b.ts": "router.get('/items', h)\n"}
    paths = {"/v1/hello/a/items": {"get": {}}, "/v1/hello/b/items": {"get": {}}}
    with tempfile.TemporaryDirectory() as d:  # both mounts documented and one excluded: the excluded one's route leaves, the scan is clean
        res = _mounted(Path(d), paths, both)
        code, out = scan(Path(d), "--exclude", "/v1/hello/b")
        assert code == 0 and out["findings"] == [] and len(out["code_routes"]) == 1, out
    with tempfile.TemporaryDirectory() as d:  # one excluded operation covers one router: a second router ending the same way is still reported
        _mounted(Path(d), {"/v1/hello/b/items": {"get": {}}, "/health": {"get": {}}},
                 {"a.ts": "router.get('/items', h)\n", "z.ts": "router.get('/items', h)\n"})
        code, out = scan(Path(d), "--exclude", "/v1/hello/b", "--fail-on-findings")
        assert code == 2 and len(out["code_routes"]) == 1 and out["findings"], out
    with tempfile.TemporaryDirectory() as d:  # the same with a kept operation that matches: the finding still names every router of the group
        _mounted(Path(d), {"/v1/hello/a/items": {"get": {}}, "/v1/hello/b/items": {"get": {}}},
                 {"a.ts": "router.get('/items', h)\n", "b.ts": "router.get('/items', h)\n", "c.ts": "router.get('/items', h)\n"})
        code, out = scan(Path(d), "--exclude", "/v1/hello/b", "--fail-on-findings")
        # which of the three is the excluded mount is unknowable, so none may be dropped from the report
        assert code == 2 and [sorted(f["files"]) for f in out["findings"]] == [["src/a.ts", "src/b.ts", "src/c.ts"]], out


def test_exclude_pairs_one_router_per_excluded_operation_and_keeps_group_identity():
    three = {n: "router.get('/items', h)\n" for n in ("a.ts", "b.ts", "c.ts")}
    with tempfile.TemporaryDirectory() as d:  # the only operation is excluded: one finding naming all three routers, not two with one id
        _mounted(Path(d), {"/v1/hello/b/items": {"get": {}}}, three)
        code, out = scan(Path(d), "--exclude", "/v1/hello/b", "--fail-on-findings")
        assert code == 2 and [(f["id"], sorted(f["files"])) for f in out["findings"]] == [("GET /items", ["src/a.ts", "src/b.ts", "src/c.ts"])], out
    with tempfile.TemporaryDirectory() as d:  # one router and one excluded operation: the router belongs to it, nothing to report
        _mounted(Path(d), {"/v1/hello/b/items": {"get": {}}}, {"a.ts": "router.get('/items', h)\n"})
        code, out = scan(Path(d), "--exclude", "/v1/hello/b", "--fail-on-findings")
        assert code == 0 and out["findings"] == [], out
    with tempfile.TemporaryDirectory() as d:  # excluding the full operation path pairs one router with it; the other is still reported
        _mounted(Path(d), {"/v1/hello/b/items": {"get": {}}, "/health": {"get": {}}},
                 {"a.ts": "router.get('/items', h)\n", "z.ts": "router.get('/items', h)\n", "h.ts": "app.get('/health', h)\n"})
        code, out = scan(Path(d), "--exclude", "/v1/hello/b/items", "--fail-on-findings")
        assert code == 2 and [(f["kind"], f["id"]) for f in out["findings"]] == [("undocumented-route", "GET /items")] and len(out["code_routes"]) == 2, out
    with tempfile.TemporaryDirectory() as d:  # an exact excluded handler owns its operation: the operation cannot also hide an unrelated router
        _mounted(Path(d), {"/v1/private/items": {"get": {}}, "/health": {"get": {}}},
                 {"p.ts": "app.get('/v1/private/items', h)\n", "r.ts": "router.get('/items', h)\n", "h.ts": "app.get('/health', h)\n"})
        code, out = scan(Path(d), "--exclude", "/v1/private", "--fail-on-findings")
        assert code == 2 and [(f["kind"], f["id"], f["file"]) for f in out["findings"]] == [("undocumented-route", "GET /items", "src/r.ts")], out
    with tempfile.TemporaryDirectory() as d:  # the mismatch heuristic still wins when no route matches a kept operation (it suppresses per-route drift by design, and the scan still fails)
        _mounted(Path(d), {"/v1/private/items": {"get": {}}, "/health": {"get": {}}},
                 {"a.ts": "router.get('/items', h)\n", "b.ts": "router.get('/items', h)\n"})
        code, out = scan(Path(d), "--exclude", "/v1/private", "--fail-on-findings")
        assert code == 2 and [f["kind"] for f in out["findings"]] == ["spec-code-mismatch"], out
    with tempfile.TemporaryDirectory() as d:  # the legacy mount filter still drops a router no operation reaches: /mcp for --exclude /api/v1/mcp
        _mounted(Path(d), {"/ok": {"get": {}}}, {"m.ts": "router.post('/mcp', h)\n", "o.ts": "router.get('/ok', h)\n"})
        code, out = scan(Path(d), "--exclude", "/api/v1/mcp", "--fail-on-findings")
        assert code == 0 and [r["path"] for r in out["code_routes"]] == ["/ok"], out
    src = {"a.ts": "router.get('/items/:slug', h)\n", "b.ts": "router.get('/items/:id', h)\n", "h.ts": "app.get('/health', h)\n"}
    shape = lambda out: [(f["id"], f["files"]) for f in out["findings"]]
    with tempfile.TemporaryDirectory() as d:  # exclusion must not change a group's id or file order
        _mounted(Path(d), {"/v1/private/items/{id}": {"get": {}}, "/health": {"get": {}}}, src)
        excluded_shape = shape(scan(Path(d), "--exclude", "/v1/private/items")[1])
    with tempfile.TemporaryDirectory() as d:
        _mounted(Path(d), {"/health": {"get": {}}}, src)
        plain_shape = shape(scan(Path(d))[1])
    assert excluded_shape == plain_shape and len(plain_shape) == 1 and plain_shape[0][1] == ["src/a.ts", "src/b.ts"], (excluded_shape, plain_shape)


def test_excluded_handlers_reserve_only_their_own_operation_and_finding_order_is_stable():
    health = "app.get('/health', h)\n"
    with tempfile.TemporaryDirectory() as d:  # an excluded-path handler must not take a kept operation's slot
        _mounted(Path(d), {"/legacy/internal/items": {"get": {}}, "/public/internal/items": {"get": {}}, "/health": {"get": {}}},
                 {"i.ts": "router.get('/internal/items', h)\n", "r.ts": "router.get('/items', h)\n", "h.ts": health})
        code, out = scan(Path(d), "--exclude", "/internal", "--exclude", "/legacy", "--fail-on-findings")
        assert code == 0 and out["findings"] == [], out
    with tempfile.TemporaryDirectory() as d:  # an operation owned by its exact handler must not disable a separate exclusion of another router
        _mounted(Path(d), {"/private-a/items": {"get": {}}, "/health": {"get": {}}},
                 {"a.ts": "app.get('/private-a/items', h)\n", "b.ts": "router.get('/items', h)\n", "h.ts": health})
        code, out = scan(Path(d), "--exclude", "/private-a", "--exclude", "/private-b/items", "--fail-on-findings")
        assert code == 0 and out["findings"] == [], out
    with tempfile.TemporaryDirectory() as d:  # the same handler-owned operation, excluded by its full path, does not drop the other router either
        _mounted(Path(d), {"/private-a/items": {"get": {}}, "/health": {"get": {}}},
                 {"a.ts": "app.get('/private-a/items', h)\n", "b.ts": "router.get('/items', h)\n", "h.ts": health})
        code, out = scan(Path(d), "--exclude", "/private-a/items", "--fail-on-findings")
        assert code == 2 and [f["id"] for f in out["findings"]] == ["GET /items"], out
    src = {"a.ts": "router.get('/items', h)\n", "z.ts": "router.get('/items', h)\n", "b.ts": "router.get('/other', h)\n", "h.ts": health}
    spec = {"/private/items": {"get": {}}, "/health": {"get": {}}}
    with tempfile.TemporaryDirectory() as d:  # findings come out in one order however --exclude split the groups
        _mounted(Path(d), spec, src)
        plain = [f["id"] for f in scan(Path(d))[1]["findings"]]
        excluded_order = [f["id"] for f in scan(Path(d), "--exclude", "/private")[1]["findings"]]
        assert plain == excluded_order == ["GET /items", "GET /other"], (plain, excluded_order)


def test_exact_handler_owning_a_full_path_exclusion_keeps_a_second_router_reported_and_prefix_ignores_parameter_names():
    with tempfile.TemporaryDirectory() as d:  # the only spec operation is excluded by its full path and owned by its exact handler
        _mounted(Path(d), {"/private/items": {"get": {}}},
                 {"a.ts": "app.get('/private/items', h)\n", "b.ts": "router.get('/items', h)\n"})
        code, out = scan(Path(d), "--exclude", "/private/items", "--fail-on-findings")
        assert code == 2 and [f["id"] for f in out["findings"]] == ["GET /items"], out
    with tempfile.TemporaryDirectory() as d:  # a repeat of one route under another parameter name must not change which name --prefix sees
        _mounted(Path(d), {"/items/{slug}": {"get": {}}, "/health": {"get": {}}},
                 {"a.ts": "app.get('/items/:id', h)\napp.get('/items/:slug', h)\napp.get('/health', h)\n"})
        code, out = scan(Path(d), "--prefix", "/items/{slug}", "--prefix", "/health", "--fail-on-findings")
        assert code == 0 and out["findings"] == [], out


def test_shared_path_without_an_operation_is_one_finding_and_parameter_names_do_not_split_a_route():
    with tempfile.TemporaryDirectory() as d:  # two routers share /items, no operation ends with it: one finding, not two with one id
        res = _mounted(Path(d), {"/ok": {"get": {}}}, {"a.ts": "router.get('/items', h)\n", "b.ts": "router.get('/items', h)\n",
                                                        "c.ts": "router.get('/ok', h)\n"})
        assert [(f["id"], f["files"]) for f in res["findings"]] == [("GET /items", ["src/a.ts", "src/b.ts"])], res["findings"]
    with tempfile.TemporaryDirectory() as d:  # /items/:id and /items/:slug are one route to the matcher, so one route in the inventory
        res = _mounted(Path(d), {"/v1/items/{id}": {"get": {}}}, {"a.ts": "router.get('/items/:id', h)\nrouter.get('/items/:slug', h)\n"})
        assert res["findings"] == [] and len(res["code_routes"]) == 1, res
    with tempfile.TemporaryDirectory() as d:  # the same Next path from two files (a re-export) is one route, so one operation covers it
        root = Path(d)
        (root / "openapi.json").write_text(json.dumps({"security": [{"k": []}], "paths": {"/api/items": {"get": {}}}}))
        for rel in ("app/api/items/route.ts", "src/app/api/items/route.ts"):
            (root / rel).parent.mkdir(parents=True)
            (root / rel).write_text("export async function GET() {}\n")
        out = scan(root)[1]
        assert out["findings"] == [] and len(out["code_routes"]) == 1, out


def test_match_routes_is_iterative_and_fast_at_scale():
    import time
    n = 2000
    spec = [{"method": "GET", "path": f"/v1/m{i}/items"} for i in range(n)]
    code = [{"method": "GET", "path": "/items", "file": f"f{i}.ts"} for i in range(n)]
    start = time.monotonic()
    documented, _, unresolved = sas.match_routes(spec, code)
    assert len(documented) == n and unresolved == [] and time.monotonic() - start < 5
    documented, _, unresolved = sas.match_routes(spec[:10], code)  # more routers than operations: one unresolved group
    assert len(documented) == 10 and len(unresolved) == 1 and len(unresolved[0][0]) == n


def test_a_thousand_routers_sharing_a_param_path_scan_without_recursion_error():
    n = 1000  # one GET /:id router per resource, each documented as /resourceN/{id}: matching depth must not follow the router count
    with tempfile.TemporaryDirectory() as d:
        _mounted(Path(d), {f"/resource{i}/{{id}}": {"get": {}} for i in range(n)},
                 {f"r{i}.ts": "router.get('/:id', h)\n" for i in range(n)})
        code, out = scan(Path(d), "--fail-on-findings")
        assert code == 0 and out["findings"] == [] and len(out["code_routes"]) == n, (code, out["findings"][:3])


def test_exclude_ignores_parameter_names():
    with tempfile.TemporaryDirectory() as d:  # /private/items/{id} excludes both spellings of the handler, exactly as it documents both
        _mounted(Path(d), {"/private/items/{id}": {"get": {}}, "/health": {"get": {}}},
                 {"a.ts": "app.get('/private/items/:id', h)\n", "b.ts": "app.get('/private/items/:slug', h)\n", "h.ts": "app.get('/health', h)\n"})
        code, out = scan(Path(d), "--exclude", "/private/items/{id}", "--fail-on-findings")
        assert code == 0 and out["findings"] == [], out["findings"]


def test_exclude_scales_linearly_with_the_number_of_excluded_operations():
    import time
    with tempfile.TemporaryDirectory() as d:  # 15000 excluded operations took 7 s when ownership was a list scan per operation
        _mounted(Path(d), {f"/private/r{i}": {"get": {}} for i in range(15000)}, {"h.ts": "app.get('/x', h)\n"})
        start = time.process_time()
        scan(Path(d), "--exclude", "/private", "--no-code-scan")
        assert time.process_time() - start < 3, time.process_time() - start
    n = 6000  # exact handlers owning every excluded operation, plus many routers sharing one path: no router x operation scan
    with tempfile.TemporaryDirectory() as d:
        files = {f"e{i}.ts": f"app.get('/private/items/r{i}', h)\n" for i in range(n)}
        files.update({f"s{i}.ts": "router.get('/items', h)\n" for i in range(n)})
        _mounted(Path(d), {f"/private/items/r{i}": {"get": {}} for i in range(n)}, files)
        start = time.process_time()
        scan(Path(d), "--exclude", "/private/items")
        assert time.process_time() - start < 5, time.process_time() - start


def test_overlapping_exclusions_keep_the_handler_owning_an_operation_by_its_tail():
    with tempfile.TemporaryDirectory() as d:  # /internal/items is excluded by its own path and ends the excluded operation: it owns it
        routers = {"a.ts": "router.get('/internal/items', h)\n", "b.ts": "router.get('/items', h)\n"}
        spec = {"/v1/private/internal/items": {"get": {}}}
        one = _mounted(Path(d), spec, routers, "--exclude", "/v1/private")
        both = _mounted(Path(d), spec, routers, "--exclude", "/v1/private", "--exclude", "/internal")
        for res in (one, both):
            assert [(f["kind"], f["id"]) for f in res["findings"]] == [("undocumented-route", "GET /items")], res["findings"]


def test_a_short_excluded_handler_cannot_take_an_operation_a_longer_router_should_get():
    with tempfile.TemporaryDirectory() as d:  # /private/sub/items ends with the router's /sub/items, not the handler's /items
        res = _mounted(Path(d), {"/private/sub/items": {"get": {}}}, {"r.ts": "router.get('/sub/items', h)\n", "h.ts": "app.get('/items', h)\n"},
                       "--exclude", "/private", "--exclude", "/items")
        assert res["findings"] == [], res["findings"]
    with tempfile.TemporaryDirectory() as d:  # a directly excluded parameter-only handler is no better a match than the router
        res = _mounted(Path(d), {"/private/items/{id}": {"get": {}}}, {"r.ts": "router.get('/items/:id', h)\n", "h.ts": "app.get('/:slug', h)\n"},
                       "--exclude", "/private", "--exclude", "/{slug}")
        assert res["findings"] == [], res["findings"]


def test_one_excluded_operation_does_not_disable_a_separate_mount_exclusion():
    with tempfile.TemporaryDirectory() as d:  # /private-a/items is a spec operation; /private-b/items is excluded by --exclude alone
        res = _mounted(Path(d), {"/private-a/items": {"get": {}}, "/health": {"get": {}}},
                       {"a.ts": "router.get('/items', h)\n", "b.ts": "router.get('/items', h)\n", "h.ts": "app.get('/health', h)\n"},
                       "--exclude", "/private-a", "--exclude", "/private-b/items")
        assert res["findings"] == [], res["findings"]


def test_exclusion_setup_scales_with_many_exclude_flags():
    import time
    n = 4000
    with tempfile.TemporaryDirectory() as d:  # one broad flag, then an exact flag per owned operation
        files = {f"e{i}.ts": f"app.get('/private/items/r{i}', h)\n" for i in range(n)}
        flags = ["--exclude", "/private"] + [a for i in range(n) for a in ("--exclude", f"/private/items/r{i}")]
        start = time.process_time()
        res = _mounted(Path(d), {f"/private/items/r{i}": {"get": {}} for i in range(n)}, files, *flags)
        assert time.process_time() - start < 5, time.process_time() - start
        assert res["findings"] == [], res["findings"]


def test_mixed_exclusion_ownership_and_many_groups_scale_linearly():
    import time
    n = 5000
    with tempfile.TemporaryDirectory() as d:  # half the excluded operations have an exact handler, half do not; many routers share /items
        files = {f"e{i}.ts": f"app.get('/private/items/r{i}', h)\n" for i in range(n)}
        files.update({f"s{i}.ts": "router.get('/items', h)\n" for i in range(n)})
        paths = {f"/private/items/r{i}": {"get": {}} for i in range(n)} | {f"/private/items/u{i}": {"get": {}} for i in range(n)}
        start = time.process_time()
        _mounted(Path(d), paths, files, "--exclude", "/private/items")
        assert time.process_time() - start < 8, time.process_time() - start
    with tempfile.TemporaryDirectory() as d:  # n shared-path groups, each with one router paired to an excluded operation and one left
        files = {f"a{i}.ts": f"router.get('/g{i}/items', h)\n" for i in range(n)}
        files.update({f"b{i}.ts": f"router.get('/g{i}/items', h)\n" for i in range(n)})
        start = time.process_time()
        res = _mounted(Path(d), {f"/private/g{i}/items": {"get": {}} for i in range(n)}, files, "--exclude", "/private")
        assert time.process_time() - start < 8, time.process_time() - start
        assert len(res["findings"]) == n


def test_grouped_finding_names_the_ignore_comment_only_where_the_scanner_reads_it():
    with tempfile.TemporaryDirectory() as d:
        spec = {"/v1/hello/a/items": {"get": {}}}
        js = _mounted(Path(d), spec, {"a.ts": "router.get('/items', h)\n", "b.ts": "router.get('/items', h)\n"})["findings"]
        assert "api-scan-ignore" in js[0]["detail"]
    with tempfile.TemporaryDirectory() as d:
        py = _mounted(Path(d), spec, {"a.py": "@router.get('/items')\ndef a(): ...\n", "b.py": "@router.get('/items')\ndef b(): ...\n"})["findings"]
        assert py[0]["kind"] == "undocumented-route" and "api-scan-ignore" not in py[0]["detail"], py
    with tempfile.TemporaryDirectory() as d:  # a Next handler never reads the comment, so it is not named for a Next + Python group
        root = Path(d)
        (root / "app/api/items").mkdir(parents=True)
        (root / "app/api/items/route.ts").write_text("export async function GET() {}\n")
        nx = _mounted(root, {"/v9/x/api/items": {"get": {}}}, {"b.py": "@router.get('/api/items')\ndef b(): ...\n"})["findings"]
        assert len(nx) == 1 and nx[0]["kind"] == "undocumented-route" and "api-scan-ignore" not in nx[0]["detail"], nx


def test_two_routers_sibling_shapes_of_the_collapse():
    with tempfile.TemporaryDirectory() as d:  # same relative path, different methods: each needs its own operation
        routers = {"a.ts": "router.get('/items', h)\n", "b.ts": "router.post('/items', h)\n"}
        assert _mounted(Path(d), {"/v1/hello/a/items": {"get": {}}, "/v1/hello/b/items": {"post": {}}}, routers)["findings"] == []
        res = _mounted(Path(d), {"/v1/hello/a/items": {"get": {}}}, routers)
        assert [f["id"] for f in res["findings"] if f["kind"] == "undocumented-route"] == ["POST /items"]
    with tempfile.TemporaryDirectory() as d:  # an exact full-path route and a relative one cannot share one operation
        routers = {"a.ts": "router.get('/v1/hello/a/items', h)\n", "b.ts": "router.get('/items', h)\n"}
        res = _mounted(Path(d), {"/v1/hello/a/items": {"get": {}}}, routers)
        assert [(f["kind"], f["file"]) for f in res["findings"]] == [("undocumented-route", "src/b.ts")]
    with tempfile.TemporaryDirectory() as d:  # /x/items and /items routers: each operation takes the longest tail it can, in either spec order
        routers = {"a.ts": "router.get('/x/items', h)\n", "b.ts": "router.get('/items', h)\n"}
        for paths in ({"/v1/x/items": {"get": {}}, "/v1/y/items": {"get": {}}}, {"/v1/y/items": {"get": {}}, "/v1/x/items": {"get": {}}}):
            assert _mounted(Path(d), paths, routers)["findings"] == []
        res = _mounted(Path(d), {"/v1/x/items": {"get": {}}}, routers)  # only one operation: the /items router is the undocumented one
        assert [(f["id"], f["file"]) for f in res["findings"]] == [("GET /items", "src/b.ts")]
    with tempfile.TemporaryDirectory() as d:  # a repeat inside one file is one route, not two
        res = _mounted(Path(d), {"/v1/hello/a/items": {"get": {}}}, {"a.ts": "router.get('/items', h)\nrouter.get('/items', h2)\n"})
        assert res["findings"] == [] and len(res["code_routes"]) == 1


def test_one_router_mounted_twice_is_one_route_and_the_second_mount_is_a_known_blind_spot():
    once = {"a.ts": "router.get('/items', h)\n"}
    with tempfile.TemporaryDirectory() as d:  # both mounts documented: clean
        paths = {"/v1/hello/a/items": {"get": {}}, "/v1/hello/b/items": {"get": {}}}
        assert _mounted(Path(d), paths, once)["findings"] == []
    with tempfile.TemporaryDirectory() as d:
        # shortcut: mounts are not resolved, so a second mount of one router is invisible when only the first
        # is documented; upgrade to resolving app.use prefixes if seen
        res = _mounted(Path(d), {"/v1/hello/a/items": {"get": {}}}, once)
        assert res["findings"] == [] and len(res["code_routes"]) == 1


def test_an_excluded_handler_is_the_last_resort_when_a_documented_router_is_also_reached_by_another_operation():
    spec = {"/private/x/y/items": {"get": {}}, "/public/x/y/items": {"get": {}}}
    routers = {"a.ts": "router.get('/x/y/items', h)\n", "b.ts": "router.get('/items', h)\n"}
    flags = ("--exclude", "/private", "--exclude", "/y")
    with tempfile.TemporaryDirectory() as d:
        assert _mounted(Path(d), spec, routers, *flags)["findings"] == []
    with tempfile.TemporaryDirectory() as d:  # an independently excluded handler at /y/items must not change the verdict
        res = _mounted(Path(d), spec, {**routers, "h.ts": "app.get('/y/items', h)\n"}, *flags)
        assert res["findings"] == [], res["findings"]


def test_exact_exclude_flags_cost_is_linear_without_a_broad_flag_in_front():
    import time
    n = 3000
    with tempfile.TemporaryDirectory() as d:  # every flag is exact and no broad one short-circuits; kept routers also meet every flag
        files = {f"s{i}.ts": f"app.get('/public/s{i}', h)\n" for i in range(n)}
        flags = [a for i in range(n) for a in ("--exclude", f"/private/r{i}")]
        start = time.process_time()
        res = _mounted(Path(d), {f"/private/r{i}": {"get": {}} for i in range(n)}, files, *flags)
        assert time.process_time() - start < 5, time.process_time() - start
        assert len(res["findings"]) == n, len(res["findings"])


if __name__ == "__main__":
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    for t in tests:
        t()
    print(f"ok — {len(tests)} tests passed")
