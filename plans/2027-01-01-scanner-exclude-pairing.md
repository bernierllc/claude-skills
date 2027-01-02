---
status: approved
owner: claude-skills project manager
---

# scanner --exclude pairing and mount resolution (api-verification-writer scan-api-surfaces.py)

Status: planned. Owner: the claude-skills project manager (PM). Priority: P3. Source: review of claude-skills PR 286 (https://github.com/bernierllc/claude-skills/pull/286).

## Root cause

`scan-api-surfaces.py` does not resolve `app.use` mounts. Code routes are router-relative, so the scanner only suffix-matches them to OpenAPI paths. Every heuristic that tries to say which router a spec operation documents is therefore ambiguous. This is worst under `--exclude`, where the scanner has only a path tail to tell an excluded mount from a kept one.

PR 286 fixes the reported two-router bug (per-file dedupe, `match_routes` pairing, one grouped undocumented-route finding). It keeps `--exclude` matching as on origin/main, with four differences, each exit 0 on main and exit 2 on PR 286's head: repro 1 below (limit A3), the inverse `--exclude` case (A7), the duplicate-copy case (A8) and the same-file renamed-parameter pair (A9). The pairing design that tried to do more was abandoned after the three review repros below, and PR 286 deleted it.

## Correct fix

Resolve mounts: follow `app.use`, `include_router` and `register` prefixes to each router's full path. After that:

- a code route and a spec operation compare by full path, so suffix matching is unnecessary;
- an excluded operation names one route, so exclusion pairing is unnecessary;
- the limits below stop existing, except A8, which mount resolution does not touch.

## Limits (A): the scanner as shipped (origin/main and PR 286 alike)

These exist today. Mount resolution removes them, except A8.

- A1. `--exclude` and `--prefix` compare raw strings, so matching is parameter-name-sensitive. `--exclude /users/{uid}/mcp` does not match `/users/{id}/mcp`; each spelling needs its own flag.
- A2. A second router whose path ends like an excluded operation is hidden along with it.
- A3. Repro 1 (new in PR 286, as a P3 limit of the same ambiguity class as the exact-match limit in A4). App-level `GET /public/mcp` plus a router serving `GET /mcp` mounted at `/internal`. The spec contains only `/public/mcp`. Run with `--exclude /internal/mcp`. Main exits 0: one operation documents both routes, because the `/mcp` router is kept only as a suffix-match of the kept operation. PR 286's head exits 2 (undocumented-route `GET /mcp`): one operation documents one suffix-matching route, and with mounts unresolved the scan cannot tell that `/mcp` is the excluded mount. Mount resolution must make it exit 0 again.
- A4. A spec operation whose full path equals a route path documents every route with that path (the exact-match limit).
- A5. Flask converters count as one route when the parameter name matches in one file (`<int:a>` and `<uuid:a>`), because `normalize()` drops the converter. Same-file paths that differ only in parameter name (`/items/:id` and `/items/:slug`) are two routes, as on main; see A9 for what that does under a mount-prefixed operation.
- A6. One router mounted twice counts as one route.
- A7. The inverse `--exclude` case (new in PR 286, same ambiguity class as A3). The spec has operations `/v1/a/items` (kept) and `/v1/mcp/items` (excluded), and two routers both say `/items`. Run with `--exclude /v1/mcp/items`. Main exits 0. PR 286's head keeps both routers, because the kept operation suffix-matches both, and reports them as one undocumented-route group, exit 2. Mount resolution fixes it: each router gets its full path, so the excluded one is dropped and the other matches `/v1/a/items`.
- A8. A duplicate copy of a route (new in PR 286). The same route sits in two source files of one repo: compiled `out/a.js` or `lib/a.js` beside `src/a.ts`, or an in-place `.js` beside its `.ts`. Routes are keyed by file, so the scan counts two routes. When the spec documents the path only through a mount-prefixed operation, main exits 0 and PR 286's head reports an undocumented-route group of both files and exits 2. An exact-path operation documents both copies and exits 0 on both. Mount resolution does not fix this: the scan has to skip or dedupe build output (`dist`, `build` and `.next` are already skipped). Until that change lands, A8 stays in the limits list in `api-verification-writer/SKILL.md`.
- A9. The same-file renamed-parameter pair (new in PR 286, fourth difference; the route dedupe key keeps the raw path because `--exclude` compares raw strings, so `/items/:id` and `/items/:slug` in one file stay two routes, as on main). Repro: one file with `router.get('/items/:id')` and `router.get('/items/:slug')`, and a spec whose only operation is the mount-prefixed `/v1/items/{id}`. Main exits 0: one operation documents both. PR 286's head exits 2 with undocumented-route `GET /items/{id}`, because one suffix-only operation documents one route and the scan reports the pair as a group. It fails closed in two more shapes. A spec that lists both `/v1/items/{id}` and `/v1/items/{slug}` still exits 2, because the two operations have one canonical path and count as one operation. A commented-out renamed duplicate such as `// router.get('/items/:slug', h)` is scanned as a second route and exits 2 the same way; `// api-scan-ignore` on that same line exits 0, and the marker on the line above does not apply. Mount resolution removes it together with A1: once `--exclude` and `--prefix` compare canonical full paths, the dedupe key can use the canonical path too, so the pair is one route and the raw-string reason for keeping the spellings apart is gone. Until then A9 stays in the limits list in `api-verification-writer/SKILL.md`.

## Behaviors (B): tried by the abandoned pairing design, deleted in PR 286

None of these exists in PR 286 or on main. Mount resolution does not have to restore them; it has to make their reasons moot.

- One router paired per excluded operation.
- Longest-tail ownership of an excluded operation by an excluded handler.
- Parameter-name-insensitive `--exclude` and `--prefix` matching.
- The three review repros below, which were run against that design.

## Review repros against the abandoned pairing design

1. App-level `GET /public/mcp` plus a router serving `GET /mcp` mounted at `/internal`. The spec contains only `/public/mcp`. Run with `--exclude /internal/mcp`. Main exits 0; the pairing design exited 2; PR 286's head also exits 2 (limit A3).
2. `--exclude /internal/mcp` with a router serving that URL, then the spec adds `GET /internal/mcp/status/mcp`, itself excluded. Main exits 0 and PR 286's head exits 0; the pairing design exited 2 with undocumented-route `GET /mcp`.
3. One `--exclude` value built from thousands of repeated `/x` segments made the pairing design's suffix index quadratic in memory: 46, 99 and 190 MiB at 4k, 8k and 12k segments, against about 28 MiB on main. PR 286's head stays flat, like main.

Mount resolution must exit 0 on repro 1 and keep repros 2 and 3 as they are on main. Cost that stays linear in the number of `--exclude` flags (repro 3) is a property to keep, not a behavior that was lost: PR 286 has it, like main.

## Fail closed, stricter than main

On the repro 1 shape (app-level `GET /public/mcp`, a router `GET /mcp` mounted at `/internal`, a spec with only `/public/mcp`, `--exclude /internal/mcp`), main exits 0 and PR 286 exits 2 with undocumented-route `GET /mcp`. The scanner now fails closed there and is stricter than main. The same holds for the inverse case (A7), the duplicate-copy case (A8) and the same-file renamed-parameter pair (A9). This is accepted as a P3 limit until mounts are resolved.

## Fleet consumers

Seven fleet services pass `--exclude` to a vendored copy of this scanner through `register-service-endpoints`: nevar-integrations, nevar-sms, nevar-gh, nevar-billing, nevar-events, nevar-cost and nevar-chat (flags such as `--exclude /healthz`). Run against local checkouts (not verified current) with each repo's own `register:check` flags, main's scanner and PR 286's produce identical findings for all seven, so none is known to hit the repro 1 shape. nevar-workitems needs no consumer action: its `register-endpoints.config.json` already excludes `/healthz`, and the real register check exits 0 with main's scanner and with PR 286's (an earlier version of this paragraph said it gains an undocumented-route `GET /healthz`; that came from running the raw scanner with no flags, which the register script never does). Re-vendoring is the AEC PM's step.

## Affected surfaces

- `api-verification-writer/scripts/scan-api-surfaces.py`
- its tests (`api-verification-writer/scripts/test_scan_api_surfaces.py`)
- `api-verification-writer/SKILL.md` (the limits list)
- `api-verification-writer/references/findings-format.md`

## Done when

Mount resolution lands with tests for repro 1 (exit 0), the exact-match case and the two-routers case, and the limits lists are then deleted from `api-verification-writer/SKILL.md`.

## Related

- [scan routes with a real parser](2026-12-28-scan-api-surfaces-real-parser.md) covers the route-reading half of the scanner; mount resolution builds on the parsed call sites it produces.
