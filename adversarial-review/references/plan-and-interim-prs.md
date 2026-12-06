# adversarial-review reference: plan-and-interim-prs

Read when the PR is a plan or spec PR (before it is opened) or an interim build standing in for a service that has not shipped (handovers), or the repo runs `check-handovers`. Moved verbatim from `SKILL.md` 2.9.0; every rule here binds exactly as it did there.

## Interim builds (handovers)

An interim PR (code built in a consuming repo to stand in for a service that has not shipped the part yet) with no handover file, no `INTERIM(hov:<service>-<slug>)` marker in its seam, or no seam contract test is blocked: raise it as a P1 citing the `handovers` skill. When the repo runs `check-handovers`, its failures are P1s too.

## Plan / spec PRs

One local adversarial pass **before** the first Codex review (exhaust pipeline/state/schema/auth/deploy/frontend/cross-plan classes). Then Codex. This is the one exception to "one primary reviewer per round": the local pass and the bot's first-head review are two sequential rounds, never one round with two reviewers.
