# Review Gate: re-fire when the head moves, reproduce first (P11d)

Status: planned. Owner: claude-skills cop. Tracker: https://app.notion.com/p/P11-Review-Gate-re-fires-on-head-move-reproduce-first-4284efecc95a8149b9a4f8c5ced5edf2 (Owner project-manager). Source: friction review 2026-11-30 (`aggregate.md` P11 row; `review-R-review-ci.md` W1, R-1, R-3).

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
