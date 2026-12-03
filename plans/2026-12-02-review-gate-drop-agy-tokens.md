# Review Gate: stop accepting the `agy` and `antigravity` reviewer tokens

Status: steps 1-3 done in review-gate 4.0.0 and adversarial-review 2.7.1; consuming repos pick it up through the stale-vendor-fleet re-vendor. Follow-up to adversarial-review 2.7.0 (PR #184, merged as 5aa43a9), which removed Antigravity from the review chain.

## Why

Matt (2026-12-02, systems review section 6 item 16) dropped Antigravity (`agy`) from the review chain because using it as a reviewer risks the Google account. The chain is Codex, Cursor, Claude Sonnet. adversarial-review 2.7.0 says so, but the Review Gate checker still accepts `Fallback review: agy on <sha>` and `antigravity`, so the gate would pass an attestation for a reviewer we forbid.

## Root cause

The accepted reviewer tokens are a hard-coded tuple (`FALLBACK_REVIEWERS`) written before the decision. PR #184 loosened the adversarial-review test to a subset check so it could land without a checker release; this plan removes that slack.

## Affected surfaces

- `review-gate/scripts/check-review-gate.py` line 62 and its mirror `scripts/check-review-gate.py`: drop `agy` and `antigravity` from `FALLBACK_REVIEWERS`, and from the failure message that lists tokens.
- `review-gate/SKILL.md` line 254 (the current `reviewer` token list): remove the two tokens. Keep the line 101 upgrade note as history (it records what 3.5.0 introduced when the chain was Codex, agy, Cursor, Claude Sonnet) and add a new upgrade note for the release that retires `agy` and `antigravity`.
- `review-gate/tests/test_check_review_gate.py` line 92 loop, plus a new case: an `agy` or `antigravity` attestation is rejected. Line 112 comment and the subset check go back to strict equality with adversarial-review's documented tokens.
- `plans/review-gate-cursor-reviewer-token.md` lines 7 and 9: historical text; add a one-line note that the chain no longer includes agy rather than rewriting history.
- `lint-review-body.py` (skill copy and `scripts/` mirror): no edit; it follows the checker. Add one test that the linter rejects an `agy` line. Vendored copies elsewhere (for example the agents-environment-config copy) are refreshed by the re-vendor step below, not hand-edited.
- Vendored `review-gate.yml` / checker copies in other repos: they stay on the old tuple until re-vendored; that goes through each repo's cop with the existing re-vendor plan (`review-gate-stale-vendor-fleet.md`), not a new mechanism.

## Steps

1. Edit the checker, its mirror and `SKILL.md`; tighten the tests (rejection cases for the checker and the linter, equality restored).
2. Bump review-gate and refresh `skills-manifest.json` with the generator; run the repo checks.
3. Fold re-vendoring into the stale-vendor-fleet plan.

Compatibility: an in-flight PR carrying an `agy` attestation would start failing the gate after re-vendor. Acceptable: the reviewer is forbidden, and the author re-runs the review with Codex, Cursor or Claude Sonnet.
