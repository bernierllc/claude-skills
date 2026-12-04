# Handovers skill: lint interim builds until the owning service ships them

Status: HOV-1 and HOV-2 implemented in this PR (handovers 1.0.0, adversarial-review 2.8.0, review-gate 4.0.1). HOV-3 is a later step, not started.
Work: `work:interim-handover`. Source: the accepted proposal "build now behind a seam, hand over when the service ships" and its ruling on the platform-ops ACK log (issue #218, comment 7400201337), whose four changes override the proposal: `needs` is a list of `ifc:<ctx>/<name>#<Part>` ids; the service-side signal is an ACK-log line plus a T3 send to the consumer's cop, never a Tracker Status flip; the Tracker row is titled with the plan's replace-step id; the example `review_by` is 2027-03-01.

## Why

A consuming repo may build an interim in place of a service that has not shipped the part it needs, but only if the interim can be found and is replaced when the service ships. Prose cannot guarantee that ("remembering is a failure mode"). A lint each consuming repo runs in CI makes an unregistered or overdue interim fail loudly, naming the fix.

## Incumbents checked

- No skill in this repo reads `docs/handovers/` or `INTERIM(` markers (grep, 2026-12-04).
- `adversarial-review` is the reviewer checklist; it gains the blocking line rather than a new review skill.
- The service-side trigger lookup is built by the hub author through the interface registry, not here.

## Steps

- **HOV-1** `handovers` skill: `SKILL.md`, `scripts/check-handovers.py` (stdlib, no bytecode, writes nothing), fixture tests for every failure mode in real temp dirs, CI step, README entry, manifest regenerated.
- **HOV-2** `adversarial-review` checklist line: an interim PR with no handover file, marker or seam contract test is a blocking P1; `review-gate/tests/test_adversarial_review_shape.py` pins the clause with two mutations.
- **HOV-3 (Future)** cross-repo ledger: one generated page built from each repo's `check-handovers --format json`. Not built here; the JSON output is the seam.

## Done when

The PR is merged, `aec install skill handovers` installs it, and a DONE line with the PR and sha is on the ACK log.
