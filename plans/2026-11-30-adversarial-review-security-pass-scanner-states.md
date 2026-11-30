# adversarial-review security pass and scanner states, claude-skills half (P13)

Status: planned. Owner: claude-skills cop (skill text, lane tests, doctor, upgrade notes). Tracker: none was given for this item, and none is invented here; the project-manager assigns one (Owner project-manager). Source: friction review 2026-11-30 (security-pass requirement under P12/P13) and the aec half, `plans/2026-11-30-local-security-gate-and-prune-holds.md` in `bernierllc/agents-environment-config` (PR #208, commit 6c12439; its item 7 says "the claude-skills half: the security pass of adversarial-review is planned and merged in claude-skills", and its done-when requires this change merged).

Related plans: `2026-11-22-security-scan-osv-include-resolution.md` (what the scanner itself resolves; this plan does not change it), `2026-11-22-nevar-security-review-rollout.md` (the lane and its freshness), and P12, `2026-11-30-adversarial-review-one-primary-reviewer-design-reset.md` (which defines the security pass inside the review round; this plan makes the states and the rollout safe).

## Problem (root cause)

1. **adversarial-review has no security pass.** Its only mention of security is the line on disabled review events. The enforced security check is the Security Scan lane in review-gate (3.3.0+), and the review loop never tells the author what the lane's results mean or who acts on each.
2. **The lane's states are not named as owner-bearing states in one place.** `scan.py` emits four outcomes (`passed`, `not-applicable`, `findings`, `scanner-error`) and the lane fails closed on anything else, but the reasons a scan can be unavailable (scanner crashed, scanner timed out, a hosted service refused or ran out of quota) all risk reading as the same "unavailable". Unavailable must never read as clean, and a hosted-service refusal is not a scanner crash: different owner, different fix.
3. **No "vendor-quota" state exists anywhere.** Grepped 2026-11-30: `scan.py`'s `OUTCOMES` has exactly the four above, the lane's notice regex is `outcome=(passed|not-applicable|findings|scanner-error)`, and there is no hosted-scanner code in this repo (`grep -ri snyk` over the skills returns nothing). The aec plan requires a hosted scanner to emit its own distinct outcome; today any such scanner would have to be wedged into `scanner-error` or `passed`. Snyk stays off; this plan only guarantees the contract that keeps a future hosted scanner from folding in.
4. **Activation is enforcement and the rollout story is unwritten.** The lane turns on when the default branch carries `.github/workflows/review-gate-security-scan.yml`, and from that moment it fails the gate; there is no advisory mode. Adopters need to know that before they merge the marker.

## Correct fix

### Scanner states (the contract)

| State | Meaning | Gate result | Owner who acts |
|---|---|---|---|
| `passed`, `not-applicable` | Scan completed on this head, nothing to report (or nothing in scope) | Pass | none |
| `findings` | Scan completed and found issues | Fail | PR author fixes or records an exception |
| `scanner-error` | Scan did not complete or could not be trusted (crash, timeout, capped file list, unreadable listing) | Fail, never clean | Merge owner (the repo's cop) re-runs or escalates to the scanner's maintainer |
| hosted-service refusal (quota, auth, outage) | A hosted scanner could not run for a vendor-side reason | Fail, never clean | Spend owner (renews quota or decides) |

Rules:

- **Unavailable scanning is never clean.** Missing notice, stale notice, unreadable listing and every non-passing outcome fail. The lane already does this (exit 2 on an unreadable listing is "Ambiguous, fail closed"); the work is to pin it.
- **The three failure states stay distinct** in the lane's output: the message names `findings`, `scanner-error` or the vendor state, never a shared "scan failed", so each owner sees their own action.
- **A hosted scanner gets its own outcome token** in the notice regex and in `PASSING`'s complement, with a test that it can never satisfy `PASSING` and never be rewritten to `scanner-error`. Snyk or any hosted scanner remains off; no workflow, secret or dependency for one ships here.

### The security pass in the review loop

Defined in P12 (the concurrent `nevar-security-review` specialist on trust-sensitive diffs, advisory). This plan adds the state mapping to that section: the author reads the Security Scan check's outcome, not the specialist's prose, to know whether the lane is clean, and the skill names who owns each non-passing state from the table above. Body "Security review:" lines stay advisory, as in the lane today.

### Safe shipping to adopters

The lane's activation is the marker file on the default branch, and activation is enforcement: no advisory mode exists and none is added. So the change must not turn anything on by itself.

- **Version.** `review-gate` bumps for any lane, doctor or template change (SKILL.md and `hooks.json` match); `adversarial-review` bumps for the pass wording (done in P12 or here, one owner, see P13-5). `python3 scripts/generate-manifest.py` and a committed manifest.
- **No silent behaviour change.** A repo without the marker sees no difference. A repo with the marker already fails closed on every non-passing outcome, so pinning that does not tighten it. Any change that does tighten a repo with the marker (for example a new failure message path that was previously exit 0) is called out in the PR and the upgrade note before merge, or does not ship.
- **Upgrade note.** `review-gate/SKILL.md` gets an "Upgrading to X" entry that says: activation is enforcement; adding `review-gate-security-scan.yml` to the default branch turns the lane on for every open PR (each needs a fresh run, check h); rollback is deleting the marker, and the emergency path when the gate must be relaxed is a ruleset relaxation by the repo owner, as the aec plan records. It names the three states and their owners.
- **Doctor check.** Extend `doctor-review-gate.py` (which already warns when `review-gate-security-refresh.yml` is missing or differs once the marker exists, lines ~208-215) with: when the marker exists, report as OK or WARN each of the scan workflow present and matching the skill, the refresh workflow, and the Security Refresh App secrets configured (name check only, never a value). When the marker is absent, print one line saying the lane is off and what turning it on does. The doctor never errors on an absent lane.

## Affected surfaces (grepped 2026-11-30)

- `adversarial-review/SKILL.md` (no security pass today), `nevar-security-review/SKILL.md` (lines ~91, ~167: severity and inline publisher hand-off).
- `review-gate/scripts/check-security-scan.py` (checks (a)-(h); notice regex; `PASSING = {passed, not-applicable}`; failure messages `reported <outcome>` and "concluded X with outcome Y: treated as a scanner error"; `refresh()` ~line 412).
- `review-gate/scripts/doctor-review-gate.py` (~208-217), `review-gate/scripts/install-workflow.py` (`--force` re-vendors).
- `review-gate/templates/review-gate.yml` (lane step; marker and script listing), `review-gate-security-refresh.yml`.
- `nevar-security-review/templates/security-scan/scan.py` (`OUTCOMES`; timeout and capped file list produce `scanner-error`).
- Tests: `review-gate/tests/test_security_lane.py`, `test_doctor_gate_producer.py`, `test_install_workflow.py`, `test_no_maintainer_defaults.py` (pins parts of SKILL.md).
- `review-gate/SKILL.md` ("Upgrading to ..." notes; lane section ~line 225), `README.md`, `skills-manifest.json`.

## Steps

- **P13-1: pin the states.** In `test_security_lane.py` add tests that: each of `findings` and `scanner-error` fails with a message naming that state (and not the other); a missing, stale or unreadable notice fails and is never reported as passed; `PASSING` is exactly `{passed, not-applicable}`; an unknown outcome token fails closed. Run them against the current code first; fix the lane only where a test fails.
- **P13-2: reserve the hosted-scanner outcome.** Add one distinct outcome token for a hosted-service refusal to the notice regex and the lane's message table, mapped to the spend owner, never in `PASSING`. Add a test that it fails the lane, is named in the message, and cannot be coerced to `scanner-error`. Do not add a scanner, a secret or a workflow for any hosted vendor, and keep Snyk off (a test that the shipped templates contain no hosted-scanner invocation, so the contract is pinned without enabling anything). If the matching change in `scan.py`'s `OUTCOMES` is needed so the producer and the checker agree, make it in the same PR and keep a parity test between the two lists.
- **P13-3: doctor.** Add the lane-state reporting above to `doctor-review-gate.py` with tests in `test_doctor_gate_producer.py`: marker present and everything matches (all OK); marker present and the refresh workflow missing (WARN, existing behaviour kept); marker absent (one informational line, exit code unchanged).
- **P13-4: upgrade note and activation guidance.** Write the "Upgrading to X" entry and a short "Turning the lane on" paragraph in `review-gate/SKILL.md`; extend `test_no_maintainer_defaults.py` or add a test asserting the note names enforcement, the rollback (delete the marker) and the three owners.
- **P13-5: security-pass wording.** If P12 has merged, add the state-to-owner mapping to its "Security pass" section; if not, land both in the one skill edit and say so in the PR (one owner for the adversarial-review text, to avoid two edits to the same lines). Bump `adversarial-review` once.
- **P13-6: coordinate with the aec half.** Post the FYI to the ACK log naming this plan as the claude-skills half, so the aec plan's done-when ("the matching adversarial-review security pass merged") has a link. Do not edit the aec plan from here.

## Done when

- The `adversarial-review` security pass and the review-gate lane/doctor/upgrade-note changes are merged with version bumps, a committed `skills-manifest.json`, and green CI.
- Tests prove: unavailable scanning, a stale notice and an unknown outcome all fail; `findings`, `scanner-error` and the hosted-service state fail with distinct messages naming their owners; the hosted-service token is never in `PASSING`.
- `grep -ril snyk review-gate nevar-security-review adversarial-review` shows no workflow, secret or invocation for a hosted scanner (only the guard test's string, if any).
- A repo without the marker behaves byte-for-byte as before (existing lane tests unchanged and green).
- The upgrade note and doctor output tell an adopter, before they add the marker, that activation is enforcement and how to roll back.
- The aec plan's done-when can cite the merged PR for this half.

## Risks

- **Tightening a live repo by accident.** Mitigated by the "no silent behaviour change" rule: any path that turns a previous pass into a fail is listed in the PR and the note or removed.
- **Producer and checker outcome lists drift** (`scan.py` vs the lane). Mitigated by the parity test in P13-2.
- **Reserving a token nobody emits yet** is a small contract with no consumer. It is kept because the aec plan requires hosted refusal to be distinct and the cheap time to pin that is before any hosted scanner exists; if the aec plan drops hosted scanning, remove the token with that plan.
- **Doctor noise.** The lane-off line is informational and never changes the exit code.

## Not in scope

- Enabling Snyk or any hosted scanner; adding scanner workflows, secrets or dependencies.
- What the scanner scans or resolves (`2026-11-22-security-scan-osv-include-resolution.md`), the freshness window, config digests or Security Refresh triggers (rollout plan, P11d).
- An advisory mode for the lane (activation stays enforcement).
- Local pre-push gating and prune holds (the aec plan).
- The reviewer shape and the design reset (P12).
