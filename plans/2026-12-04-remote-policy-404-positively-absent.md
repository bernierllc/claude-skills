# review-gate: remote_policy() reads any 404 as "directory absent"

Status: planned. Plan id: CS-REMOTE-POLICY-404. Proposed priority: P2 (a security-lane check that can misread its input; no bypass found yet); the PM scheduled task sets the final tier. Owner: Author · agency-agents review-gate 5.1.0 update (the thread that found it), with the claude-skills cop reviewing. Source: Codex high review of claude-skills #195, round 2 ("remote_policy() also converts ambiguous 404s into missing files"), PR #195 merged as 68815a01 (review-gate 5.1.1).

## Incumbent

`review-gate/scripts/check-security-scan.py` already has the rule this plan needs. In 5.1.1 `_workflows()` reads a 404 on `.github/workflows` as "absent" only when the repository root lists at the same ref, because GitHub also answers 404 for an unknown ref and for a token without access. `remote_policy()` in the same file, a few lines below, still uses the older rule: any error whose text contains "HTTP 404" becomes `continue`, so the directory's files are recorded as "-". Nothing else provides this; the fix is to reuse `_workflows()`'s rule, not to add a second one.

## Root cause

Two call sites decide "a 404 means absent" with two different rules. The 404 text alone does not say whether the directory is missing or the ref or the token is bad.

## Failure to prove or disprove first

For a `ref` that 404s on a policy directory for a reason other than "no such directory", `remote_policy()` returns a revision computed from "-" entries. The reviewer found no concrete bypass in the #195 delta, and the direction of the failure (a false match against a local checkout that also lacks the files, or a false mismatch) is not established. Step 1 settles that with a test before any change.

## Steps

1. Test first. In `review-gate/tests/test_security_lane.py`, add a case where a policy directory and the repository root both 404 at the ref, and assert what `remote_policy()` does today. If it returns a revision, that is the defect to fix; if the callers already fail closed, record that and downgrade the priority.
2. Extract one helper, used by both `_workflows()` and `remote_policy()`: it returns the entries of a directory, an empty mapping only when the 404 is positively a missing directory (the root lists at the same ref), and raises `w.Ambiguous` otherwise. The root probe stays a readability check with no 1,000-entry cap, as in 5.1.1.
3. Keep `scripts/check-security-scan.py` identical to the skill's copy, bump `SKILL.md` and `hooks.json` to 5.1.2, regenerate `skills-manifest.json`.
4. Review: adversarial-review on the PR, then the claude-skills cop merges. Consumers pick it up on their next re-vendor; no fleet PRs.

## Done when

`remote_policy()` and `_workflows()` share one absence rule, the step 1 test exists and passes, 5.1.2 is merged and the manifest check is green.

## Out of scope

Any change to the security lane's enablement rule, and any change to the vendored copies in consumer repos (they re-vendor).
