---
name: adversarial-review
description: Run the adversarial PR review loop with Codex-first spend and inline line-item PR comments. Use whenever you open or push a PR, say a PR is ready, hand work to a traffic cop, need a code review, or fall through reviewers after Codex/Cursor quota failures. Prefer this skill over remembering review order from AGENTS.md prose.
version: 2.9.0
author: Bernier LLC
---

# Adversarial review

Durable form of `~/.claude/references/pr-review-loop.md`. Agents forget prose; install this skill per repo so the loop is loadable and enforceable alongside `review-gate`.

## Spend posture (Matt, 2026-11-07)

| Role | Model | Notes |
|------|--------|------|
| Coding | Claude Opus → Cursor Auto | Not this skill |
| Traffic cops | Codex mid (`gpt-6-astra`) | See `traffic-cop.md` |
| **Adversarial review (this skill)** | **Codex high first** | Burn OpenAI review budget here |
| Fallthrough | Cursor → Claude Sonnet last | Record which ran. Never Antigravity (`agy`) |

## When to run

After opening a PR or pushing commits to one. Never declare "ready" in the same breath as the push. Run reviewers and CI **in parallel**.

## Reviewer order (fall through only when unavailable)

**One primary independent reviewer per round.** The primary is the first available reviewer in the order below; the fallback chain is how the primary is chosen when the preferred one is unavailable. A second reviewer never runs in the same round as a tie-break or an extra pair of eyes. Required specialists (see "Required specialists and the security pass") run concurrently with the primary and are not second primaries.

Two places in this skill can look like more than one reviewer; neither is:

- **Codex on GitHub and the T3 local Codex high reviewer** are one reviewer family at two points. The local Codex high reviewer is the primary of a round. The GitHub bot's first-head review fires on open, outside the author's control, so it cannot be held: its threads join the first round's batch (merged into the author's one list, answered by the one push). It is never counted as the primary of a later round and never re-requested.
- **Plan / spec PRs** are an explicit exception: a local pass first, then the bot's first-head review, as two sequential rounds (see "Plan / spec PRs").

1. **Codex first** (attest as `codex` when the GitHub Codex bot did not review this head)
   - **GitHub:** Codex reviews the PR's first head on open. **Never post a comment that mentions the Codex bot** (the at-sign followed by `codex`, e.g. asking it to review): each one starts a review on Matt's Codex quota (Program Cop, 2026-11-19). Every later head gets a fallback review (below) and the `Fallback review:` attestation line in `## Review` (see PR body). Only Matt's explicit ask overrides; then the command carries a `# codex-review-ok: <reason>` shell comment (colon optional), which `pr-merge-flow`'s guard requires.
   - **T3 parallel local:** `delegate_task` with `modelSelection` `{ "instanceId": "codex", "model": "gpt-6.1-sol" }` against the PR diff.
   - Unavailable: quota exhausted, not started within ~15 min of first request, or absent from the repo. A primary declared unavailable because it has not started is cancelled or conclusively terminated (in a delegate setup, `task_cancel`) before the next reviewer in the chain starts, so a late start can never make two primaries on one head or post findings after the batch closed.
   - **After Codex completes:** if required check `Review Gate` is still red (parallel open/synchronize often failed before the review landed), re-fire the trusted `pull_request_target` workflow with a no-op label toggle (e.g. add then remove `review:refresh`) or a trivial PR body edit — do not wait on review-event Actions (those are intentionally disabled for security).
2. **Cursor** (attest as `cursor`) — outside Claude tokens: in T3, `delegate_task` on a Cursor provider against the PR diff. Unavailable: out of tokens or quota, or not started within ~15 min (cancel it before moving on, as for Codex).
3. **Claude Sonnet / `superpowers:requesting-code-review`** (attest as `claude-sonnet`) — when Codex and Cursor are both unavailable. Fall through to it automatically; do not wait for a non-Claude reviewer to come back.

**Never use Antigravity (`agy`) as a reviewer (Matt, 2026-12-02):** using it this way risks the Google account. It is not in the chain, and an `agy` or `antigravity` attestation is not a valid fallback review.

Standing consent: switch providers on unavailability without asking Matt again. No new subscriptions or weaker merge gates.

## Inline comments (required)

Every P0/P1 finding must become a **GitHub review thread on the relevant line**, not only a summary comment.

- Prefer `gh api graphql` / `POST /repos/{owner}/{repo}/pulls/{n}/comments` with `commit_id`, `path`, `line` (or `subject_type` + multi-line fields as appropriate).
- Summary sticky comment is fine **in addition** for the round overview; it does not replace line threads.
- P2: one-line each; fix now in this PR, no defer. A Tracker row only when the fix is a separate planned unit (a plan file exists), with a PR reply linking it.

Every review brief opens with the redundancy question: *does this reimplement something the framework, a dependency, or this repo already provides?*

## Probe isolation (reviewer brief)

A reviewer reads and runs code; it never writes to GitHub or any other live service. Reviewers report findings to the author, and the author posts the batch (see "Batched findings"). Incident behind this rule (2026-12-04, bernierllc/nevar-platform-ops#218): in round 10 of a guard review, a read-only Codex probe got past its shell stub, found the real `gh` and sent a live DELETE on a repository ruleset. GitHub returned 404 and the ruleset was intact.

Every reviewer brief carries these rules, and the reviewer follows them for every command it runs:

1. Every probe runs with an isolated PATH that holds no `gh`, with no `GH_TOKEN` or `GITHUB_TOKEN` in its environment, with no git credential helper, and inside a network jail that denies all outbound connections, loopback included.
2. A probe of a guard runs against a fixture (a stub command, a recorded payload, a temporary repo), never against a live endpoint.
3. Where the harness allows it, the reviewer runs every probe through the env line below. Where it does not (the line refuses with exit 99 when no network jail works here, and on every host but macOS: a Linux network namespace still reaches filesystem Unix sockets such as an ssh-agent or Docker socket), the reviewer runs no command that could reach a live endpoint and names the probes it skipped in its report.

The env line, copied into the brief verbatim:

```bash
probe_bin="$(mktemp -d)"; for t in bash sh python3 git grep sed awk cat ls find diff head tail wc sort tr mktemp; do ln -s "$(command -v "$t")" "$probe_bin/$t"; done
probe_jail=(); [ "$(uname)" = Darwin ] && probe_jail=(/usr/bin/sandbox-exec -p '(version 1)(allow default)(deny network-outbound)')
"${probe_jail[@]}" /bin/sh -c true 2>/dev/null || probe_jail=()
probe() { [ "${#probe_jail[@]}" -gt 0 ] || { echo "probe: no network jail here; skip probes that could reach a live endpoint and name them" >&2; return 99; }; env -i HOME="$(mktemp -d)" PATH="$probe_bin" GIT_CONFIG_NOSYSTEM=1 GIT_CONFIG_GLOBAL=/dev/null GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=credential.helper GIT_CONFIG_VALUE_0= GIT_TERMINAL_PROMPT=0 GIT_ASKPASS=/usr/bin/false SSH_ASKPASS=/usr/bin/false LANG=C.UTF-8 "${probe_jail[@]}" bash --noprofile --norc -c "$1"; }
```

Run each probe as `probe '<command>'`. To give a guard probe a stub `gh`, put the stub in a fixture directory inside the probe and prepend it there (`PATH="$fixture_bin:$PATH"`). The jail is what makes a probe that gets past its stub fail closed: an absolute path to `gh` or `curl`, a credential helper from the repo's own config, or an HTTP call from Python cannot reach GitHub, and a Unix-socket call cannot reach a local agent, because the jail denies every outbound connection, Unix sockets included. The PATH, the cleared environment, the fresh `HOME` and the empty `credential.helper` are hygiene on top of that, so a stray call fails early and says why. Out of scope: deliberate sandbox escape, and local reads such as the macOS keychain; a reviewer never runs `security` or another command that prints a stored secret.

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

## Interim builds (handovers)

An interim PR (code built in a consuming repo to stand in for a service that has not shipped the part yet) with no handover file, no `INTERIM(hov:<service>-<slug>)` marker in its seam, or no seam contract test is blocked: raise it as a P1 citing the `handovers` skill. When the repo runs `check-handovers`, its failures are P1s too.

## Batched findings

The primary and the specialists finish first. The author merges their findings into one list, and that list is posted once as inline threads on the same head. No reviewer posts a thread mid-round on a head another reviewer in the round has not yet seen. The one exception is the GitHub bot's automatic first-head threads, which appear straight after PR creation and cannot be held: the author folds those existing threads into the batch and deduplicates them against it, and does not repost them. One push per round answers the whole batch.

## Severity and convergence

- **P0/P1 (blocking) must name a violated requirement or a concrete failure.** Requirement: a plan step, a skill rule, an interface contract or a test that the diff breaks, cited by path. Failure: an input or state and the wrong output, crash or exposure it produces. A finding with neither is a P2 or a nit and does not block.
- **P0/P1:** fix at root before merge.
- **P2:** fix now, no defer (Matt's standing rule); a Tracker row only when the fix is a separate planned unit (a plan file exists).
- **Nit:** answer or ignore; never a new round.
- Done when a round has **no new P0/P1**.
- One push per round.

### DESIGN RESET (three rounds of P0/P1 in the same area)

On the third round that raises P0/P1 in the same area, stop reviewing line by line. Write in the PR what requirement the area is failing to meet and why three rounds did not converge, then choose one:

- **(a) Simplify** the area so the failing class cannot occur.
- **(b) Split** it into a plan file with its own steps.
- **(c) Change the requirement.**

A design reset is not a waiver: P0/P1 still block, no gate is skipped, and nothing merges automatically. Two limits keep it from erasing the finding that blocks:

- The reset ends only when every outstanding P0/P1 from the three rounds has a recorded disposition, verified on the current head (fixed, or withdrawn by the reviewer with a stated reason). "No new P0/P1" is not enough: it says nothing about the old ones.
- Option (c) needs the written approval of the owner of the requirement being changed, recorded in the PR, and may never remove or weaken a security, merge-gate or contract requirement. A requirement held by another owner (a plan step, an interface contract, a guard test) is changed by that owner, not by the author of the PR that failed it.

## PR body

Maintain a `## Review` section naming which reviewer ran and the round count. When the GitHub Codex bot (`chatgpt-codex-connector`) did not review the current head, add this explicit attestation only after the review that did run completes, including a local Codex high review (replace the example SHA with the head actually reviewed):

```text
## Review

Fallback review: claude-sonnet on 89cda0610123456789abcdef0123456789abcdef — verdict: clean
```

The exact format is `Fallback review: <reviewer> on <sha> — verdict: <verdict>` on one plain-text line. Allowed reviewers: `codex` (local Codex, e.g. T3 Codex high), `cursor`, `superpowers`, `claude-sonnet`. Antigravity is retired (2.7.0) and review-gate 4.0.0 rejects its attestations. Allowed verdicts: `clean`, `findings fixed`. The SHA must be the full 40-hex current head OID (`gh pr view <n> --json headRefOid`); a prefix does not count. Lines containing `pending`, `running` or `TODO` are rejected, as are keyword-only prose, URLs and generated footers. After every push, rerun review before updating the attestation; never just copy the new SHA. See [review-gate](../review-gate/SKILL.md) for enforcement.

## Plan / spec PRs

One local adversarial pass **before** the first Codex review (exhaust pipeline/state/schema/auth/deploy/frontend/cross-plan classes). Then Codex. This is the one exception to "one primary reviewer per round": the local pass and the bot's first-head review are two sequential rounds, never one round with two reviewers.

## After the loop

In T3: hand the PR to `Traffic Cop · <repo>` (`traffic-cop.md`). Do not self-merge around a missing cop.

Install **`review-gate`** in the same repos so merge/CI enforcement matches this loop (conversation resolution + trusted `Review Gate` check).

## Related

- Full detail / CLI examples: `~/.claude/references/pr-review-loop.md`
- Merge discipline: skill `pr-merge-flow`
- Server + hook enforcement: skill `review-gate`
- Credit failover for stuck threads: `~/.claude/references/credit-failover.md`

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
