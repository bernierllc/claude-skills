---
status: approved
owner: claude-skills project manager
---

# scanner --exclude pairing and mount resolution (api-verification-writer scan-api-surfaces.py)

Status: planned. Owner: the claude-skills project manager (PM). Priority: P3. Source: review of claude-skills PR 286 (https://github.com/bernierllc/claude-skills/pull/286).

## Root cause

`scan-api-surfaces.py` does not resolve `app.use` mounts. Code routes are router-relative, so the scanner only suffix-matches them to OpenAPI paths. Every heuristic that tries to say which router a spec operation documents is therefore ambiguous. This is worst under `--exclude`, where an excluded operation has to be paired with exactly one router's route and the scanner has only a path tail to pair on.

PR 286 fixes the reported two-router bug (per-file dedupe, `match_routes` pairing, one grouped undocumented-route finding). It deliberately keeps `--exclude` behaving exactly as on origin/main. The pairing design that tried to do more was abandoned after the three review repros below.

## Correct fix

Resolve mounts: follow `app.use`, `include_router` and `register` prefixes to each router's full path. After that:

- a code route and a spec operation compare by full path, so suffix matching is unnecessary;
- an excluded operation names one route, so exclusion pairing is unnecessary;
- the limits below stop existing.

## Limits dropped from PR 286 (P3 until mounts resolve)

- (a) One router is paired per excluded operation, so a second router whose path ends like an excluded operation is hidden, as on main.
- (b) `--exclude` and `--prefix` matching ignores parameter names.
- (c) Exclusion cost is linear-time only; many `--exclude` flags are not optimised.
- (d) An excluded-path handler owning an excluded operation is decided by longest tail.
- (e) Flask converters (`<int:a>` against `<uuid:b>`) and same-file parameter-name variants count as one route.

## Review repros against the abandoned pairing design

Mount resolution must get all three right.

1. App-level `GET /public/mcp` plus a router serving `GET /mcp` mounted at `/internal`. The spec contains only `/public/mcp`. Run with `--exclude /internal/mcp`. Main exits 0; the pairing design exited 2.
2. `--exclude /internal/mcp` with a router serving that URL, then the spec adds `GET /internal/mcp/status/mcp`, itself excluded. Main exits 0; the pairing design exited 2 with undocumented-route `GET /mcp`.
3. One `--exclude` value built from thousands of repeated `/x` segments made the suffix index quadratic in memory: 46, 99 and 190 MiB at 4k, 8k and 12k segments, against about 28 MiB on main.

## Affected surfaces

- `api-verification-writer/scripts/scan-api-surfaces.py`
- its tests (`api-verification-writer/scripts/test_scan_api_surfaces.py`)
- `api-verification-writer/SKILL.md` (the limits list)
- `api-verification-writer/references/findings-format.md`

## Done when

Mount resolution lands with tests for the three repros above, and the limits list is then deleted from `api-verification-writer/SKILL.md`.

## Related

- [scan routes with a real parser](2026-12-28-scan-api-surfaces-real-parser.md) covers the route-reading half of the scanner; mount resolution builds on the parsed call sites it produces.
