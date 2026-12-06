---
status: approved
owner: claude-skills review-gate author thread (work:review-gate-skew); claude-skills cop reviews and merges
priority: P2
---

# Review Gate: a behind-upstream repo must not deadlock its bump PR against a concurrent fix PR

Plan id: CS-REVIEW-GATE-SKEW. Priority: P2 (stated in frontmatter: merges stop in a repo until someone combines two PRs by hand; no data loss, and a workaround exists). Source: Traffic Cop · claude-skills routing, ACK log bernierllc/nevar-platform-ops#218 comment 7425408140 (`FYI work:review-gate-skew`, 22:00Z), from the nevar-admin scan-fix and re-vendor pair (PRs 320/321 as named in that comment).

## What happened

A repo's default branch had review-gate 5.0.0 vendored while upstream `main` was 5.2.0. Two PRs were open:

- the bump PR (re-vendor to 5.2.0), held because its Security Scan was red (a dependency finding unrelated to the bump), and the `pr-merge-flow` guard refuses a merge while any check is red;
- the scan-fix PR (package.json and lockfile), Codex-clean and scan-green, but red on `Review Gate`, because the trusted checker loaded from the default branch (`check-vendored-skill.py`) fails every PR head whose vendored review-gate does not match upstream's `contentDigest`.

Neither could go first. The author broke it by copying the scan fix into the bump PR (same blob shas), merging that, and closing the fix PR as superseded.

## Root cause (verified against main 39add11)

The check is correct; the remedy it prints is read too narrowly.

- `review-gate/scripts/check-vendored-skill.py` `check_head()` hashes the **PR head's** vendored copy and compares it with upstream (lines ~324-360). The code runs from the default branch, but the bytes it judges are the head's. So **any** PR whose head carries the re-vendor passes, not only a dedicated bump PR. `test_vendored_behind.py::test_behind_fails_with_the_fix_and_the_update_pr_passes` already proves the update head passes.
- The FAIL line ends `Fix: <fix_command>` and nothing more. It does not say the command can be run on the branch of the PR that failed. Authors and cops read it as "land the separate bump PR first", which is the step that deadlocks when the bump PR is held by an unrelated red check.
- The `pr-merge-flow` guard holding a PR on a red non-required check is the second half. That rule is owned by `plans/2026-11-22-pr-guard-required-vs-advisory-checks.md` and stays as it is here: even under that plan only the pinned `doctor` may be red, so a red scan still holds the bump PR.

So the deadlock is a missing instruction, not a missing mode. The gate already supports the way out.

## Proposed fix from the routing, and why this plan does not adopt it

The routing proposed: the vendored-skill check warns (does not fail) on PRs that are not the bump, and fails only on a PR that touches the vendored review-gate files.

That contradicts Matt's ruling of 2026-12-02 (P33 / D-6, recorded in `plans/2026-12-02-review-gate-vendored-behind-blocks.md`): **block, don't warn**, "having a review go through without the update seems like a race condition failure". A warn on non-bump PRs lets every ordinary PR merge under a stale gate, which is exactly the race the ruling closed. Per the global precedence rule (Matt > plan proposals), the ruling wins; this plan keeps the block and removes the deadlock another way. Called out here and in the handoff to the cop.

A second reason: "a PR that touches the vendored files" is decided by the PR's own diff, which the author controls. A one-byte touch to any vendored file would switch the check back to blocking for that PR and to warning for every other, so the rule would be easy to game in both directions. The digest of the head is already the right test.

## Decision

Keep `Review Gate` failing on every head whose vendored copy is not upstream's. Make the failure say, in the message itself, that the fix may be committed on the failing PR's own branch, and document that a fix PR may carry the re-vendor. One owner for the message: `check_head()` in `check-vendored-skill.py`, which the gate, `merge-guard.py` (`vendored_skill_check`) and `refresh-review-gate.py` all already call, so one change reaches all three surfaces.

Rejected alternatives:

- Warn on non-bump PRs: contradicts the ruling (above).
- An exemption while an open bump PR exists: the gate would trust another PR's state, which any author can open and leave open; it also still lets a non-bump PR merge on the old gate.
- A grace window after a release: a timed warning, the same contradiction.

## Steps

### Step 1: the FAIL line names the same-branch remedy

In `check_head()`, every `FAIL` that carries `fix` (not committed, digest mismatch, installed-copy drift, and the submodule variant) gains one sentence placed **before** `Fix:`, so the command stays the last thing on the line and everything after `Fix: ` still pastes into a shell as-is (the runnable-command contract in `plans/2026-12-02-review-gate-vendored-behind-blocks.md`): `... (<detail>). This PR passes once its own branch carries the update, so run the fix on this branch; no separate bump PR is needed. Fix: <command>`. Keep `fix_command()` unchanged: it is already the one command and is pinned by tests that run it. `UNVERIFIED` lines are untouched (re-run, never current).

### Step 2: SKILL.md says how to unstick the pair

In `review-gate/SKILL.md`, add an "Upgrading to <next>" note and one paragraph under the 5.0.0 required-gate bullet: a repo behind upstream has two ways to land a fix PR, (a) merge the bump PR first, or (b) run the printed command on the fix PR's branch and merge that one PR; use (b) whenever the bump PR is held by an unrelated red check. If both PRs are open, the second to merge carries identical vendored bytes, so git merges it without conflict (squash included); where branch protection requires the branch to be up to date, the second PR still needs one base sync and a re-run of its checks before it merges. Or the cop closes it as superseded under the orphan/superseded rule.

### Step 3: tests that pin the behaviour

In `review-gate/tests/test_vendored_behind.py` (real temp git repo, the existing upstream fixture; no mocks of what we own, no byte comparisons of the message beyond the needles the suite already uses):

1. `test_a_fix_pr_that_carries_the_update_passes`: from a behind repo, commit an unrelated change (a `package.json` edit), confirm the gate fails on that head with the same-branch sentence, run the printed `Fix:` command on the same branch, then the gate on the new head exits 0. This is the deadlock case: no bump PR exists at all.
2. `test_two_prs_carrying_the_same_update_merge_cleanly`: two branches from the same behind base each run the printed command; squash-merge the first into the base, then merge the updated base into the second branch (the "require up to date" sync) and squash-merge it: no conflict under the vendored paths, and the gate on the second branch's synced head and on the final base exits 0.

The tests take the command from the FAIL line as everything after `Fix: ` and run it verbatim, so a sentence that strays after the command fails them.
3. Extend `GateWiring` (which runs the real `review-gate.yml` gate block, so it is stronger than parsing it): assert the vendored check's non-zero exit still fails the job when every other check passes, and assert by parsing the workflow YAML that the gate step carries no `continue-on-error` and its result has no warn-only path. This pins "block, don't warn" against a later change that flips it.
4. `test_merge_guard` / refresh: no new test; both call `check_head()`, and the existing tests that read its output keep passing with the extra sentence (the needles they assert are prefixes).

### Step 4: release timing

Any byte change under `review-gate/` changes `contentDigest` and puts every consuming repo behind until it re-vendors. Do not cut a release for this alone: land Steps 1-3 in the next review-gate release that carries a functional change, with the minor bump that release takes. In that same commit, bump `review-gate/SKILL.md` and `review-gate/hooks.json` to the same version (CI's `scripts/check-hook-versions.py` fails on a mismatch), refresh this repo's own installed checker copies from the edited source by running `python3 review-gate/scripts/install-workflow.py --force --print-written` from the repo root (add `--doctor-job` if `.github/workflows/review-gate-doctor.yml` is installed) and commit every path it prints, which includes root `scripts/check-vendored-skill.py` (without it, this repo's own gate fails with `scripts/check-vendored-skill.py differs from review-gate/scripts/check-vendored-skill.py`), regenerate `skills-manifest.json` (`python3 scripts/generate-manifest.py`), and run `python3 scripts/check-version-bumps.py origin/main` and `python3 scripts/check-hook-versions.py` before pushing. The claude-skills cop times that merge with its fleet dispatch, as the P33 plan's Step 4 already requires. Until then, Step 2's paragraph is the procedure the cop relays (the handoff carries it).

## Affected surfaces

- review-gate: `scripts/check-vendored-skill.py` (`check_head()` message only), `SKILL.md` (upgrade note, required-gate paragraph, version bump), `hooks.json` (matching version bump), `tests/test_vendored_behind.py`; `skills-manifest.json` regenerated.
- This repo's installed copies: root `scripts/check-vendored-skill.py` and any other path `install-workflow.py --force --print-written` reports, regenerated from the skill source in the release commit.
- Shared callers, unchanged code: `templates/review-gate.yml` (gate block), `scripts/merge-guard.py` (`vendored_skill_check`), `scripts/refresh-review-gate.py`.
- Vendored copies in consuming repos: picked up on their next re-vendor through each repo's cop; no standalone fleet PRs.
- Docs outside this repo (not edited here): the traffic-cop reference gets the same-branch procedure through a BETTER PRACTICE FYI to its owner on the ACK log.
- Not touched: `pr-merge-flow`'s red-check rule (owned by the required-vs-advisory plan), the digest, the reader, the trust boundary (code from the default branch, head bytes as data).

## Done when

- A behind repo's `Review Gate` FAIL line, as printed by the gate, the merge guard and the refresh, says the fix can be committed on the failing PR's branch.
- A test proves a non-bump PR that carries the update passes with no bump PR present, and two PRs carrying the same update merge without conflict.
- A test runs the real gate block and parses the workflow to prove a vendored mismatch still fails the required check (no warn path).
- SKILL.md documents the two ways to land a fix in a behind repo.
- Shipped in a review-gate release with the manifest regenerated, merged by the claude-skills cop.
