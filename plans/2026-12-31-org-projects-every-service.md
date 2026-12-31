---
status: approved
owner: claude-skills project manager (the check and the skill text); nevar-service-template project manager (the manifest fields and the template stub)
---

# Org and projects support in every service: declare it in the manifest, check it at review

Tracker: placement row to follow. Source: the maintainer, 2026-12-30, relayed by the Program Manager: every service must have org-level and `projects` support within the service and at the API and MCP level, because the focus-area functionality depends on that communication.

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
1. `org.supported` or `projects.supported` true (the service opted in): every operation and every `surfaces.ingress[]` entry must declare both `orgScoped` and `projectScoped`. Any missing one is finding `[undeclared]`, naming the operation or ingress entry and the missing field. Blocking.
2. For an opted-in service, when any of the three predicates is explicitly false (`orgScoped: false`, `projectScoped: false`, `projects.supported: false`) and `projectReason` is missing or empty: one `[reason]` finding per operation or ingress entry, however many predicates are false. Blocking.
3. An MCP tool or REST route present in the source but missing from the manifest: left to `register-service-endpoints`; this check does not duplicate it.
4. Two modes. Default (CI and pre-commit): lists every finding with the file and operation and exits non-zero only for blocking findings (`[undeclared]`, `[reason]`), which exist only for services that opted in; `[not-declared]` never fails. `--report`: prints counts per service, including `[not-declared]`, and always exits zero. While no service has opted in, the default mode cannot fail, so landing it is report-only in effect; a service leaves that state by setting its flags, with no later switch to schedule.

Inputs. The check takes manifest paths as arguments (a repo's own `nevar.service.json` in CI and pre-commit). `claude-skills` tracks no manifests, so the fleet report has its own input: `--fleet <file>`, a list of `<owner>/<repo>` names. The Program Manager supplies that list from the service list it already keeps; the report reads each repo's default-branch `nevar.service.json` with `gh api` and prints `[no-manifest]` for a repo without one, so a repo that never declared anything is still named. The claude-skills PM runs the first fleet report and hands the list and command to the Program Manager, who runs it weekly after that (to confirm with the Program Manager when the check PR opens). The blocking check is installed in each service repo by the nevar-service-template (a CI step and a pre-commit entry, vendored the way `register-service-endpoints` is), so an existing service gets it when its PM re-syncs from the template.

Tests: a real manifest fixture per rule (pass and fail), and a mutation test with these exact outcomes on one opted-in fixture:
- delete an optional `projectReason` where all three predicates are true: zero findings, exit 0;
- delete the only `true` top-level support flag of an opted-in service (the other flag is `false`): the service is no longer opted in, so exactly one non-blocking `[not-declared]` line and exit 0;
- delete one required `orgScoped` or `projectScoped` on an operation or ingress entry: exactly one `[undeclared]` finding, exit 1;
- blank `projectReason` where a predicate is false: exactly one `[reason]` finding, exit 1;
- the fixture that fails in default mode (exit 1) run with `--report`: exit 0, counts printed.

## Rollout

Order, with the dependency named: the check ships first, the template stub after, because the template's approved plan starts its stub only once the check exists and the hub has published revision 18 and the template pin has moved.

1. This repo lands the check in its default mode (blocking only for opted-in services, so non-failing until the first opt-in) with the `--fleet` report and a skill paragraph that says "declare org and project scope".
2. The hub publishes ServiceManifest revision 18; the template PM moves its pin and lands the stub and the vendored CI step (their date, after step 1 and the hub date).
3. Each service PM sets `org.supported` and `projects.supported` true when ready; the check becomes blocking for that service from that moment.
4. The program manager tracks the count of services with both true.

## Dates

Each date answers: effort, wait, what blocks earlier, earliest.
- This plan file: PR open 2026-12-31 14:30Z. Effort about 2 hours. No wait. Blocked earlier only by queue. Earliest 14:10Z.
- Check in report-only mode, with tests: PR open 2027-01-02 18:00Z. Effort about 5 hours. Wait: the template PM confirming revision 18 field names (they confirm by 12:00Z today; if the names move this date moves). Earliest 2027-01-01 18:00Z.
- Skill paragraph and the fleet report: with the check PR.
- Template stub and vendored CI step: the template PM's date, after the check PR and the hub's revision 18 (due 2027-01-02 12:00Z) and the pin move.

## Done when

1. Plan merged and the ROADMAP entry added.
2. The check runs in CI in its default mode and its tests pass, including the mutation test and a fixture where an opted-in service fails and a not-declared service does not.
3. The first `--fleet` report names every service in the Program Manager's list still undeclared, through `[not-declared]` or `[no-manifest]`, and a report over an empty list is an error, not a success.
