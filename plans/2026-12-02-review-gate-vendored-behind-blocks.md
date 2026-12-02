# Review Gate: a vendored review-gate that is behind upstream blocks the merge, and says how to fix it (P33 / D-6)

**Status:** approved plan work; every step proceeds (none is labeled Future or Backlog).
**Plan id:** CS-VENDORED-BEHIND-BLOCKS. **Priority:** High (a review can pass on an old gate: the race Matt named).
**Owner:** the claude-skills cop (doctor, gate, installer, template, tests); each repo's traffic cop (the update PR in its own repo).
**Origin:** Matt's ruling, 2026-12-02, §6 item 21 (P33 / D-6), relayed by the Aggregate Weekly Systems Feedback thread: **block, don't warn.** "Having a review go through without the update seems like a race condition failure." When a repo's vendored review-gate is behind upstream, `doctor` and the gate fail; the agent updates the vendored skill, re-runs and fixes. The failure names the exact update command (`install-workflow.py --force` plus the commit).

## Contradiction called out (global rule: Matt in session > project plans)

`plans/2026-11-21-doctor-latest-release-coupling.md` (CS-DOCTOR-LATEST-RELEASE) recommends the opposite for the "behind" case: a declared minimum-version floor, with a newer upstream release only a printed `WARN`, so a release can never turn a repo red. Matt's ruling supersedes that recommendation for this case. Step 6 edits that plan in the same PR (marks its floor/advisory design superseded, keeps its migration step and its consistency checks). The reason it chose "advisory" was the real pain it measured (merges stopped with nothing wrong in the repo, nevar-plan #102/#103, tools #285/#286); the ruling accepts a red check on a release and removes the pain a different way: the failure carries the one command that clears it, and Step 4 makes clearing it one mechanical PR.

## Incumbents (checked before any step builds anything)

| Need | Already provides it | Gap |
|---|---|---|
| Fail when the vendored copy is older than the running release | `vendored_skill_parity()` in `review-gate/scripts/doctor-review-gate.py` (exits 1, with or without `--strict`; prints the fix) | it compares against **the release the doctor itself is running from**. The doctor job (3.2.19+) runs the repo's **own vendored** doctor, so `is_self` is true and the newer-release comparison is skipped: a vendored job can never see "behind". Only the 15 repos still on the older clone-main job compare with upstream |
| Say how to fix it | the FAIL line names `install-workflow.py --force` or, in the `is_self` case, `aec install skill review-gate` then a commit | names no commit step with a message, and nothing proves the printed command works as written |
| Block the merge on a red check | `pr-merge-flow`'s guard refuses a merge while any check is red | the doctor job is not a required ruleset check; the only required check is `Review Gate`, which does not read the vendored version at all |
| Most drift fails the run | `--strict` fails on a missing or differing workflow or vendored script | the same drift is `WARN` without `--strict` (doctor-review-gate.py ~lines 222, 257, 272), and a repo with no doctor job never runs it |
| Re-vendor the fleet | `review-gate-stale-vendor-fleet.md` (why, 17 repos) and CS-DOCTOR-LATEST-RELEASE migration step (15 repos on the clone-main job) | those plans move repos once; neither makes the *next* release block |

Nothing provides the upstream-version signal to a vendored doctor or to the gate. That is the new part; the compare, the FAIL line and the installer are reused.

## Root cause

"Behind upstream" is detectable only where the code runs from upstream. The 3.2.19 change moved the doctor job to the vendored copy to stop releases from turning repos red, which also made the check blind to its purpose. The gate (`Review Gate`, the one required check) never compared versions. So a PR is reviewed, gated and merged by a copy of the gate that may be several releases old, with every check green.

## Decision

Two enforcement points, same rule, one shared compare:

1. **Doctor (the repo-visible check):** upstream newer than the vendored copy is a `FAIL`, exit 1, always (not only under `--strict`).
2. **Gate (the required check):** `Review Gate` itself fails when the repo's vendored review-gate is behind upstream, so the ruleset blocks the merge, not only the cop's guard. This is the "review cannot go through without the update" part.

Rejected: a declared per-repo floor (CS-DOCTOR-LATEST-RELEASE step 2). A floor the repo can leave low is a warning with extra steps; the ruling is that behind means blocked.

Unreadable upstream is not clean: a doctor or gate that cannot read the upstream version fails with a distinct line (`UNVERIFIED upstream`, exit 1, says to re-run) and never reads as up to date.

## Step 1: how a run learns the upstream version (measure first)

1. Define "upstream": the `version:` in `review-gate/SKILL.md` on `bernierllc/claude-skills` default branch (the same value the manifest carries).
2. Measure what each runner can read: the doctor job's read-only `GITHUB_TOKEN`, and the trusted `pull_request_target` gate's token, against `claude-skills`. The old clone-main job cloned it from CI, so the doctor job is expected to work; the gate is the open question. Record the result in this file.
3. Pick the reader: one function that returns the upstream dotted version or a reason, used by both the doctor and the gate script (one implementation, not two). A bounded, cached single-file read (not a clone). The gate must not run code fetched from upstream: it reads a version string only and compares it as data.

## Step 2: doctor fails when behind, and names the command

1. In `vendored_skill_parity()` stop returning early for the vendored case: compare the vendored version with the upstream version from Step 1. Behind is `FAIL`, exit 1, with or without `--strict`. The newer-release comparison for a non-self run stays as is.
2. The message names the exact command, runnable as printed from the repo root, ending in the commit:
   `FAIL .claude/skills/review-gate is <have>, upstream is <want>; update, then commit: aec install skill review-gate && python3 <installed>/scripts/install-workflow.py --force && git add .claude/skills/review-gate .github/workflows scripts && git commit -m "chore(review-gate): update vendored skill to <want>"` (the exact string is fixed by the test below; the installer cannot replace the copy it is running from, which is why the vendored case names `aec install skill review-gate` first).
3. The consistency WARNs that mean "this copy differs from its own skill" (workflow, vendored scripts) become `FAIL` where Matt's ruling covers them: a repo whose gate files differ from the vendored skill's template is running a stale gate. Genuine custom variants keep today's documented exemptions (the aec detector case at ~line 268); that list is written down in the test, not left implicit.

## Step 3: the gate fails when behind

1. `Review Gate` (the producer script the template runs) reads the repo's vendored version and the Step 1 upstream version and fails the check with the same one-line fix when behind. Upstream unreadable → the distinct `UNVERIFIED upstream` failure.
2. The check runs on the base branch's trusted workflow, as today; it adds one read and one compare, no new trigger. A gate failure on a PR that itself updates the vendored skill must not deadlock: the compare reads the **head** copy's version for the update PR (the PR that brings the repo to upstream passes), while the workflow and scripts that run stay the base's. Pinned by a test (see Tests) because this is where a naive version check deadlocks the fix.
3. The label-refresh path and re-fire behavior (3.10.x) are unchanged: the gate re-runs on the update push like any head move.

## Step 4: fleet migration, so the first release under this rule does not strand repos

1. Before the version that ships Steps 2-3 reaches `main`, every repo that installs review-gate is brought to current. The 15 clone-main repos (CS-DOCTOR-LATEST-RELEASE migration step) and the stale-vendor list (`review-gate-stale-vendor-fleet.md`) are one list; one PR per repo, one cop each, by the same command the new failure message prints. Re-measure the list at execution time; do not trust a snapshot.
2. Order: the release is not held back by an inert mode (the ruling is "block", no advisory phase). The release PR names the repos still behind in its body, and the ACK log gets one line per repo with its update PR. The release merges once those update PRs are open (not necessarily merged): a red check on a behind repo is the intended nudge and its fix is one mechanical command. The claude-skills cop confirms this order with the Program Cop before the release merges; it is the only judgment call in this plan.

## Step 5: carry-over from claude-skills #184 (drop agy/antigravity from the checker)

#184 dropped `agy`/`antigravity` from the reviewer chain in adversarial-review 2.7.0. The checker still accepts them: `review-gate/scripts/check-review-gate.py` (`FALLBACK_REVIEWERS`), `lint-review-body.py`, `review-gate/SKILL.md` lines ~101 and ~254, and `plans/review-gate-cursor-reviewer-token.md` line ~7. Remove them in the same review-gate release as Steps 2-3 (one version bump, one fleet update).

Contract change coverage (global rule): writers of the attestation line are `adversarial-review` (its documented format), every PR body that already carries `Fallback review: agy …` (those lines on open PRs stop passing at the next gate run, named in the release PR), the linter, and the tests. Tighten the checker first, then sweep the docs; a test enumerates the reviewer tokens in SKILL.md, the linter and the checker and fails when they differ.

## Step 6: plans cleaned up in the same PR

Edit `plans/2026-11-21-doctor-latest-release-coupling.md`: mark the floor/advisory recommendation superseded by this plan (keep its migration step and its vendored-path consistency checks) and update the matching `plans/ROADMAP.md` line.

## Tests (real files and a real temp git repo; no mocks of what we own)

- Behind: a temp repo with a vendored copy older than the "upstream" fixture → doctor exit 1, and **running the printed command as written, then the doctor again, exits 0** (the message is pinned by behavior, not by bytes).
- Up to date → exit 0. Newer vendored than upstream (a pre-release) → not a failure.
- Upstream unreadable, malformed version, or a truncated read → exit 1 with the distinct `UNVERIFIED upstream` line, never exit 0.
- Vendored case (`is_self`) is no longer skipped: a vendored job on an old copy fails.
- Gate: behind → `Review Gate` fails with the fix line; the PR that updates the vendored skill passes (no deadlock); an unrelated PR on an up-to-date repo is unaffected.
- The gate reads a version string only: a fixture upstream whose `SKILL.md` carries executable-looking content never causes it to run.
- Reviewer-token parity across SKILL.md, linter, checker (Step 5); a body with `Fallback review: agy …` is rejected.
- The WARN-to-FAIL conversion list (Step 2.3) has one test per exemption.

## Affected surfaces

- review-gate: `scripts/doctor-review-gate.py`, `scripts/check-review-gate.py`, `scripts/lint-review-body.py`, `scripts/install-workflow.py` (message and reader), `templates/review-gate.yml` and `review-gate-doctor.yml` (the read and the message), `SKILL.md` (Doctor section, "Upgrading to …", lines ~101 and ~254), `hooks.json`, tests; `skills-manifest.json` and one version bump (3.10.x → next minor: behavior change that fails existing checks).
- Plans: `plans/review-gate-cursor-reviewer-token.md` (agy reference), `plans/2026-11-21-doctor-latest-release-coupling.md`, `plans/review-gate-stale-vendor-fleet.md` (cross-link), `plans/ROADMAP.md`.
- Every repo that vendors review-gate (one update PR each).
- Shared with: `pr-merge-flow` guard (unchanged; it already refuses on red), Program Cop (release order, Step 4.2).
- Not touched: the thread-resolution and P2 logic of the gate, the security lane, the re-fire mechanism.

## Done when

- A repo whose vendored review-gate is behind upstream has a red `doctor` run and a red `Review Gate` check, each naming the one command that clears it; running that command and committing turns both green.
- An unreadable upstream never reads as up to date.
- The update PR itself is not blocked by the check it fixes.
- `agy` and `antigravity` are no longer accepted reviewer tokens anywhere in review-gate, and a test keeps SKILL.md, the linter and the checker in step.
- The fleet list has an update PR (or a recorded reason) per repo, on the ACK log.
