# Routed guard findings: one batch for review-gate 3.9.5 and pr-merge-flow 1.6.6 (plus the installer ancestor preflight)

Status: planned, no code. Owner: the claude-skills cop (`Traffic Cop · agents-environment-config`, MATT-23), who delegates the authoring. Priority: P1 for items 1 and 2, P2 for the rest. ETA: plan merged 2026-11-29; review-gate 3.9.5 and pr-merge-flow 1.6.6 PRs open by 2026-12-02. Tracker: the `PLACE:` row named in `plans/ROADMAP.md`.

## Why

Eleven findings were routed to this repo on the ACK log (Program Cop direction on work:cs-routing-status, 2026-11-29), and a twelfth (the installer ancestor preflight, Program Cop ruling on ACK log #103, work:review-gate-3-2-21) joined the batch. A read-only verifier reproduced each against `origin/main` (2a0c478) in a throwaway copy. Two are P1 (a guard allows what it must deny), eight are P2 (false blocks or a failed-closed edge; the twelfth is one of them), two are not findings. Each one is a defect in a script the repo ships, so each gets fixed at its source here, not patched in the repos that vendor it.

## Incumbent check

Every fix edits an existing function in `pr-guard.py` or `merge-guard.py` or the review-gate scripts and workflow. None adds a module. Where a helper already exists the fix reuses it: `payload_cwd` in `pr-guard.py` follows the order `merge-guard.py` already uses; `drop_text_args` and `TEXT_FLAGS` already exist and gain the missing forms; `ok_404` already exists and takes a tuple.

## Findings, verdicts and fixes

| ACK comment | Where | Verdict | Fix |
|---|---|---|---|
| 7243153089 (and 7245110284) | `check-security-scan.py`, `doctor-review-gate.py`: branch read with an unencoded slash | Real, P2 | Fixed in review-gate 3.9.4, **pending in PR #174** (open; main is review-gate 3.9.3 and pr-merge-flow 1.6.5). 3.9.5 is sequenced after #174 merges and carries its changes; the fleet sweep re-vendors the released bytes. |
| 7243344988 | `merge-guard.py:3949`: the local security lane runs first and the default-branch bytes are compared only after a non-zero exit, so a local lane that exits 0 is allowed | Reproduced, P1 | Fetch and compare the default-branch lane bytes before accepting exit 0, or run the fetched copy. Test: a tampered local lane that exits 0 is denied. |
| 7242803516 | `pr-guard.py:1360`: `payload_cwd` reads `dir_path`, `workdir`, top-level `cwd` only | Reproduced, P1 for harnesses that send `tool_input.working_directory` or `tool_input.cwd` | Read the tool-level directory fields (`dir_path`, `workdir`, `working_directory`, `tool_input.cwd`) before the session-level top-level `cwd`, so the directory the command runs in wins over the session default. Cover every shape with its own test: a payload with only a top-level `working_directory` (it must not fall back to the hook process's cwd), only `tool_input.working_directory`, only `tool_input.cwd`, and conflicting fields, where `{"cwd":"/tmp/session","tool_input":{"cwd":"/tmp/exec"}}` resolves to `/tmp/exec` and the same holds for a nested `working_directory`. Check `merge-guard.py`'s order against the same payloads and align it if it prefers the session `cwd`. |
| 7242686770 | `pr-guard.py:957/:830`: `ok_404` accepts one 404 message | Partly, P2, only for a red advisory check | Accept both ("Branch not protected" and "Required status checks not enabled") as a tuple. |
| 7245075550 | `pr-guard.py:1141/1257`: `ENV_SETTERS` matches in non-command positions (`gh pr merge export`, `--body-file export`, `-F export`) | Partly, P2 | Add `-F` and `--body-file` to `TEXT_FLAGS` (their values are inert text). Do **not** narrow `ENV_SETTERS` to the first word: `command export "$n=o/other"` and `builtin export ...` execute setters, and `n=GH_; n+=REPO` means no selector name is spelled. Instead resolve the effective command through wrappers (`command`, `builtin`, `env`), leading assignments, redirections and control prefixes, and deny any form that does not resolve. Tests: the wrapper forms stay denied; `gh pr merge export` and `--body-file export` stop being denied. |
| 7245092165 | `pr-guard.py:1151`: `drop_text_args` misses attached `-tVALUE` and `-bVALUE` | Reproduced, P2 | Handle the attached short-flag forms. |
| 7245150282 | `pr-guard.py:1233`: `gh pr create --title 'Fix GH_REPO handling during merge'` is blocked | Reproduced, P2 | Exempt only proven non-merge calls (a `gh pr create` whose title or body merely names a selector word) from `selector_risk`; every other command keeps today's independent fail-closed check. Do **not** gate `selector_risk` on `merge_calls()` being non-empty: `bash -c 'GH_REPO=o/other gh pr merge 5'` yields `merge_calls() == []` while `selector_risk()` returns `GH_REPO`, so that gate would allow an unchecked merge. Do **not** use a literal `pr\s+merge` pattern either: option-interleaved forms such as `gh pr -R owner/repo merge 5` would lose protection. Tests: the `bash -c` form and the interleaved form stay denied. Also the `<<` case at `:1241`: test whether `strip_comments_and_heredocs` changed the command. Tests: `gh pr create --title '...GH_REPO...'` passes; `gh pr -R owner/repo merge 5` stays protected. |
| 7247308043 | `merge-guard.py:2211`: `--subject 'let PATH include the toolchain'` is denied by `_ARITH_OPEN_RE` | Reproduced, P2 | Drop a `--subject` or `--body` value from the arithmetic scan only when it is a proven literal: single-quoted, or double-quoted with no `$`, backtick or `\`. A value with an expansion (`--subject "$((PATH=0))"`) stays in the scan, and an ambiguous parse stays denied. Test both the literal `let PATH include the toolchain` (allowed) and `"$((PATH=0))"` (denied). `_APPEND_ASSIGN_RE` at `:2507` is **not** narrowed: nested-subscript denial (`GH_REPO[a[0]]+=x`, pinned at `review-gate/tests/test_check_review_gate.py:921`) must keep working. Only the message wording that spans statements may change, and only inside the message, never the match. The wider allowlist question belongs to `2026-11-28-merge-guard-allow-one-merge-shape.md`; this row follows that plan and does not duplicate it. |
| 7247308043 (workflow half) | `review-gate-security-refresh.yml:71`: a mint-step failure on a push skips the re-fire step | Reproduced, P2, fails closed | `continue-on-error: true` on the mint step plus a warning; update `test_security_lane.py` lines 836 to 843. |
| 7247534250 | `check-review-gate.py:554`: the message says "whole first line" but a bare `not-a-finding:` does not match `_CLOSING_TOKEN` | Real, P2 (message) | Say `not-a-finding: <reason>` in the failure text. Test pins the wording against the regex. |
| 7245385854 | The `review:refresh` label is "not created" | **Not a finding.** Probed 2026-11-29: the label exists in claude-skills, and `POST /issues/<n>/labels` creates a missing label (probe label created and deleted). | Reply with the evidence. A repo-specific gap, if any, belongs to that repo's cop. |
| ACK log #103 (nevar-platform-ops), work:review-gate-3-2-21 | `install-workflow.py` `_dest_problem`: the preflight refuses a symlink or a directory at a destination, but not an existing non-directory ancestor (a file named `scripts`, `.github` or `.github/workflows`), so the `mkdir` after the first write crashes and leaves a partial install | Real, P2 | Extend `_dest_problem` (the incumbent every destination already passes through) to refuse any existing non-directory ancestor of every written path before the first write. Test: each ancestor as a regular file and as a symlink to one, with and without `--force`, exits 1 with `refusing to write` and the tree is unchanged. **Shipped in the review-gate 3.9.5 PR that carries this row** (`fix/install-workflow-ancestor-preflight`); the rows above land in follow-up 3.9.5 PRs. |
| 7243095224 | forged-detector tests have two owners: the review-gate installer and aec's hand-copied tests | Real, ownership | Owner: the aec cop with the claude-skills cop; the aec copy is replaced by the installer's own test pull, so there is one source. Filed as a separate aec plan step, outside this batch's code. |

## Design

- **Sequencing.** review-gate 3.9.5 branches from main after #174 (3.9.4) merges, so it carries that change; if #174 has not merged by then, the 3.9.5 PR waits.
- **Two versions, two PRs, one owner.** `pr-guard.py` and `pr-merge-flow` items go in pr-merge-flow 1.6.6. `merge-guard.py`, the lane fetch, the refresh workflow and the closing message go in review-gate 3.9.5. Each PR is one push per review round.
- **Rows are intent, not final code.** Each fix PR gets its own adversarial review; a row never loosens a check without a test that pins the stricter shape. Where a row and a guard's current fail-closed behavior disagree, the guard wins and the row is corrected in that PR.
- **Tests first.** Every row gets a test that fails on `main` and passes with the fix, and the fail-without-fix run is recorded in the PR body.
- **Mirrors.** Scripts mirrored at the repo root `scripts/` stay byte-identical (`test_this_repo_mirrors_are_byte_identical`).
- **Re-vendor.** After each release, the 33-repo sweep in `review-gate-stale-vendor-fleet.md` carries the new bytes.

## Done when

- Both PRs are merged through the cop with the gate green.
- Each row has a closing ACK reply with the merge SHA.
- No finding above reproduces against the released scripts.

## Not in this batch

The root-fence guard half ([registry fence](2026-11-23-pr-merge-flow-registry-fence.md), steps F1 to F4) keeps its own plan and schedule.
