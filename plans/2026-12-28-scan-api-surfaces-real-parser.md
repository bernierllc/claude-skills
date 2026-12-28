# api-verification-writer: scan routes with a real parser, not a hand-written JS lexer

Status: planned. Owner: `api-verification-writer` (the claude-skills cop). Proposed priority: P2; the PM scheduled task sets the final tier. Found by: Codex review rounds 1 to 3 of claude-skills PR 253 (every round found new lexer gaps).

## Root cause

`scan-api-surfaces.py` finds route calls with a token reader written in Python. JavaScript cannot be tokenised correctly without a parser: whether `/` starts a regex or divides depends on grammar context, a backtick inside a `${}` substitution depends on nested lexing, and generic type arguments (`app.get<...>(`) need real type-expression parsing. Each patch (PR 253 rounds 1 to 3) closed one form and a probe found the next. Round 3: `10 / 2` read as a regex opener drops a later route, `/[/*]/` read as a comment opener drops a later route, nested templates recurse, and `route({...defaults, method, url})` property order is guessed. The failure is silent: `--fail-on-findings` exits 0 while a route is missing from the inventory.

## Correct fix

1. Parse with the TypeScript compiler API (`ts.createSourceFile`) in a small Node helper shipped in the skill (`scan-routes.mjs`), called from the Python script for each JS/TS file. Walk `CallExpression`s on `app|router|server|fastify` with method names and `route({...})` objects; resolve property order from the AST. This removes the lexer, `_skip_generic`, `_route_object` and the shortcut comments.
2. `typescript` is found from the scanned repo (`node_modules/typescript`), never installed by the scanner. If `node` or `typescript` is missing, the scanner says so on stderr and in the report header ("approximate: lexer fallback"), and `--fail-on-findings` exits non-zero when any file in the fallback path contains a `/`, backtick or `<` construct it cannot classify (fail closed, not silent).
3. Tests: the full round 1 to 3 probe list becomes fixtures run against both the parser path and the fallback's fail-closed path; one performance fixture (4,000 repeated regex lines under 0.5 s).
4. CI: `.github/workflows/ci.yml` runs `api-verification-writer/scripts/test_scan_api_surfaces.py` (it does not today).

## Interim for PR 253

PR 253 stays as the typed-route fix only. Round 3 P1s (slash handling, template substitutions) stay open; PR 253 does not merge until either this plan's step 2 fail-closed behaviour is in it or the parser path lands. No interim claims the lexer is complete.

## Date (four lines)

- Effort: about 6 hours (helper 2, Python wiring and fallback 2, fixtures and CI 2).
- Wait: review rounds, about 4 hours.
- Blocks an earlier date: the Codex round cycle on the new helper; nothing else.
- Earliest if unblocked: 2026-12-28 22:00Z for a PR, merge 2026-12-29 12:00Z.
