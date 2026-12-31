# Org and projects support in every service: declare it in the manifest, check it at review

Status: planned. Owner: the claude-skills project manager (the check and the skill text); the nevar-service-template project manager (the manifest fields and the template stub). Tracker: placement row to follow. Source: the maintainer, 2026-12-30, relayed by the Program Manager: every service must have org-level and `projects` support within the service and at the API and MCP level, because the focus-area functionality depends on that communication.

## What is wanted

Every service says, in one machine-readable place, whether it understands an organization and a project, and each operation says what scope it needs. A reviewer, a pre-commit hook and the review gate can then see a service that ignores org or project scope before it ships.

## What already exists (the incumbent)

- `nevar.service.json` is the service manifest, and the service-template ServiceManifest revision 18 is where new fields land. This plan adds no second file.
- `register-service-endpoints` already keeps the OperationCatalog and the gateway route file in step with the source from a pre-commit hook. The new check runs beside it and reads the same operation list.
- `plan-labels` and the review gate already run whole-tree checks in CI; the new check uses the same shape (stdlib Python, one script, a `--report` mode).

Nothing provides a declared org or project scope today, so this is new, but only as fields in the incumbent manifest.

## Manifest fields (final names, sent to the template PM 2026-12-31)

Top level:
- `org.supported` (boolean)
- `projects.supported` (boolean)

Per operation, and per entry of `surfaces.ingress[]`, under `access`:
- `orgScoped` (boolean): the operation acts inside one organization.
- `projectScoped` (boolean only, never "none"): the operation acts inside one project.
- `projectReason` (string): non-empty whenever `orgScoped` is false, or `projectScoped` is false, or `projects.supported` is false (the rule frozen at the hub; absent means undeclared). The hub schema keeps it optional, so this check enforces the non-empty rule, not the schema.

An absent field means undeclared. Undeclared is flagged only once `org.supported` or `projects.supported` is true. A service with both false needs nothing (optional-first), so adoption does not block services that are not ready.

## The check

`check-org-projects.py` (stdlib only, run whole-tree in CI and on the index at pre-commit, with `--report`):
0. A manifest with `org.supported` or `projects.supported` absent: inventory line `[not-declared]` naming the service and the missing top-level field. It is non-blocking in every mode and is what lets the report name every service still undeclared.
1. `org.supported` or `projects.supported` true, and an operation with a field undeclared: finding `[undeclared]`, naming the operation and the missing field. Blocking.
2. `orgScoped: false`, `projectScoped: false`, or `projects.supported: false` with a missing or empty `projectReason`: finding `[reason]`.
3. An MCP tool or REST route present in the source but missing from the manifest: left to `register-service-endpoints`; this check does not duplicate it.
4. Two modes. Default (CI and pre-commit): lists every finding with the file and operation and exits non-zero only for blocking findings (`[undeclared]`, `[reason]`), which exist only for services that opted in; `[not-declared]` never fails. `--report`: prints counts per service, including `[not-declared]`, and always exits zero. While no service has opted in, the default mode cannot fail, so landing it is report-only in effect; a service leaves that state by setting its flags, with no later switch to schedule.

Tests: a real manifest fixture per rule (pass and fail), and a mutation test that deletes one field at a time and expects exactly one finding.

## Rollout

1. The template PM lands the fields in ServiceManifest revision 18 and the template stub (their date).
2. This repo lands the check in its default mode (blocking only for opted-in services, so non-failing until the first opt-in) and a skill paragraph that says "declare org and project scope".
3. Each service PM sets `org.supported` and `projects.supported` true when ready; the check becomes blocking for that service from that moment.
4. The program manager tracks the count of services with both true.

## Dates

Each date answers: effort, wait, what blocks earlier, earliest.
- This plan file: PR open 2026-12-31 14:30Z. Effort about 2 hours. No wait. Blocked earlier only by queue. Earliest 14:10Z.
- Check in report-only mode, with tests: PR open 2027-01-02 18:00Z. Effort about 5 hours. Wait: the template PM confirming revision 18 field names (they confirm by 12:00Z today; if the names move this date moves). Earliest 2027-01-01 18:00Z.
- Skill paragraph and template stub pointer: with the check PR.

## Done when

1. Plan merged and the ROADMAP entry added.
2. The check runs in CI in its default mode and its tests pass, including the mutation test and a fixture where an opted-in service fails and a not-declared service does not.
3. The first `--report` names every service still undeclared, through `[not-declared]`.
