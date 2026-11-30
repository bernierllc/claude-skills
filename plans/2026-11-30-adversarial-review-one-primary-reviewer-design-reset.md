# adversarial-review: one primary reviewer per round, batched findings, design reset after three rounds (P12)

Status: in progress (P12-1 to P12-4 in the authoring PR; P12-5 and P12-6 remain). Owner: claude-skills cop (skill edit and tests); prose edit in `~/.claude/references/pr-review-loop.md` is owned outside this repo (see P12-5). Tracker: https://app.notion.com/p/P12-adversarial-review-one-primary-reviewer-batched-findings-design-reset-4284efecc95a816fb0d2d5c3d9563ea6 (Owner project-manager). Source: friction review 2026-11-30 (`aggregate.md` row P12 and §4.2; `review-R-review-ci.md` W2).

## Problem (root cause)

`adversarial-review` (2.4.0) describes a reviewer *fallback chain* (Codex → agy → Cursor → Claude Sonnet) and a one-line cap ("third P0/P1 in the same area → simplify or plan, tell Matt"). It never says how many reviewers run per round, when findings are posted, or what a blocking finding must contain. The friction data shows the result:

- 28% of PRs reach 4 or more heads and 41 PRs went past 5 heads (W2). Each head re-runs review and the gate.
- Findings arrive one reviewer at a time, so a PR collects P1s across several heads that one batched pass would have raised together.
- The cap is prose with no named outcome. "Simplify or plan" is read as "keep reviewing", so rounds 4 to 6 happen in the same area.
- Final reviewer was `codex` 61% and `claude-sonnet` 40% of the time (overlapping: more than one reviewer ran on many PRs), which is the baseline for the metric below.

The skill is the incumbent for this loop. Nothing else (review-gate, pr-merge-flow) decides reviewer shape, and review-gate must not: it checks that a review exists, not how it was run.

## Correct fix

Change `adversarial-review/SKILL.md` so each round has this shape, and pin it in tests:

1. **One primary independent reviewer per round.** The first available reviewer in the existing order is the primary. A second reviewer does not run in the same round as a tie-break or "extra pair of eyes". The fallback chain stays: it picks the primary when the preferred one is unavailable. Two existing passages must be reconciled with this rule in the same edit, because as written they describe more than one reviewer:
   - **"Reviewer order"** lists GitHub Codex (first head on open) and the T3 local Codex high reviewer side by side. They are the same reviewer family at two points, not two reviewers in one round: the local Codex high reviewer is the primary for a round, and the GitHub bot's first-head review is the one review that cannot be held (it fires on open, outside the author's control). The skill says so: the bot's first-head review joins the first round's batch (its threads are merged into the author's one list and answered by the one push), and it is never counted as the primary of a later round or re-requested (the existing "never post a comment that mentions the Codex bot" rule stays).
   - **"Plan / spec PRs"** requires one local adversarial pass before the first Codex review. That is an explicit exception to one-primary: a plan or spec PR gets a local pass first and then the bot's first-head review, as two sequential rounds, not one round with two reviewers. The skill states it as an exception and P12-4 tests that the exception is named.
2. **Required specialists run concurrently with the primary**, in the same round, not on later heads. A specialist is required when the diff touches its surface. The skill names the security specialist (P12-3) and says any other repo-required specialist (for example a repo's vendored review skill) joins the same way.
3. **Findings are batched.** The primary and the specialists finish, the author merges their findings into one list, and that list is posted once as inline threads on the same head. No reviewer posts a thread mid-round on a head that another reviewer in the round has not yet seen. One push per round answers the whole batch.
4. **A blocking finding (P0/P1) names a violated requirement or a concrete failure.** Requirement: a plan step, a skill rule, an interface contract or a test that the diff breaks, cited by path. Failure: an input or state and the wrong output, crash or exposure it produces. A finding with neither is a P2 or a nit, and does not block. This is what keeps a reviewer from blocking on taste.
5. **Design reset after three rounds of P0/P1 in the same area.** The skill replaces "simplify or plan, tell Matt" with a named step, DESIGN RESET: stop reviewing line by line, write down in the PR what requirement the area is failing to meet and why three rounds did not converge, and choose one of (a) simplify the area so the failing class cannot occur, (b) split it into a plan file with its own steps, (c) change the requirement. A design reset is not a waiver: P0/P1 still block, no gate is skipped, and nothing merges automatically. Two limits keep the reset from erasing the finding that blocks: (i) **it ends only when every outstanding P0/P1 from the three rounds has a recorded disposition, verified on the current head** (fixed, or withdrawn by the reviewer with a stated reason); "no new P0/P1" is not enough, because it says nothing about the old ones; (ii) **option (c) needs the written approval of the owner of the requirement being changed, recorded in the PR**, and may never remove or weaken a security, merge-gate or contract requirement; a requirement held by another owner (a plan step, an interface contract, a guard test) is changed by that owner, not by the author of the PR that failed it.
6. **The security pass is preserved**, and defined (adversarial-review has none today). See P12-3 and the sister plan `2026-11-30-adversarial-review-security-pass-scanner-states.md` (P13).

## Affected surfaces (grepped 2026-11-30)

- `adversarial-review/SKILL.md` (version 2.4.0; sections "Reviewer order", "Inline comments", "Severity and convergence", "PR body"). The only occurrence of "security" today is the line about review events being disabled.
- `review-gate/tests/test_check_review_gate.py` lines ~102-110: already asserts every "Reviewer order" step names a token the gate accepts, and that the allowed-reviewer list equals `FALLBACK_REVIEWERS`. The edit must keep that test green; new tests go beside it.
- `review-gate/templates/review-gate.yml` header and `review-gate/SKILL.md` ("loop behavior: skill adversarial-review"): reference the skill by name only; check no sentence there states a reviewer count or a cap that the new wording contradicts.
- `nevar-security-review/SKILL.md` lines ~91 and ~167: says severity uses `adversarial-review` unchanged and findings go through its inline publisher. The batching rule must not break that hand-off.
- `README.md` line ~59 (adversarial-review blurb) and `skills-manifest.json` (generated).
- Outside this repo: `~/.claude/references/pr-review-loop.md` steps 3 to 5 ("severity gate", "one push per round", "Round cap per area").

## Steps

- **P12-1: wording.** Rewrite "Reviewer order" intro and "Severity and convergence" in `adversarial-review/SKILL.md` for rules 1-5 above. Keep the fallback chain, the spend posture table and the attestation format byte-for-byte.
- **P12-2: version.** Bump `adversarial-review/SKILL.md` to 2.5.0 (behaviour change, minor). P12-4 adds files under `review-gate/tests/`, and `scripts/check-version-bumps.py` requires a bump for any changed file inside a skill directory, so bump `review-gate` too (SKILL.md and `hooks.json` versions match; patch, since tests ship no behaviour change) and say so in the PR. If the cop prefers no `review-gate` bump, put the tests in a directory outside any skill directory instead and update P12-4's path; the plan does not leave it unstated. Run `python3 scripts/generate-manifest.py` and commit `skills-manifest.json`. `python3 scripts/check-version-bumps.py origin/main` must pass. State in the PR that an adopter's copy changes only when they run `aec update`; there is no vendored file to re-install.
- **P12-3: security pass, defined.** Add a "Security pass" section: when the diff touches a trust-sensitive surface (auth, RLS or migrations, routes, MCP tools, CI workflows, shared guards, manifests, skills, dependencies, the list in `nevar-security-review`), the required concurrent specialist is `nevar-security-review` if installed. Its findings join the batch with their stable ids and use the same severity rule. Say plainly that this pass is advisory evidence for the author and cop, and that the enforced half is the Security Scan lane (P13); the skill never reports "security clean" from the specialist alone. When `nevar-security-review` is not installed, the section names that as "not covered" in the PR's `## Review` block rather than silently skipping it.
- **P12-4: tests that pin the behaviour.** In `review-gate/tests/` (where the skill/gate parity test already lives; adversarial-review has no test directory) add tests that read `adversarial-review/SKILL.md` and assert: (a) a "one primary" rule exists and names the fallback chain as the way to choose it; (b) the batching rule exists and says one push per round; (c) the blocking-severity rule requires a violated requirement or a concrete failure; (d) the design-reset step exists, names the three outcomes, and says it is not a waiver; (e) the security-pass section exists and names the scanner lane as the enforced half; (f) the design-reset text requires every outstanding P0/P1 to have a recorded disposition verified on the current head, and requires the requirement owner's written approval for option (c) and forbids weakening a security, merge-gate or contract requirement; (g) the "Plan / spec PRs" exception and the GitHub bot's first-head review are named as exceptions to, or joined into, the one-primary rule. Prefer asserting the section headings plus the load-bearing sentences by key phrase, not whole-file bytes. Add a negative check that the old "simplify or plan, tell Matt" cap line is gone, so the two wordings cannot coexist. Build the searched string in the test from two fragments (not as one literal) so the done-when grep below does not match the test file.
- **P12-5: prose consistency.** Open one follow-up (not a gate) for the owner of `~/.claude/references/pr-review-loop.md` to update steps 3-5 to the same wording, and post the FYI to the ACK log per the standing rule. Inside this repo, grep for the old cap wording (`third P0/P1`, `simplify or plan`) in `review-gate/`, `pr-merge-flow/`, `README.md` and `docs/` and fix each hit in the same PR. Two sources of the cap that disagree is the defect this step prevents.
- **P12-6: measure.** After merge, re-run the friction aggregate for 14 days and record heads per merged PR and PRs with 4 or more heads against the baseline (28% with 4 or more heads; 41 PRs past 5). Report, do not gate.

## Done when

- The `adversarial-review` change is merged to the default branch at version 2.5.0 with a committed `skills-manifest.json`, and the CI checks (`generate-manifest.py --check`, `check-readme-skills.py`, `check-version-bumps.py`, the unit and review-gate tests) are green.
- The tests in P12-4 exist and fail when any of the five rules or the security-pass section is removed from `SKILL.md` (prove it by deleting each in a scratch run).
- `grep -rn "simplify or plan" adversarial-review review-gate pr-merge-flow README.md docs` returns no stale cap wording (the P12-4 negative test builds its string from fragments, so it does not match; if it ever does, exclude that one test file explicitly rather than weakening the grep).
- P12-5's ACK-log FYI is posted and the `pr-review-loop.md` owner is named on it.
- Measured outcome (P12-6, reported after merge, not a merge gate): share of PRs with 4 or more heads falls below the 28% baseline over the first 14 days.

## Risks

- **Review quality falls with one reviewer.** Mitigation: the required specialists still run concurrently, and the design reset catches areas that do not converge. A second reviewer is allowed when the primary is unavailable (fallback), not as a default.
- **"Names a requirement or a concrete failure" is gamed** by citing a vague requirement. Mitigation: the citation must be a path (plan step, rule, contract or test); reviewers who cannot give one downgrade to P2, which is still fixed now.
- **Design reset read as a waiver.** The wording and a test say it is not. P0/P1 still block and the merge still goes through the cop's gates.
- **Wording drift with `pr-review-loop.md`.** Owned outside this repo; P12-5 routes it and the in-repo test pins this side.

## Not in scope

- Changing what `Review Gate` checks, the attestation format, or the allowed-reviewer list.
- Any code change to scripts or workflows. This is a skill-text and test change.
- Who the traffic cop is, or merge rules (`pr-merge-flow`).
- Making the security pass enforced inside adversarial-review. Enforcement stays in the Security Scan lane (P13).
