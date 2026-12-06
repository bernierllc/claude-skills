# adversarial-review reference: specialists-and-security

Read when the diff touches a trust-sensitive surface (auth, RLS or migrations, routes, MCP tools, CI workflows, shared guards, manifests, skills, dependencies), the repo requires any specialist, or the PR's `Security Scan` is not green. Moved verbatim from `SKILL.md` 2.9.0; every rule here binds exactly as it did there.

## Required specialists and the security pass

A specialist is required when the diff touches its surface, and it runs in the same round as the primary, not on a later head. Any repo-required specialist (for example a repo's vendored review skill) joins the same way.

### Security pass

When the diff touches a trust-sensitive surface (auth, RLS or migrations, routes, MCP tools, CI workflows, shared guards, manifests, skills, dependencies; the full list is in `nevar-security-review`), the required concurrent specialist is `nevar-security-review`, if installed. Its findings join the batch with their stable ids and use the severity rule below.

This pass is advisory evidence for the author and the cop. The enforced half is the Security Scan lane (P13: `review-gate`'s security lane, rule 6 in `review-gate/SKILL.md`): it is opt-in and supplies enforcement only when activated, that is, when the default branch carries `.github/workflows/review-gate-security-scan.yml`; the activation rules live there, not here. This skill never reports "security clean" from the specialist alone. Scanning that is missing, unavailable or errored is reported as unavailable or not covered, never as clean. When `nevar-security-review` is not installed, name the security pass as "not covered" in the PR's `## Review` block; do not skip it silently.

#### Security Scan states and owners

When a PR's `Security Scan` is not green, name the state and route it to its owner; unavailable scanning is never clean.

- `findings`: the PR author fixes them or records an exception.
- `scanner-error`: the merge owner (the repo's cop) re-runs Security Scan or escalates to the scanner's maintainer.
- `hosted-scan-refused`: the spend owner renews the hosted scanner's quota or credentials, or decides. No hosted scanner is installed by default.

The lane reports the aggregate with every lower-ranked failing state it can mask, so one message may name several owners. Details: `review-gate` ("Turning the lane on").
