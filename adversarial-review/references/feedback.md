# adversarial-review reference: feedback

Read when the `feedback-loop` skill is installed and this skill or the project's own process (CI, tests, plans, review, deploy, dev) causes friction during this skill's work, and at the end of every run. Moved verbatim from `SKILL.md` 2.9.0; every rule here binds exactly as it did there.

<!-- feedback-loop:begin -->
## Feedback

If the `feedback-loop` skill is installed, use it to improve this skill over time:

- When this skill's own instructions cause rework, a wrong default, a missed case or a needless
  pause, log it as it happens: subject `skill:adversarial-review`, with the phase or section at fault and the
  concrete fix to these instructions.
- When the project's own process causes friction during this skill's work (for example a flaky
  or slow CI job, a test that missed a regression, a plan that was wrong about the code), log it
  as subject `process:<project>` with `--area <ci|test|plan|review|deploy|dev>`.
- At the end of a run, check `skill:adversarial-review`; if a review is due, make the feedback-loop offer.

If `feedback-loop` is not installed, ignore this section.
<!-- feedback-loop:end -->
