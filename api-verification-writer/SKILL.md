---
name: api-verification-writer
version: 1.4.3
dependencies:
  skills:
    - name: verification-writer
      min_version: "3.7.6"
      reason: "Shares the docs/verification/ layout, the access: frontmatter contract and build-access-manifest.py. API and MCP docs feed the same access manifest as page docs."
description: Writes verification docs for REST endpoints and MCP tools, one operation per doc, under docs/verification/api/ and docs/verification/mcp/. Inventories surfaces from OpenAPI, an MCP tools/list dump and framework route scans, flags spec/code drift, missing auth declarations and thin MCP tool metadata, and records who may call each operation in access frontmatter. Use when an API route, OpenAPI spec or MCP server changes, when documenting API/MCP behavior for customers or agents, or when the access manifest needs API/MCP entries. Companion to verification-writer (UI) and api-verification (runs the access matrix).
---

# API Verification Writer

UI verification docs describe pages. This skill describes **operations**: REST endpoints and MCP tools. Same layout, same `access:` contract, same manifest, so the docs agents and CI read one source of truth for what is public, internal, admin-only or still a draft.

**Companions:** `verification-writer` (pages, owns the manifest builder) · `api-verification` (executes the access matrix from these docs) · docs agents (consume `docs/verification/access-manifest.json`).

## Workflow

0. **Name the incumbent first.** Look for an existing drift gate (a `check-*spec*`/`openapi` script, a prebuild step, a CI job). If the repo already fails the build on spec/route drift, reuse it and skip the scanner's drift findings; the scanner still adds `no-security-declared` and the MCP checks.
1. **Inventory.** `aec run-script skill:api-verification-writer scan-api-surfaces.py -- --root . --prefix /api/v1` (script flags go after `--`; without it `aec run-script` rejects them as its own options)
   - `--prefix` (repeatable) scopes to the public surface. Without it internal UI, auth-callback and webhook routes show up as "undocumented".
   - Runtime-built spec (TS module, framework route)? Dump it (`curl http://localhost:PORT/api/v1/openapi.json > /tmp/spec.json`) and pass `--openapi /tmp/spec.json`; a local URL also works. A directory path is an error. If the spec is built by a TS module, evaluate it directly (e.g. `tsx -e` calling the builder, with whatever env vars its config module requires set to dummy values); no server needed. If no code route matches any spec operation you get one `spec-code-mismatch` finding: wrong spec or wrong scope, not hundreds of real drifts. Code routes with no spec operations at all give one `spec-missing` finding.
   - `--prefix` matches full paths, so for routers mounted under a prefix in code (`router.get('/users')` at `/api/v1`) omit it or the code routes are filtered out. Receivers other than `app|router|server|fastify` (e.g. `api.get`, an HTTP client) are not treated as routes.
   - `--exclude /api/v1/mcp` (repeatable; give the path as the spec writes it; code routes that omit the mount prefix are also dropped when they suffix-match an excluded operation with the same method and have at least one literal segment) marks routes intentionally absent from the spec (a JSON-RPC MCP transport, internal paths); cover those with the MCP checks instead. OPTIONS routes are ignored. Nested checkouts (a directory with its own `.git`, such as a worktree) are skipped and listed in `skipped_nested_repos`; a repeat of one route inside a file is one entry, but the same (method, path) in two files is two (code paths are router-relative: the scan does not resolve `app.use` mounts, so two routers that both say `/items` are two routes). A code path that omits its mount prefix matches a spec operation by suffix, and an operation documents only one such route (duplicate operations, such as the same endpoint in `openapi.json` and `swagger.json`, count once). When more routers share a router-relative path than the spec has operations ending with it (and at least one does), the scan reports one `undocumented-route` for the group, listing every file in `files`, and does not say which router is the undocumented one: it cannot, because it does not resolve mounts. Document every mount path in the spec, or mark an internal router's route line with `// api-scan-ignore`. Known limits: a spec operation whose full path equals a route's path documents every route with that path, so an app-level `GET /items` and a router-relative `GET /items` mounted elsewhere are both covered by one `/items` operation (they are indistinguishable without mounts); two routers in one file that register the same path count as one route; one router mounted at two prefixes is one route, so a second mount missing from the spec is not seen; `--exclude` drops one suffix-matching router per excluded operation, so a second router that ends the same way is still reported, and an internal router with a router-relative path that no excluded operation or excluded prefix covers needs `// api-scan-ignore`.
   - MCP: add `--mcp-tools tools.json`, a `tools/list` result from a running test server. Cleanest dump: the MCP Inspector CLI (`npx @modelcontextprotocol/inspector --cli <server-url> --method tools/list`; check `--help` for your transport), or `client.listTools()` from the MCP SDK saved as JSON. Without a dump the scan reports 0 tools. For a repo with a code registry, call the registry through the same mapping the server's own `tools/list` handler uses (otherwise the dump can show annotations the live server never sends). Importing server modules may need dummy env vars (a site name, a DB URL that is never connected to; run once, collect every `X is required` error, and set them all rather than fixing one per run); that works only where import has no side effects, so check before suggesting it. A registry dump is unfiltered by scope: a superset of what any one key sees. MCP findings are grouped one per kind with the tool list; `mutating_tools` (delete_*, send_*, create_*, ...) are where a missing annotation matters most.
   - Spec beats code scan; disagreement is a finding, not something to reconcile silently. Session-authed UI routes vs API-key routes are not distinguished; use `--prefix`.
   - JS/TS routes are read from `app|router|server|fastify` shorthand, including typed generics (`app.get<{ Params: P }>('/x', h)`), and from `app.route({ method, url })` objects with literal values. A route path written as a name is followed only when it is a top-level `const NAME = '/path'` in the same file and every other occurrence of NAME is a route path (`app.get(NAME, h)` or `url: NAME`); NAME is counted in the raw text, so a mention in a comment, string or template also counts as another occurrence; an imported, typed (`const P: string`), computed or otherwise reused name (parameter, `let`, destructuring, another call, a `for` header) is reported as `unparsed-route-call`. This is not a parser. A call the scan finds but cannot read in full (computed or interpolated URL, spread or `path` instead of `url`, `router.route('/x').get()` chains, and code its lexer misreads such as division, some regex literals or JSX earlier in the file) is reported as `unparsed-route-call` with file and line, so `--fail-on-findings` exits 2. A commented-out typed call is listed too. A URL that is only partly literal (`'/a/' + id`) is not inventoried. After checking a reported line, acknowledge it with an `// api-scan-ignore` or `/* api-scan-ignore */` comment on the line where the call starts, for example `app.route('/api', sub) // api-scan-ignore: sub-app mount`. The scan then takes nothing from any call on that line, neither route nor finding, so document a real route there by hand; a spec operation for it shows as `spec-without-route`. The same comment removes a commented-out plain call that is still listed as a route. `--prefix` and `--exclude` filter URL paths and do not filter `unparsed-route-call`, so a scoped run can exit 2 because of a file outside the scope. Not seen at all: other receivers or aliases, `app.all(...)`, `app['get'](...)`, `app?.get(...)`, `app.get?.(`, a method chained onto another call, a call with a comment between its parts and a non-literal URL (`app.get /* c */ (name, h)`), and `.cjs`, `.jsx` and `.mts` files. `method: 'ALL'` in a route object is dropped without a finding. Very deeply nested template literals abort the scan with an error.
   - Next route exports are found by line-anchored patterns, not a tokenizer. An `export` that is really text can invent a route: a same-line one inside a string, a regex literal, a `//` comment or a block comment (e.g. `const s = "x; export function GET() {}"`, `/* note; export function GET() {} */`, or `foo; export function GET() {}` on a line inside a block comment), and one at a line start inside a multi-line template literal. The other limit: a comment between the export tokens (`export /*c*/ async function GET() {}`) is missed. An ordinary handler is never dropped, so a false positive is the likelier error. Treat a scanner-only route with no spec entry as a finding to confirm in the file, not as proof.
2. **Triage findings** (see `references/findings-format.md`). `no-security-declared` means someone must say whether the operation is public; do not guess.
3. **Write one doc per operation** following `references/doc-format.md`. Front matter carries `surface`, `method`+`path` or `tool`, `generated_by: api-verification-writer@<version>`, and `access:` including `visibility`.
4. **Regenerate the manifest:** `aec run-script skill:verification-writer build-access-manifest.py -- --root .`; commit it with the docs.
5. **Report** using the findings format, including the Cross-agent feedback section.

## Rules

- `visibility` is declared by a human or an upstream source, never inferred. Absent means `draft`. An operation behind a feature flag that is off in production (`gated_by`) is not customer-facing: declare it `internal` even when the spec lists it with ordinary scopes. The manifest builder flags `public` + `gated_by` as `public-gated-by-flag`. That finding is a hand-off to a human who can read production config: the agent cannot see whether the flag is on, so it leaves the doc as declared and reports the finding rather than deciding.
- Docs may be generated by a script from the spec and tool registry, or written by hand, as long as every behavior claim is sourced from spec, code or a run and anything else is marked unverified.
- Behavior claims (status codes, error shapes, side effects) must be observed in code, spec or a run. Mark anything else `unverified` so docs agents do not publish it.
- Never put tokens, keys or real customer data in a doc. Principals are named, secrets live in env vars.
- Mutating operations (POST/PUT/PATCH/DELETE, destructive MCP tools) are documented with their side effects; running them is `api-verification`'s decision, not this skill's.
- Parity: a capability exposed by both REST and MCP should say so in both docs (`related:`); a gap is a finding.

## Stamp compatibility

`verification-writer`'s version scan accepts `api-verification-writer@x.y.z` stamps and does not report them as malformed.

## Installed directory

AEC prompts for the shared `verification` directory (default `docs/verification`) and whether to install hooks. It creates the directory even if hooks are declined. The choice is stored in `.aec/directories.json` as `{"verification": "docs/verification"}`. Read that setting before writing docs or invoking tools; every `docs/verification` path in this skill is relative to that selected root. Track this configuration with the project so teammates use the same location. Existing projects without this file use `docs/verification`.

<!-- feedback-loop:begin -->
## Feedback

If the `feedback-loop` skill is installed, use it to improve this skill over time:

- When this skill's own instructions cause rework, a wrong default, a missed case or a needless
  pause, log it as it happens: subject `skill:api-verification-writer`, with the phase or section at fault and the
  concrete fix to these instructions.
- At the end of a run, check `skill:api-verification-writer`; if a review is due, make the feedback-loop offer.

If `feedback-loop` is not installed, ignore this section.
<!-- feedback-loop:end -->
