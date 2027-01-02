---
status: approved
owner: claude-skills project manager
---

# scanner --exclude pairing and mount resolution (api-verification-writer scan-api-surfaces.py)

Status: planned. Owner: the claude-skills project manager (PM). Priority: P3. Source: review of claude-skills PR 286 (https://github.com/bernierllc/claude-skills/pull/286).

## Root cause

`scan-api-surfaces.py` does not resolve `app.use` mounts. Code routes are router-relative, so the scanner only suffix-matches them to OpenAPI paths. Every heuristic that tries to say which router a spec operation documents is therefore ambiguous. This is worst under `--exclude`, where the scanner has only a path tail to tell an excluded mount from a kept one.

PR 286 fixes the reported two-router bug (per-file dedupe, `match_routes` pairing, one grouped undocumented-route finding). It keeps `--exclude` matching as on origin/main, with one difference: repro 1 below exits 0 on main and exits 2 on PR 286's head (see limit A3). The pairing design that tried to do more was abandoned after the three review repros below, and PR 286 deleted it.

## Correct fix

Resolve mounts: follow `app.use`, `include_router` and `register` prefixes to each router's full path. After that:

- a code route and a spec operation compare by full path, so suffix matching is unnecessary;
- an excluded operation names one route, so exclusion pairing is unnecessary;
- the limits below stop existing.

## Limits (A): the scanner as shipped (origin/main and PR 286 alike)

These exist today. Mount resolution removes them.

- A1. `--exclude` and `--prefix` compare raw strings, so matching is parameter-name-sensitive. `--exclude /users/{uid}/mcp` does not match `/users/{id}/mcp`; each spelling needs its own flag.
- A2. A second router whose path ends like an excluded operation is hidden along with it.
- A3. Repro 1 (new in PR 286, as a P3 limit of the same ambiguity class as the exact-match limit in A4). App-level `GET /public/mcp` plus a router serving `GET /mcp` mounted at `/internal`. The spec contains only `/public/mcp`. Run with `--exclude /internal/mcp`. Main exits 0: one operation documents both routes, because the `/mcp` router is kept only as a suffix-match of the kept operation. PR 286's head exits 2 (undocumented-route `GET /mcp`): one operation documents one suffix-matching route, and with mounts unresolved the scan cannot tell that `/mcp` is the excluded mount. Mount resolution must make it exit 0 again.
- A4. A spec operation whose full path equals a route path documents every route with that path (the exact-match limit).
- A5. Flask converters (`<int:a>` against `<uuid:b>`) and same-file parameter-name variants count as one route.
- A6. One router mounted twice counts as one route.

## Behaviors (B): tried by the abandoned pairing design, deleted in PR 286

None of these exists in PR 286 or on main. Mount resolution does not have to restore them; it has to make their reasons moot.

- One router paired per excluded operation.
- Longest-tail ownership of an excluded operation by an excluded handler.
- Parameter-name-insensitive `--exclude` and `--prefix` matching.
- Linear cost with many `--exclude` flags.
- The three review repros below, which were run against that design.

## Review repros against the abandoned pairing design

1. App-level `GET /public/mcp` plus a router serving `GET /mcp` mounted at `/internal`. The spec contains only `/public/mcp`. Run with `--exclude /internal/mcp`. Main exits 0; the pairing design exited 2; PR 286's head also exits 2 (limit A3).
2. `--exclude /internal/mcp` with a router serving that URL, then the spec adds `GET /internal/mcp/status/mcp`, itself excluded. Main exits 0 and PR 286's head exits 0; the pairing design exited 2 with undocumented-route `GET /mcp`.
3. One `--exclude` value built from thousands of repeated `/x` segments made the pairing design's suffix index quadratic in memory: 46, 99 and 190 MiB at 4k, 8k and 12k segments, against about 28 MiB on main. PR 286's head stays flat, like main.

Mount resolution must exit 0 on repro 1 and keep repros 2 and 3 as they are on main.

## Affected surfaces

- `api-verification-writer/scripts/scan-api-surfaces.py`
- its tests (`api-verification-writer/scripts/test_scan_api_surfaces.py`)
- `api-verification-writer/SKILL.md` (the limits list)
- `api-verification-writer/references/findings-format.md`

## Done when

Mount resolution lands with tests for repro 1 (exit 0), the exact-match case and the two-routers case, and the limits lists are then deleted from `api-verification-writer/SKILL.md`.

## Related

- [scan routes with a real parser](2026-12-28-scan-api-surfaces-real-parser.md) covers the route-reading half of the scanner; mount resolution builds on the parsed call sites it produces.
