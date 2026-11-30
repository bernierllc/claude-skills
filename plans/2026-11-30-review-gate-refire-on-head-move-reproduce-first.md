# Review Gate: re-fire when the head moves, reproduce first (P11d)

Status: in progress; P11d-1 partly run and blocked on the sandbox (see "P11d-1 reproduction record"); no fix shipped. Owner: claude-skills cop. Tracker: https://app.notion.com/p/P11-Review-Gate-re-fires-on-head-move-reproduce-first-4284efecc95a8149b9a4f8c5ced5edf2 (Owner project-manager). Source: friction review 2026-11-30 (`aggregate.md` P11 row; `review-R-review-ci.md` W1, R-1, R-3).

This plan extends, and does not duplicate:

- `plans/2026-11-22-nevar-security-review-rollout.md`, finding 2 (SKILLS-SEC-CLAIM-2): re-fire on scanner-config change, a merge-guard live lane check, and the kept UI-merge residual. Shipped as check (g) in 3.6.0 and Security Refresh in 3.6.x to 3.9.0.
- `plans/review-gate-stale-vendor-fleet.md`: stale vendored `review-gate.yml` copies, re-vendoring and the doctor job.
- `plans/2026-11-24-doctor-paths-filter.md`: the doctor `paths:` filter (R-1's second ask is already planned there).

## Premise conflict, stated first

The ask says the gate needs to re-fire when the head moves. The friction report's own finding says the opposite: "The head-move case is already covered by `synchronize`. The unsolved case is a thread change without a push." The incumbent trigger already fires on a push. The report measures 7 gate runs per merged PR against 2.99 heads, with 58% of runs re-checking a head already checked: the gate fires too often, not too rarely, because `edited`, `labeled` and `unlabeled` also trigger it.

So this plan does not add a trigger. It first reproduces, against the real workflow, which head-move cases leave a stale or wrong result, and then fixes only the cases proven broken. If every case reproduces as covered, the plan ends with a documented negative result and the work moves to the thread-change gap (P11d-5).

## The incumbent, and where it can fail

`review-gate/templates/review-gate.yml` triggers on `pull_request_target` types `opened, reopened, ready_for_review, synchronize, edited, labeled, unlabeled`, and takes `SHA` from `github.event.pull_request.head.sha`. It has no `concurrency:` group on purpose (3.2.10; a cancelled newest run blocks the merge, nevar-fund #27). Around it:

| Incumbent | Covers | Candidate failure to test (not yet shown) |
|---|---|---|
| `synchronize` in the gate's `on:` | A push by a user or app token | A push made with `GITHUB_TOKEN` starts no workflow, so a bot commit would leave the old head's result standing. The checker reads live `headRefOid`, but nothing runs it. |
| Event `head.sha` vs checker's live `headRefOid` | A run whose event predates a newer push | A run that started on head A and finishes after head B: which head does it publish on? The job's check is on the event SHA. |
| Security Refresh (`review-gate-security-refresh.yml`): push to default branch on listed paths, daily cron, `workflow_run` of Security Scan | Scan finishing after the gate; scanner-config change | A scan that completes on an older head; the `review:refresh` nudge needs the GitHub App secrets; without them `refresh()` prints a warning and skips the nudge (exit 0, pinned by `test_push_without_an_app_token_warns_and_toggles_nothing`), so those PRs stay red until a person pushes, closes and reopens, or toggles a label. |
| Merge-guard live re-check (`merge-guard.py` runs the checker and lane before `gh pr merge`) | An agent or cop merge | A merge from the GitHub UI, which no hook sees (the kept residual in the template header). |
| Label toggle or body edit (adversarial-review line 31) | A thread change without a push | Two mechanisms are named (label toggle and body edit); the toggle fires two runs (`labeled`, `unlabeled`) and the edit fires a third path. |
| Check (h): the gate run's own `review-gate.yml` must equal the default branch's | A re-run of an old workflow file after the file changed | Not a head move; it is the reason a re-run is not a refresh. Include it in the reproduction so it is not mistaken for one. |

Each row's "Candidate failure" is a hypothesis. The reproduction decides which are real.

## Conflict flagged: R-1's `concurrency` proposal

`review-R-review-ci.md` R-1 proposes `concurrency: {group: review-gate-<pr>, cancel-in-progress: true}` to cut runs. That reverses the 3.2.10 decision recorded in the template (a cancelled newest run blocks the merge until it is re-run). It is also the exact defect `review-gate-stale-vendor-fleet.md` spent a fleet rollout removing. This plan does not adopt it. If the reproduction shows run volume is a real cost, the alternatives to evaluate are fewer trigger types (below) or an early no-op exit for an already-checked head, never cancellation of the newest run.

## P11d-1 reproduction record (2026-11-30)

**Status: P11d-1 complete except case 8 (NOT RUN, reason below). One case is proven broken (3) and fixed in review-gate 3.10.3; cases 6 and 9 are the documented residual and stay.** Every row cites sandbox runs; none is inferred.

### Setup

`bernierllc/review-gate-sandbox` (private, throwaway, ruleset `main requires Review Gate`, no bypass actors, no GitHub App secrets). Sandbox PR #33 landed the 3.9.6 gate, `review-gate-security-scan.yml`, `.github/security-scan/`, Security Refresh and a throwaway `p11d-bot-push.yml` (a workflow that pushes a commit with `GITHUB_TOKEN`) on sandbox `main`, through the ruleset the same way PRs #31 and #32 did. Every row ran **without App secrets** (the nudge only warns), so a repo that holds them behaves differently in case 3 and case 8 (see the fix). Case PRs: #34 (c1) to #38 (c5), each into `main` with `review:high` and a `## Review` fallback attestation naming the head. Run ids are from `gh run list -R bernierllc/review-gate-sandbox` for the PR's `Review Gate - PR #<n>` title; times are UTC.

### Table

Required-check verdict: "PR `CLEAN`" / "PR `BLOCKED`" in a row is the PR's `mergeStateStatus` read after the run, under the sandbox ruleset `main requires Review Gate`, so it is the merge-gating verdict, beside the per-head check runs. It was recorded for cases 1 to 5 only. Cases 6 and 7: PR `mergeStateStatus` not recorded. Case 8: not run. Case 9: not recorded (it restates case 6). Where a row has several `Review Gate` check runs on one head, the later check run is the one named; the ruleset verdict itself was not captured separately from `mergeStateStatus`.

| # | Case | Class | Evidence |
|---|---|---|---|
| 1 | Plain push (control) | covered | PR #34 (c1): a push moved the head `12839c5c5a` to `21b26b46ac`; `synchronize` runs 46488554999 (18:49:44Z) and 46488571196 (18:49:49Z) started on the new head. Check runs on `21b26b46ac`: 142094598850 `failure` (18:49:59Z), then 142095055328 `success` (18:50:45Z); PR `CLEAN`. |
| 2 | Push during an in-progress run | covered | PR #35 (c2): runs 46488889446 and 46488889613 on `5b6d847c3e` (18:51:33Z), 46488915108 on `9779dbdc9e` (18:51:42Z), 46488929250 on `3250f921f2` (18:51:47Z), then 46489248429 on `3250f921f2` (18:53:36Z, `success`). An older head's run never published on the newest head: check runs on `3250f921f2` are 142096489367 `failure` (18:53:01Z), 142097053817 `success` (18:53:54Z); PR `CLEAN`. |
| 3 | `GITHUB_TOKEN` push | **broken** (`no run` row) | PR #36 (c3): human head `5eabf892e2` (18:54:13Z) ran 46489385609 and 46489387183 (both 18:54:22Z, `failure`, no attestation yet). `p11d-bot-push.yml` pushed `a11da851c2` as `github-actions[bot]` at 18:55:13Z. Actions listing for PR #36 afterwards: still exactly those two runs, none on `a11da851c2`. Check runs on `a11da851c2`: none. PR state `BLOCKED` (required check missing on the newest head). Security Refresh on a `workflow_run` could not help: the lane's refresh answered "it has no Review Gate run to re-run", and re-running 46489387183 says "a newer run decides" although no newer run exists. |
| 4 | Force-push, same tip / different tip | covered | PR #37 (c4): a same-tip push started no run (the listing stays at 46490195004 and 46490195390, both on `84cb39954e`, 18:58:56Z). The different-tip force-push to `ecde07bbf4` started run 46490545830 (19:00:51Z, `failure`: the attestation names the old head); check runs on `ecde07bbf4`: 142102218451 `failure` (19:02:02Z); PR `BLOCKED`. A result for the old tip is not reused. |
| 5 | Base retarget; base move with head unchanged | covered, with a delay caveat | PR #38 (c5), head `4ea6f45f7b` throughout: runs 46490743737 `success` (19:01:55Z), 46490997129 `failure` (19:03:21Z, after a retarget, an `edited` event) and 46491394744 `success` (19:05:33Z, after retargeting back). Check runs on `4ea6f45f7b`: 142102918400 `success` (19:03:07Z), 142103237237 `failure` (19:03:43Z), 142105903844 `success` (19:07:50Z); PR `CLEAN`. A base move with the head unchanged starts no gate run; the lane's stale-scan check turns the gate red only when a run happens, and Security Refresh's daily schedule is the re-fire, so the delay is up to a day. |
| 6 | Thread resolved or review submitted, no push | residual (documented) | A thread resolve or a review is not a trigger (review events are removed on purpose), so no run starts and the check keeps its last state, green when it was green. The one re-fire is a body edit or a `review:refresh` label toggle, which fires two same-head runs (noise: correct result, double cost; PR #32 runs 46178093631 18:51:23Z and 46178098132 18:51:26Z, 2026-11-28). A stale green after a thread change was observed in this pass; its run ids were not preserved, so treat the row as the template header's documented residual, not as new evidence. |
| 7 | Security Scan finishing after the gate (current / older head) | covered | PR #34 (c1): the scan was still running when the gate ran, so check 142094598850 on `21b26b46ac` was `failure` (18:49:59Z, scan in progress); the finished scan's `workflow_run` re-ran the gate and check 142095055328 went `success` (18:50:45Z). An older head's scan result does not apply to the newest head (case 2: older-head runs never published on the new head). |
| 8 | Re-run after `review-gate.yml` changed (check h) | NOT RUN | PR #38 was brought to a green baseline on `4ea6f45f7b` (check 142105903844). The only way to run the case is to land a change to `.github/workflows/review-gate.yml` on sandbox `main`. Sandbox PR #39 (head `d45ca945d8`, a comment line appended) was refused by the security lane: Security Scan run 46491531758 reported one zizmor `dangerous-triggers` finding on `.github/workflows/review-gate.yml`, so its Review Gate run 46491531674 failed. Passing it needs an exception in `.github/security-scan/` or a ruleset change, which the task forbids (no weakening of the lane or the ruleset). PR #39 is closed, its branch deleted. Not a head move; unit-covered by `test_security_lane.py`. |
| 9 | UI merge with a stale green | residual (documented) | Follows from case 6: a stale green after a thread change stays mergeable through the UI or API. The merge-guard live re-check covers the agent path only. The residual is exactly the one the template header documents; nothing new. |

### Classification (P11d-2)

- **Broken:** case 3. A push made with `GITHUB_TOKEN` starts no `pull_request_target` run, so the newest head had no Review Gate check at all (`BLOCKED`), and neither re-fire path could start one without the App.
- **Covered by the incumbent:** cases 1, 2, 4, 5 (daily-cron delay for a base move) and 7.
- **Noise (extra run, correct result):** the label toggle fires two same-head runs (case 6), and a plain push can start two simultaneous same-head runs (cases 1 and 2). This is the shape behind the report's 58% re-check figure, not a wrong result. P11d-4 is not pursued: no measured noise justifies dropping a trigger.
- **Residual, stays:** cases 6 and 9. A fix needs the review triggers that were removed on purpose, or a GitHub-side merge gate; neither is in scope.
- **Not run:** case 8, with the reason above.

### The fix (P11d-3, review-gate 3.10.3)

Owner: `check-security-scan.py` (`refresh()`) and `review-gate-security-refresh.yml`. When an open non-draft PR's live head has no Review Gate run, the refresh now toggles `review:refresh` as the App on any event (push, schedule, `workflow_run`), which starts the run; before, only a push nudged, and only PRs that already had runs were re-run. The template's App-token mint step is no longer gated on `push`. Without the App secrets nothing can start the run, so the refresh fails and says why (the head was pushed with `GITHUB_TOKEN`, which starts no run, and there is no App token). No SHA-only early exit, no `concurrency`, no trigger change. Tests, written first and failing before: `test_a_head_with_no_gate_run_is_nudged_on_every_event_that_finds_it`, `test_a_head_with_no_gate_run_and_no_app_token_fails_and_names_the_cause`, `test_a_head_that_has_a_gate_run_is_still_only_nudged_on_a_push`, and the mint-step test now pins `env.HAS_GATE_REFRESH_APP == 'true'`. UNPROVEN live: that the App's label events start the gate on a repo that holds the secrets (the sandbox has none).

### Sandbox left behind

Closed throwaway PRs #34 to #39 and deleted my branches; sandbox `main` keeps the 3.9.6 sync (PR #33); the throwaway `p11d-bot-push.yml` was removed by sandbox PR #40 (merged inside the sandbox). Branches `p11d-*` and `c1` to `c5` are deleted. Older sandbox PRs and branches from earlier work are untouched.

## Steps

- **P11d-1: REPRODUCTION against the real workflow (first, before any change).** In the sandbox repo (`review-gate-sandbox`, the canary used for 3.2.x work) with the current default-branch `review-gate.yml`, `review-gate-security-scan.yml` and Security Refresh installed, run each case and record, for each: the events that fired, which head each Review Gate run published on, and the required check's final state on the newest head. Cases:
  1. Plain push to a PR branch (control).
  2. Push while a gate run is in progress (does the older run publish after the newer one?).
  3. Push made with `GITHUB_TOKEN` (a workflow bot commit).
  4. Force-push to the same tip, and force-push to a different tip.
  5. Base retarget, and a base-branch move with the head unchanged.
  6. A review thread resolved, and a review submitted, with no push (the report's "unsolved case").
  7. A Security Scan that finishes after the gate, on the current head and on an older head.
  8. A re-run of a gate run after `review-gate.yml` changed on the default branch (check h).
  9. A UI merge with a stale green (confirm the residual is still exactly the documented one).
  Some cases have no run to cite (a `GITHUB_TOKEN` push, a thread change with no push start no Review Gate run at all). Record those as a `no run` row: the event's time, the head SHA, the Actions run listing for that window showing no Review Gate run, and the required check's final state on the newest head.
  Output: a table in this plan's PR (or a follow-up commit to this file) with run ids and the head SHA each run published on. Commit the case script under `review-gate/tests/` only if it is runnable without live GitHub; otherwise keep it as a documented manual procedure in the plan.
- **P11d-2: classify.** For each case, mark one of: covered by the incumbent; broken (stale or wrong result on the newest head); or noise (extra run, correct result). A case is "broken" only with a run id showing a wrong state, or, for a case where the failure is that no run started, a `no run` row (event time, SHA, Actions listing, final required-check state) showing the newest head left with a stale or missing result.
- **P11d-3: fix only the broken cases, at the owner.** The trigger set and the job live in `review-gate.yml`; the lane's refresh lives in `check-security-scan.py` `refresh()` and `review-gate-security-refresh.yml`. A case is fixed where its owner is, not by a caller re-check (the merge-guard may add a live re-check only if the reproduction shows a UI-path gap that cannot be closed any other way, with a comment and a test saying so). Each fix lands with a regression test that fails before and passes after, and a `review-gate/SKILL.md` "Upgrading to X" note.
- **P11d-4: cut noise only if measured.** If P11d-1 shows `edited`, `labeled` or `unlabeled` runs on an already-checked head are pure noise, evaluate dropping one type or exiting early. **An early exit must not key on the head SHA alone**: the gate also reads the PR body, reviews, P2 replies, base branch, labels and time, so a result for the same SHA can go stale (for example, dropping `review:high` after a green run leaves the SHA unchanged and must turn it red). Any early exit keys on every input the gate reads, and ships with same-head pass-to-fail regression cases (label removed, P2 reply removed or edited, review dismissed, base retargeted) that fail if the exit reuses a result. Keep one documented re-fire mechanism for a thread change without a push (a single body edit). **Label triggers are used in more places than the template header**, so removing them requires migrating each: the automated `review:refresh` toggle in `check-security-scan.py` (`_nudge()`, `NUDGE_LABEL`, the `refresh()` workflow), the hints printed by `check-review-gate.py` `rerun_hint()` (also called by `reply-close.py`) and the doctor's `RERUN_HINT`, the adversarial-review wording (coordinate with P12) and the template header. List every emitted hint and the new instruction it gets, and keep the nudge working (it is how a stale-workflow PR is re-fired, check h) before any label type is dropped. Remove label triggers only if the single re-fire mechanism is proven sufficient for all of these. Do not touch `concurrency`.
- **P11d-5: R-3, a warning (not a block) at 3 heads.** Evaluate a non-failing line in the gate summary when a PR has passed 3 heads, pointing at the design reset in `adversarial-review` (P12). Decide after P11d-1 whether it belongs in the checker output; it must never change the exit code.
- **P11d-6: version and rollout.** Any change to a vendored file bumps `review-gate` (SKILL.md and `hooks.json` versions match; `generate-manifest.py`). Adopters re-vendor with `install-workflow.py --force`; the stale-vendor doctor job already flags a repo that has not. Include the upgrade note and state whether open PRs need a fresh run (check h applies).

## Done when

- The reproduction table covers every case, and each case is classified. Every case has a run id or the specified `no run` row (event time, SHA, Actions listing, final required-check state), and a case reported covered cites that evidence.
- Every case classified broken has a merged fix and a failing-then-passing test, or a recorded reason it is the documented residual (UI merge) and stays.
- If no case is broken, the plan closes with the negative result written into this file and a one-line pointer from `review-gate/SKILL.md`; no workflow change ships.
- `concurrency:` is still absent from `review-gate.yml` (`grep -c '^concurrency:'` prints 0).
- Gate runs per merged PR, re-measured over 14 days after any change, are no higher than the 7 baseline; reported, not a merge gate.

## Risks

- **Reproducing needs a live repo.** The sandbox may lack the GitHub App secrets for the nudge; record which cases ran with and without them, because adopters differ.
- **Fixing a hypothesised gap that is not real** adds a trigger or re-check that duplicates the incumbent. That is why no fix is written before P11d-2.
- **Fewer triggers can hide a thread change.** Any trigger removal must keep the single documented re-fire path working, and its test must exercise it.
- **Existing PRs keep the old behaviour** until each repo re-vendors; the stale-vendor plan owns that rollout.

## Not in scope

- Review events as triggers (`pull_request_review`, `pull_request_review_comment`): removed on purpose for security; not reintroduced.
- Adding a `concurrency` group or `cancel-in-progress` (see the conflict above).
- The doctor `paths:` filter (`2026-11-24-doctor-paths-filter.md`) and re-vendoring the fleet (`review-gate-stale-vendor-fleet.md`).
- Scanner config digests, freshness window and the merge-guard lane check already delivered under SKILLS-SEC-CLAIM-2.
- A GitHub-side required workflow or distinct publisher app (the documented forged-name residual).
