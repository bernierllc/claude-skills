---
name: handovers
description: Use when building an interim in a consuming repo because the service that should own the feature has not shipped it yet, when registering or replacing such an interim, or when wiring the check-handovers lint into a repo. Each interim sits behind one seam, carries an INTERIM(hov:<service>-<slug>) marker and a docs/handovers/<slug>.md record; check-handovers fails CI when a marker has no record, a record has no marker in its seam, an open record is past review_by, or a field is missing or malformed, and lists every open handover.
version: 1.0.0
author: Bernier LLC
---

# Handovers: build the interim now, hand it over when the service ships

When the service that should own a feature cannot ship it in time, a consuming repo may build an **interim** instead of waiting, provided it is never silent: one seam, one marker, one handover record, one contract test. When the service ships the parts the interim stands in for, the interim is replaced and deleted.

## When an interim is allowed

All of these hold, or build it in the owning service instead:

- The owner cannot ship the part in time, and the work is unblocked by building it here.
- The interim sits behind **one seam** (one module). Callers never reach around it.
- The seam's contract is shaped like the service's published or proposed contract, so the swap changes the inside of the seam, not the callers.
- It stores no data the service must later own, or `data_to_migrate` names the migration.
- A **contract test at the seam** pins the shape both the interim and the service must satisfy (`keep_green`).

The PR that adds the interim carries, in the same PR: the seam, the marker, the handover file, the contract test, and a BETTER PRACTICE FYI on the team's ACK log saying it departs from "the service owns this". A reviewer blocks an interim PR missing the handover file, the marker or the seam contract test (the `adversarial-review` checklist carries this line).

## The handover record

One file per interim at `docs/handovers/<slug>.md`. The id is `hov:<service>-<slug>`; the marker is `INTERIM(<id>)`. Every field is required.

```yaml
---
id: hov:billing-api-invoices            # hov:<service>-<slug>; <slug> is the file name
service: billing-api                    # the owner we are waiting for
needs: [ifc:billing/invoices#Create, ifc:billing/invoices#Void]   # interface part ids: ifc:<ctx>/<name>#<Part>
interim_seam: src/billing/client.ts     # the one module that holds the interim
marker: INTERIM(hov:billing-api-invoices)  # grep-able string at the top of every interim file
trigger: billing-api publishes a runtime exposing every part in `needs`   # observable, not "when ready"
owner_plan: plan:2026-12-01-invoices
replace_steps: plan:2026-12-01-invoices#step-4   # written now, marked Future until the trigger fires
data_to_migrate: none                   # or the tables and how they move
delete_on_replace: [src/billing/client.ts, BILLING_DIRECT_KEY]
keep_green: [tests/billing-seam.contract.test.ts]   # passes before and after the swap
review_by: 2027-03-01                   # an open handover past this date fails the check
status: open                            # open | triggered | replaced
---
```

Then prose: why the interim, what the seam's contract is, anything the swap must watch.

`needs` entries are interface part ids (`ifc:<ctx>/<name>#<Part>`) so an interface registry can tell when every needed part is published.

## The check

```bash
python3 -B .claude/skills/handovers/scripts/check-handovers.py            # from the repo root
python3 -B .claude/skills/handovers/scripts/check-handovers.py --root DIR --today 2027-01-15
python3 -B .claude/skills/handovers/scripts/check-handovers.py --format json
```

Wire it into the repo's lint script or CI (for example a `lint:handovers` npm script, or a CI step). `-B` keeps Python from writing bytecode beside the skill. Standard library only, Python 3.9+; it writes nothing to disk.

It lists every open handover with its `review_by` and `trigger`, and fails (exit 1), each failure naming its fix, when:

| Failure | Fix it names |
|---|---|
| An `INTERIM(hov:…)` marker anywhere in the repo names no handover file | add `docs/handovers/<slug>.md` with that id, or remove the marker |
| An open or triggered handover has no marker in its `interim_seam` (or the seam file is gone) | add the marker comment at the top of the seam, or fix the path |
| `review_by` has passed on an open handover | re-check the trigger with the service owner and set a new date, or replace the interim |
| A field is missing or empty, a list field is a scalar, `status` is unknown, `review_by` is not a date | the field and its expected shape |
| A `needs` entry is not an `ifc:<ctx>/<name>#<Part>` id | rename it to the part id the service publishes |
| `id` does not equal `hov:<service>-<file name>`, or `marker` is not `INTERIM(<id>)` | the exact value to set |
| A handover says `replaced` but its marker is still in the code | delete the interim and its marker |

Files are found with `git ls-files -co --exclude-standard` (tracked plus untracked, ignored files skipped) in a git checkout, else by walking the tree (skipping `.git`, `node_modules`, build output). The handover directory and this skill's own directory are not scanned for markers, since they quote markers on purpose. Exit 2 is a usage error.

`--format json` prints `{root, today, open, handovers, failures}` for one repo. That is the seam for a later cross-repo ledger, which reads each repo's JSON; this skill does not build the ledger.

## Tracking

- **One Tracker row per handover**, titled with the plan's replace-step id (the `replace_steps` value, for example `plan:2026-12-01-invoices#step-4`), never `HANDOVER: <id>`; Source Link = the handover file. The row stays parked (Backlog) until the trigger fires; the replace step in the plan stays marked Future until then.
- **When the service ships**, the service side signals the consumer: an ACK-log line (the team's coordination log) plus a T3 send (direct thread message) to the consuming repo's traffic cop. That cop un-parks the replace step. The service-side signal is never a Tracker Status flip.
- The consumer's plan points at the service's owner plan, so the service's author can see the waiting consumer.

## Replacing the interim (when the trigger fires)

1. Un-park the Tracker row; drop the Future label from the plan's replace step; set `status: triggered`.
2. One PR repoints the seam at the service, deletes everything in `delete_on_replace`, migrates `data_to_migrate`, keeps `keep_green` passing, and removes every marker.
3. Set `status: replaced`; close the Tracker row. The check now finds no marker and no open handover for it.

<!-- feedback-loop:begin -->
## Feedback

If the `feedback-loop` skill is installed, use it to improve this skill over time:

- When this skill's own instructions cause rework, a wrong default, a missed case or a needless
  pause, log it as it happens: subject `skill:handovers`, with the phase or section at fault and the
  concrete fix to these instructions.
- When the project's own process causes friction during this skill's work (for example a flaky
  or slow CI job, a test that missed a regression, a plan that was wrong about the code), log it
  as subject `process:<project>` with `--area <ci|test|plan|review|deploy|dev>`.
- At the end of a run, check `skill:handovers`; if a review is due, make the feedback-loop offer.

If `feedback-loop` is not installed, ignore this section.
<!-- feedback-loop:end -->
