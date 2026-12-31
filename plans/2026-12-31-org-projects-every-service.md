---
status: approved
owner: claude-skills project manager (the check and the fleet report); nevar-service-template project manager (the manifest fields and the template stub)
---

# Org and projects support in every service: declare it in the manifest, check it at review

Tracker: placement row to follow. Source: the maintainer, 2026-12-30, relayed by the Program Manager: every service must have org-level and `projects` support within the service and at the API and MCP level, because the focus-area functionality depends on that communication.

## What is wanted

Every service says, in one machine-readable place, whether it understands an organization and a project, and each operation says what scope it needs. A reviewer, a pre-commit hook and the review gate can then see a service that ignores org or project scope before it ships.

## What already exists (the incumbent)

- `nevar.service.json` is the service manifest, and the hub ServiceManifest revision 18 is where new fields land. This plan adds no second file.
- `register-service-endpoints` already keeps the OperationCatalog and the gateway route file in step with the source from a pre-commit hook. The new check runs beside it and reads the same operation list.
- `plan-labels` already runs a whole-tree check in CI and at pre-commit; the new check uses the same shape (stdlib Python, one script, a `--report` mode).

The hub's definition of ready (item 14 of its service guidelines) already requires each operation to state its scope, and says the manifest's `tenancy.install_scope` is installation scope only, not operation scope. Nothing machine-readable declares an operation's org or project scope today, so the fields below are the machine-readable form of item 14, not a second install scope. Two booleans cover item 14's four scopes as follows: project-scoped and organization-scoped have their own flag; subject-scoped and global are both-false, with `projectReason` saying which. Splitting those two is the hub's field decision and is out of scope here.

Schema dependency: the hub's published ServiceManifest (revision 17, which also holds `surfaces.ingress[]`; there is no separate ingress schema) and OperationCatalog are closed (`additionalProperties: false`), so the fields below can be published only after the hub revises them. The hub author confirmed (via the template PM, 2026-12-31) one hub PR carrying ServiceManifest revision 18, OperationCatalog revision 8 and an OpenAPI extension key `x-nevar-access`, due 2027-01-02 12:00Z. The check reads only the committed manifest, so it does not depend on the extension or on how any generator fills the manifest; the template plan treats the manifest as the single source. The field names are the frozen ones and move only if the hub revises them.

## Manifest fields (final names, sent to the template PM 2026-12-31)

Top level:
- `org.supported` (boolean)
- `projects.supported` (boolean)

Per operation, and per entry of `surfaces.ingress[]`, under `access`:
- `orgScoped` (boolean): the operation acts inside one organization.
- `projectScoped` (boolean only, never "none"): the operation acts inside one project.
- `projectReason` (string): non-empty whenever `orgScoped` is false, or `projectScoped` is false, or `projects.supported` is false (the rule frozen at the hub; absent means undeclared). The hub schema keeps it optional, so this check enforces the non-empty rule, not the schema.

An absent field means undeclared. A missing operation-level field is a blocking finding only once `org.supported` or `projects.supported` is true; a missing top-level flag is always inventoried, non-blocking (rule 0). A service with both false needs nothing (optional-first), so adoption does not block services that are not ready.

## The check

`check-org-projects.py` (stdlib only, run whole-tree in CI and on the index at pre-commit, with `--report`):

0. A manifest with `org.supported` or `projects.supported` absent: one inventory line `[not-declared]` naming the service and every missing top-level field. It is non-blocking in every mode and is what lets the report name every service still undeclared.
1. `org.supported` or `projects.supported` true (the service opted in): every operation and every `surfaces.ingress[]` entry must declare both `orgScoped` and `projectScoped`. Any missing one is finding `[undeclared]`, naming the operation or ingress entry and the missing field. Blocking.
2. For an opted-in service, when any of the three predicates is explicitly false (`orgScoped: false`, `projectScoped: false`, `projects.supported: false`) and `projectReason` is missing or empty: one `[reason]` finding per operation or ingress entry, however many predicates are false. Blocking.
3. An MCP tool or REST route present in the source but missing from the manifest: left to `register-service-endpoints`; this check does not duplicate it.
4. Two modes. Default (CI and pre-commit): lists every finding with the file and operation and exits non-zero only for blocking findings (`[undeclared]`, `[reason]`), which exist only for services that opted in; `[not-declared]` never fails. `--report`: prints counts per service, including `[not-declared]`, and exits zero whatever the findings are; it exits non-zero only when the run itself is invalid or incomplete: an empty or unreadable `--fleet` list, any repo whose manifest could not be retrieved for a reason other than confirmed absence (an API error, a rate limit, a timeout), or any fetched manifest that is not valid JSON or has a non-boolean scope field (counted as not inspected). A run that inspected fewer services than the list names is never a success. In default mode, a manifest that is unreadable, is not JSON, has a non-boolean scope field or sets `projectScoped` to a string such as "none" makes the check exit 2 (cannot run), as `plan-labels` does. While no service has opted in, the default mode raises no blocking finding (it can still exit 2 for a manifest it cannot read), so landing it is report-only in effect for findings; a service leaves that state by setting its flags, with no later switch to schedule.

Inputs. The check takes manifest paths as arguments (a repo's own `nevar.service.json` in CI and pre-commit). `claude-skills` tracks no manifests, so the fleet report has its own input: `--fleet <file>`, a list of `<owner>/<repo>` names. The Program Manager supplies that list from the service list it already keeps; the report reads each repo's default-branch `nevar.service.json` with `gh api` and prints `[no-manifest]` only when the repo itself is readable (its repository lookup succeeds) and the manifest path returns 404; a 404 on the repository lookup (a misspelled name, or a repo the token cannot see) is a retrieval failure that makes the run exit non-zero, so a repo that never declared anything is still named. The claude-skills PM runs the first fleet report and hands the list and command to the Program Manager, who runs it weekly after that (to confirm with the Program Manager when the check PR opens). The blocking check reaches a service repo through the nevar-service-template (a CI step and a pre-commit entry, vendored the way `register-service-endpoints` is). A template re-sync alone does not install it: the template manages `scripts/vendor/` and keeps a repo's existing workflows and `package.json`, and its approved plan names no pre-commit install. So the stub must add both entry points (the template PM's work, to confirm with them), and each service PM's adoption step is explicit: install the CI step and the pre-commit entry, then, on a scratch branch of that repo (so the entry points read the real `nevar.service.json`, and the change is discarded afterwards), set both flags true and fill in every operation's and ingress entry's `orgScoped`, `projectScoped` and any needed `projectReason`, confirm the check exits 0, remove one `orgScoped`, and see it exit 1 with exactly one `[undeclared]` finding through each entry point (once from the CI step, once from the pre-commit entry). A manifest that has not opted in cannot fail, and one with undeclared fields reports every missing field, so the proof starts from a fully filled scratch copy. A service PM does not set a support flag true before that run.

Declared is not enforced. The check proves a service declares its scope on every operation; it cannot prove a handler calls the Projects access seam. The hub's service-template plan (its T8) assigns AEC the gate that verifies services call that seam. Until that gate exists, the fleet count below is a count of declared support, and the report labels it that way; a service counts as verified only when the T8 gate passes for it.

Tests: a real manifest fixture per rule (pass and fail), and a mutation test. Two named starting states:
- Fixture A: `org.supported` true, `projects.supported` true, every operation and ingress entry declares `orgScoped` true and `projectScoped` true, one operation also carries a non-empty `projectReason`.
- Fixture B: `org.supported` true, `projects.supported` false, every operation and ingress entry declares both predicates, every one carries a non-empty `projectReason`.

Outcomes:
- A, delete the optional `projectReason`: zero findings, exit 0;
- B, delete `org.supported` (the only `true` flag): the service is no longer opted in, so exactly one non-blocking `[not-declared]` line and exit 0;
- A, delete one `orgScoped` or `projectScoped` on an operation or ingress entry: exactly one `[undeclared]` finding, exit 1;
- B, blank the `projectReason` on one operation (a predicate is false): exactly one `[reason]` finding, exit 1;
- the exit-1 fixture run with `--report`: exit 0, counts printed; `--report` with an empty fleet file: exit non-zero; `--report` with a repo that returns an API error rather than 404: exit non-zero and that repo named.

## Rollout

Order, with the dependency named: the check ships first, the template stub after, because the template's approved plan starts its stub only once the check exists and the hub has published revision 18; the stub's PR moves the template pin itself.

1. This repo lands the check in its default mode (blocking findings only for opted-in services, so none until the first opt-in) with the `--fleet` report. The `register-service-endpoints` skill is not in this repo (it lives in `bernierllc/nevar-aec-catalog` at `.claude/skills/register-service-endpoints/SKILL.md`, owned by the EEA thread for packaging and the nevar-api PM for content), so the one-paragraph addition "declare org and project scope" is a separate catalog PR, filed as an issue for those owners when the check PR opens, and is not part of this repo's check PR. The template PM's plan needs the checker before it starts the stub, so the handoff to them is the check PR's head, which they can vendor before it merges.
2. The hub publishes ServiceManifest revision 18; the template PM moves its pin and lands the stub, the vendored CI step and the pre-commit entry (their date, after step 1 and the hub date).
3. Each service PM installs and exercises both entry points (see "The check"), then sets `org.supported` and `projects.supported` true when ready; the check becomes blocking for that service from that moment.
4. The program manager tracks two counts: services with both flags true (declared) and services that also pass the hub's T8 access-seam gate (verified), the second only once that gate exists.

## Dates

Each date gives four lines: effort; wait or queue, named separately; what blocks an earlier date; the earliest date if that blocker is removed.
- This plan file (PR open 2026-12-31 13:55Z, done):
  - Effort: about 2 hours, spent.
  - Wait and queue: review rounds about 15 minutes each (wait); the claude-skills PM's check-in at 15:05Z (queue).
  - Blocks an earlier merge: Review Gate stays red until the review attestation and the review label are in.
  - Earliest: right after a clean review round and the HANDOFF.
- Check PR with tests and the fleet report (PR open 2027-01-01 18:00Z, also the handoff date to the template PM):
  - Effort: about 5 hours, all of it writing the script and its tests once (the script then runs as a kept CI and pre-commit check); review waits are counted under wait, not here.
  - Wait and queue: no wait (the template PM confirmed the field names); queue is my other dated work (promotion-owner rules 2026-12-31 19:00Z, lease-handoffs 22:00Z, stub-pointer sort 2027-01-01 12:00Z). Merge by 2027-01-02 12:00Z (review rounds and the claude-skills PM's queue).
  - Blocks an earlier date: that queue.
  - Earliest: 2027-01-01 12:00Z if those items move.
- Template stub, vendored CI step and pre-commit entry (the template PM's date; their plan targets a 2027-01-02 merge around 14:00Z):
  - Effort and queue: the template PM's to state.
  - Dependencies: the check handoff above, the hub's single PR with ServiceManifest revision 18 and OperationCatalog revision 8 (due 2027-01-02 12:00Z, earliest 2027-01-01 20:00Z if their PR 484 merges today) and the pin move.
  - Blocks an earlier date: those dependencies.
  - Earliest: the template PM confirms, with the three dependencies named.

## Done when

1. Plan merged and the ROADMAP entry added.
2. This repo's CI runs the check's tests (default-mode runs on the fixtures; service CI gets the check later, with the template stub) and they pass, including the mutation test and a fixture where an opted-in service fails and a not-declared service does not.
3. The first `--fleet` report names every service in the Program Manager's list still undeclared, through `[not-declared]` or `[no-manifest]`, and a report over an empty list is an error, not a success.
