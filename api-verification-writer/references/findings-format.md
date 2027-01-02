# Findings

Scanner kinds (from `scan-api-surfaces.py`):

| kind | meaning | action |
|---|---|---|
| `undocumented-route` | in code, not in spec; or several routers share one router-relative path (`/items`) and the spec documents fewer mounts than there are routers. The finding lists every such file in `files` (a lone router whose matching operations are all taken has only `file`): the scan does not resolve mounts, so it cannot tell which router lacks documentation | add each router's own mount path to the spec, or mark an internal Express-style router with `// api-scan-ignore` (Next and Python routes have no ignore comment) |
| `spec-without-route` | in spec, scan found no route (scan is heuristic) | verify, then fix spec or code |
| `unparsed-route-call` | a route-looking call the scan could not read (`id` is `file:line`) | open the line; document the route by hand, or confirm it is not one; then add an `// api-scan-ignore` comment on that line (the scan then takes no route from it) |
| `spec-missing` | code routes exist but no spec operations were found | export or point at the spec |
| `spec-code-mismatch` | no code route matches any spec operation that `--exclude` keeps, or no spec operation lies under `--prefix` | fix the spec, the `--prefix`, or the code |
| `no-security-declared` | no operation or global `security` | a human states public or protected |
| `mcp-no-description` | tool has no description | add; agents choose tools by it |
| `mcp-no-annotations` | no `readOnlyHint`/`destructiveHint` | add so clients can gate destructive calls |
| `mcp-no-output-schema` | no `outputSchema` | low priority |
| `yaml-spec-unreadable` | YAML spec, no PyYAML | export JSON or install PyYAML |

Manifest kinds (from `build-access-manifest.py`): `invalid-visibility`, `visibility-contradicts-access`, `duplicate-entry`, `frontmatter-missing`, `frontmatter-flow-list` (use block lists with quoted entries), `invalid-mfa-required`, `mfa-contradicts-public`, `public-gated-by-flag` (set `access.gates_confirmed_on: true` once the flag is confirmed on in production).

## Report shape

Group by kind, list `id` and file, end with:

## Cross-agent feedback
What the docs agents or test runs reported back (unverified claims, missing operations, wrong visibility) and what changed because of it. Empty section is allowed; omitting it is not.
