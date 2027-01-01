# api-verification-writer: scan routes with a real parser, not a hand-written JS lexer

Status: planned. Owner: `api-verification-writer` (the claude-skills cop). Proposed priority: P2; the PM scheduled task sets the final tier. Found by: Codex review rounds 1 to 3 of claude-skills PR 253 (every round found new lexer gaps).

## Root cause

`scan-api-surfaces.py` finds route calls with a token reader written in Python. JavaScript cannot be tokenised correctly without a parser: whether `/` starts a regex or divides depends on grammar context, a backtick inside a `${}` substitution depends on nested lexing, and generic type arguments (`app.get<...>(`) need real type-expression parsing. Each patch (PR 253 rounds 1 to 3) closed one form and a probe found the next. Round 3: `10 / 2` read as a regex opener drops a later route, `/[/*]/` read as a comment opener drops a later route, nested templates recurse, and a spread in `route({...})` made property order undecidable (the scan now reads no route from it). The failure was silent: `--fail-on-findings` exited 0 while a route was missing from the inventory.

## Correct fix

1. Parse with the TypeScript compiler API (`ts.createSourceFile`) in a small Node helper shipped in the skill (`scan-routes.mjs`), called from the Python script for each JS/TS file. Walk `CallExpression`s on `app|router|server|fastify` with method names and `route({...})` objects; resolve property order from the AST. This removes the lexer, `_skip_generic`, `_route_object` and the shortcut comments.
2. `typescript` is found from the scanned repo (`node_modules/typescript`), never installed by the scanner. If `node` or `typescript` is missing, the scanner says so on stderr and in the report header ("approximate: lexer fallback"), and `--fail-on-findings` exits non-zero when any file in the fallback path contains a `/`, backtick or `<` construct it cannot classify (fail closed, not silent).
3. Tests: the full round 1 to 3 probe list becomes fixtures run against both the parser path and the fallback's fail-closed path; one performance fixture (4,000 repeated regex lines under 0.5 s).
4. CI: `.github/workflows/ci.yml` runs `api-verification-writer/scripts/test_scan_api_surfaces.py` (it does not today).

## Interim shipped in PR 253 (fail closed)

The regex for plain shorthand stays, and the token reader adds typed generics and `route({...})`. A second pattern, independent of the lexer, finds every `app|router|server|fastify` `.method` or `.route` followed by `(` or `<`. A site that neither reader read in full is an `unparsed-route-call` finding, so `--fail-on-findings` exits 2 until the line carries an `api-scan-ignore` comment, which also removes every route read from that line. A partly literal URL is not inventoried. This meets the merge bar for PR 253: a misread is reported, not dropped. No interim claims the lexer is complete.

## Open limits until the parser lands

Reported as `unparsed-route-call` (loud, but the route is not inventoried):

- `-` or `=` inside a generic (`G<T = any>`, `'a' | -1`).
- JSX before a typed route.
- A regex containing a quote or backtick after `)` or `}`.
- Division after a number, and a regex such as `/[/*]/`, before a typed or object route.

Not reported as a finding:

- Nested template literals deep enough to raise `RecursionError` abort the whole scan (loud, non-zero exit, no inventory).
- Other receivers or aliases, `app.all(...)`, `app['get'](...)`, `app?.get(...)`, `app.get?.(`, and a method chained onto another call are not seen. Neither are `.cjs`, `.jsx` and `.mts` files.
- `method: 'ALL'` in a route object is dropped without a finding.
- `--prefix` and `--exclude` do not filter `unparsed-route-call`.
- A comment between the method and `(`, or between `app` and `.`, is not reported when the URL is not a literal (`app.get /* c */ (name, h)`).
- If the lexer is misled on a line, an `api-scan-ignore` comment there may not be read, so the finding stays.
- The lexer is quadratic on repeated `/[/*]/` lines (measured in review: 0.2 s at 46 KB, 3.3 s at 184 KB).
- It is also quadratic on unclosed objects, such as repeated `app.route({` lines (measured in review: 0.7 s at 36 KB, 11.4 s at 144 KB).
- The two figures above are from earlier rounds and are superseded as worst cases: the project manager's third review round on c4f5cc2 measured 13 s to 69 s on pathological inputs. The input shapes and sizes of that round are not recorded here, so re-measure before quoting them. Ordinary code is linear (0.71 s at 4,000 routes, 6.72 s at 64,000).
- A mismatched-quote path is truncated (the express route pattern, already on main before PR 253). It happens only when a comma, a closing parenthesis or a type cast follows the stray quote; the route is then recorded with a shortened path.
- A `with` block or a unicode-escaped parameter name (`function f(\u0050)`) can rebind the name of the path constant, so `app.get(P, h)` is recorded with the wrong path and no finding. A unicode escape in the receiver or method (`\u0061pp.get`, `app.g\u0065t`) is not decoded, so that route is missed.
- The scanner tests are not run in CI (step 4 above).

Patching stops here: after three review rounds on the token reader, a later finding that is not a crash or a silent drop on ordinary code is listed above and left to the parser.

## Date (four lines)

- Effort: about 6 hours (helper 2, Python wiring and fallback 2, fixtures and CI 2).
- Wait: review rounds, about 4 hours.
- Blocks an earlier date: PR 253 must merge first, and the work has no scheduled slot until the PM sets its tier.
- Earliest if unblocked: 2027-01-01 12:00Z for a PR, merge 2027-01-01 16:00Z.
