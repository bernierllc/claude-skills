# Routed guard findings: one batch for review-gate 3.9.5 and pr-merge-flow 1.6.6

Status: planned, no code. Owner: the claude-skills cop (`Traffic Cop · agents-environment-config`, MATT-23), who delegates the authoring. Priority: P1 for items 1 and 2, P2 for the rest. ETA: plan merged 2026-11-29; review-gate 3.9.5 and pr-merge-flow 1.6.6 PRs open by 2026-12-02. Tracker: the `PLACE:` row named in `plans/ROADMAP.md`.

## Why

Eleven findings were routed to this repo on the ACK log (Program Cop direction on work:cs-routing-status, 2026-11-29). A read-only verifier reproduced each against `origin/main` (2a0c478) in a throwaway copy. Two are P1 (a guard allows what it must deny), seven are P2 (false blocks or a failed-closed edge), two are not findings. Each one is a defect in a script the repo ships, so each gets fixed at its source here, not patched in the repos that vendor it.

## Incumbent check

Every fix edits an existing function in `pr-guard.py` or `merge-guard.py` or the review-gate scripts and workflow. None adds a module. Where a helper already exists the fix reuses it: `payload_cwd` in `pr-guard.py` follows the order `merge-guard.py` already uses; `drop_text_args` and `TEXT_FLAGS` already exist and gain the missing forms; `ok_404` already exists and takes a tuple.

## Findings, verdicts and fixes

| ACK comment | Where | Verdict | Fix |
|---|---|---|---|
| 7243153089 (and 7245110284) | `check-security-scan.py`, `doctor-review-gate.py`: branch read with an unencoded slash | Real, P2 | Shipped as review-gate 3.9.4 in PR #174; re-vendored by the fleet sweep. |
| 7243344988 | `merge-guard.py:3949`: the local security lane runs first and the default-branch bytes are compared only after a non-zero exit, so a local lane that exits 0 is allowed | Reproduced, P1 | Fetch and compare the default-branch lane bytes before accepting exit 0, or run the fetched copy. Test: a tampered local lane that exits 0 is denied. |
| 7242803516 | `pr-guard.py:1360`: `payload_cwd` reads `dir_path`, `workdir`, top-level `cwd` only | Reproduced, P1 for harnesses that send `tool_input.working_directory` or `tool_input.cwd` | Append `inp.get("working_directory")` and `inp.get("cwd")` in `merge-guard.py`'s order. Test per payload shape. |
| 7242686770 | `pr-guard.py:957/:830`: `ok_404` accepts one 404 message | Partly, P2, only for a red advisory check | Accept both ("Branch not protected" and "Required status checks not enabled") as a tuple. |
| 7245075550 | `pr-guard.py:1141/1257`: `ENV_SETTERS` matches in non-command positions (`gh pr merge export`, `--body-file export`, `-F export`) | Partly, P2 | Apply `ENV_SETTERS` to the command word only; add `-F` and `--body-file` to `TEXT_FLAGS`. |
| 7245092165 | `pr-guard.py:1151`: `drop_text_args` misses attached `-tVALUE` and `-bVALUE` | Reproduced, P2 | Handle the attached short-flag forms. |
| 7245150282 | `pr-guard.py:1233`: `gh pr create --title 'Fix GH_REPO handling during merge'` is blocked | Reproduced, P2 | Require `pr\s+merge`, or run `selector_risk` only when `merge_calls()` is non-empty. Also the `<<` case at `:1241`: test whether `strip_comments_and_heredocs` changed the command. |
| 7247308043 | `merge-guard.py:2211`: `--subject 'let PATH include the toolchain'` is denied by `_ARITH_OPEN_RE` | Reproduced, P2 | Scan the tokenised command with `--subject` and `--body` values dropped. Also `:2507`: use `[^\]\n;]*` in `_APPEND_ASSIGN_RE` so the message does not span statements. |
| 7247308043 (workflow half) | `review-gate-security-refresh.yml:71`: a mint-step failure on a push skips the re-fire step | Reproduced, P2, fails closed | `continue-on-error: true` on the mint step plus a warning; update `test_security_lane.py` lines 836 to 843. |
| 7247534250 | `check-review-gate.py:554`: the message says "whole first line" but a bare `not-a-finding:` does not match `_CLOSING_TOKEN` | Real, P2 (message) | Say `not-a-finding: <reason>` in the failure text. Test pins the wording against the regex. |
| 7245385854 | The `review:refresh` label is "not created" | **Not a finding.** Probed 2026-11-29: the label exists in claude-skills, and `POST /issues/<n>/labels` creates a missing label (probe label created and deleted). | Reply with the evidence. A repo-specific gap, if any, belongs to that repo's cop. |
| 7243095224 | forged-detector tests have two owners: the review-gate installer and aec's hand-copied tests | Real, ownership | Owner: the aec cop with the claude-skills cop; the aec copy is replaced by the installer's own test pull, so there is one source. Filed as a separate aec plan step, outside this batch's code. |

## Design

- **Two versions, two PRs, one owner.** `pr-guard.py` and `pr-merge-flow` items go in pr-merge-flow 1.6.6. `merge-guard.py`, the lane fetch, the refresh workflow and the closing message go in review-gate 3.9.5. Each PR is one push per review round.
- **Tests first.** Every row gets a test that fails on `main` and passes with the fix, and the fail-without-fix run is recorded in the PR body.
- **Mirrors.** Scripts mirrored at the repo root `scripts/` stay byte-identical (`test_this_repo_mirrors_are_byte_identical`).
- **Re-vendor.** After each release, the 33-repo sweep in `review-gate-stale-vendor-fleet.md` carries the new bytes.

## Done when

- Both PRs are merged through the cop with the gate green.
- Each row has a closing ACK reply with the merge SHA.
- No finding above reproduces against the released scripts.

## Not in this batch

The root-fence guard half ([registry fence](2026-11-23-pr-merge-flow-registry-fence.md), steps F1 to F4) keeps its own plan and schedule.
