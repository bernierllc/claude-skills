# adversarial-review reference: review-gate-refresh

Read when Codex has completed and required check `Review Gate` is still red. Moved verbatim from `SKILL.md` 2.9.0; every rule here binds exactly as it did there.

## Review Gate still red after Codex

- **After Codex completes:** if required check `Review Gate` is still red (parallel open/synchronize often failed before the review landed), re-fire the trusted `pull_request_target` workflow with a no-op label toggle (e.g. add then remove `review:refresh`) or a trivial PR body edit — do not wait on review-event Actions (those are intentionally disabled for security).
