---
status: approved
owner: claude-skills plan-labels author thread (work:plan-labels-vendored-p2s); claude-skills cop reviews
priority: P2
---

# plan-labels 1.1.0: heading links, reference links, and an installer that copies the enforce marker

Plan id: CS-PLAN-LABELS-P2S. Priority: P2 (stated in frontmatter; two false results in the lint and one silent switch from report-only to blocking in consumers; no data loss). Source: Codex review of bernierllc/nevar-aec-catalog#28 (vendors plan-labels 1.1.0 from claude-skills#199, a08f3176), threads r4801188049, r4801188063, r4801188073; ops ACK log FYI 7414585002 on bernierllc/nevar-platform-ops#218.

## Incumbent

`plan-labels/scripts/check-plan-labels.py` is the one owner of the ROADMAP link rules and `plan-labels/scripts/install-workflow.py` is the one owner of vendoring the skill into a consumer. Nothing else parses ROADMAP links or copies the skill, so all three fixes land in those two scripts and their tests. No new module.

## Findings, verified against 1.1.0 (a08f3176)

Each finding was reproduced in a scratch repo before this plan was written.

### F1. A link on a ROADMAP heading line is never validated

`check_roadmap()` (check-plan-labels.py, lines 317-344) walks the ROADMAP body. When a line matches `HEADING` it updates the section stack and `continue`s (line 332), so the link checks below it (does the target resolve, does the section agree with the plan's `status:`) never run for that line. `links()` (line 204) does collect heading-line links, so `run()` counts the plan as "linked from ROADMAP" even though its link was never checked.

Repro: a ROADMAP containing `## [Missing](nope.md)` exits 0; the broken link is not reported.

Root cause: section tracking and link checking share one loop branch, and the heading branch exits early.

### F2. Reference-style links are not resolved

`LINK` matches inline links only (`](target)`). CommonMark reference links, `[A][a]` (full), `[a][]` (collapsed) and `[a]` (shortcut) with a definition line `[a]: a.md`, are invisible to both `links()` and `check_roadmap()`.

Repro: a ROADMAP with `- [A][a]: first` and `[a]: a.md` exits 1 with `plans/a.md:1: [listed] not linked from plans/ROADMAP.md`. A valid link is reported as a violation.

Root cause: the link grammar implements one of CommonMark's two link forms.

### F3. The installer copies the source repo's `enforce` marker into the consumer

`install-workflow.py` `replace_dir()` runs `shutil.copytree(src, new, ignore=SKIP, dirs_exist_ok=True)` with `SKIP = shutil.ignore_patterns(".*", "__pycache__", "tests")`. `enforce` is not in SKIP, so a source copy that carries the marker (any enforcing repo, such as nevar-plan, used as the source) installs it into the consumer. Once the copied marker is staged, the hook runs `--staged` (blocking) instead of `--report`. SKILL.md says `--enable` is the only supported way to create the marker; this path bypasses it. The follow-on `if (dest / "enforce").is_file(): shutil.copy2(...)` correctly keeps a consumer's own marker on `--force`, and must stay.

Repro: installing from a source copy that has `enforce` into a fresh repo leaves `.claude/skills/plan-labels/enforce` in the consumer.

Root cause: the copy ignores by pattern list, and the marker was never added to it.

## Steps

1. **Characterize first.** Add failing tests that pin each finding as reproduced above:
   - `tests/test_check_plan_labels.py`: a heading-line link to a missing file is reported; a heading-line link in a `Future` section to an `approved` plan is a `[label-location]` violation; a plan linked only from a heading counts as listed and is checked.
   - `tests/test_check_plan_labels.py`: full, collapsed and shortcut reference links to existing plans count as listed and produce no violation; a reference whose definition points at a missing file is reported; labels match after CommonMark normalization (Unicode case fold, internal whitespace collapsed); the first of duplicate definitions wins; a definition with an optional title, or split across lines, parses whole and its title is never scanned as a reference; a definition inside a fenced or indented code block is ignored; an unused definition does not count as listing a plan; a use in a `Future` section whose definition sits in another section is judged by the use's section.
   - `tests/test_check_plan_labels.py`: reference links from a plan to a reference document keep that document reachable; in `--staged` mode, removing or retargeting the last reference link to a plan, or changing only an unstaged definition, gives the same result inline links give today (`run()` and `staged_scope()` both read `links()`).
   - `tests/test_install_and_hook.py`: a fresh install from a source copy that contains `enforce` leaves no marker, including a vendored-from-vendored install, and after staging that install the `hooks.json` hook still runs `--report`; `--force` over a consumer without a marker leaves none; `--force` over a consumer with its own marker keeps it.
2. **F1.** In `check_roadmap()`, update the section stack for a heading line, then fall through to the same link checks every other line gets. The heading's own section applies to its link.
3. **F2.** Parse link reference definitions (`^ {0,3}\[label\]:\s*<?dest>?` with an optional title, outside fenced and indented code; first definition wins) into a lookup table only. Emit and validate a link at each full, collapsed or shortcut reference *use*, with the use's line and section, feeding both `links()` and `check_roadmap()` so the "listed" set and the validated set are the same set. A definition with no use emits nothing.
4. **F3.** Add `"enforce"` to `SKIP` in `install-workflow.py`; keep the existing preservation of the consumer's own marker. Update the SKILL.md sentence on the marker to say the installer never copies it.
5. **Version.** plan-labels 1.2.0 (minor: reference-link support is additive behavior, and F1/F3 change lint and install results, so this is not a no-behavior-change patch under the repo's CLAUDE.md). Bump `SKILL.md` and `hooks.json`, run `python3 scripts/generate-manifest.py`, commit `skills-manifest.json`. `python3 scripts/check-version-bumps.py origin/main` passes.
6. **Review and merge.** Adversarial review per the repo's skill path; the claude-skills cop merges.
7. **Consumers re-vendor** with `install-workflow.py --force` from the merged 1.2.0, through each repo's own cop. Vendored trees are never hand-patched.

## Affected surfaces

| Surface | Change |
|---|---|
| `plan-labels/scripts/check-plan-labels.py` | F1, F2 |
| `plan-labels/scripts/install-workflow.py` | F3 |
| `plan-labels/tests/test_check_plan_labels.py`, `test_install_and_hook.py` (helpers in `helpers.py`) | new characterization tests; `test_no_maintainer_defaults.py` must still pass |
| `plan-labels/SKILL.md`, `plan-labels/hooks.json` | version 1.2.0; marker sentence |
| `skills-manifest.json` | regenerated |
| bernierllc/nevar-aec-catalog#28 (vendors 1.1.0, no marker) | re-vendor 1.2.0 before or after merge, per its cop; threads r4801188049, r4801188063, r4801188073 close against this plan's Tracker row |
| bernierllc/nevar-plan (vendored 1.1.0, `enforce` committed, enforcing) | re-vendor 1.2.0; its own marker stays (step 1 test pins this) |
| bernierllc/tools (vendored 1.0.0, no marker) | re-vendor 1.2.0 on its next plan-labels update |
| agents-environment-config `plans/2026-12-03-plan-label-lint.md` (SRA-P42) | no change; consumer adoption steps there pick up 1.2.0 |

## Done when

- The three repros above exit with the correct result on 1.2.0, each pinned by a test that failed on 1.1.0.
- The full plan-labels suite and the repo gates (version bump, manifest) pass in CI.
- The claude-skills cop has merged 1.2.0, and this plan's Tracker row links the merge.
- Each consumer listed above has a re-vendor PR or a recorded decision from its cop.

## Out of scope

- Hand-patching any vendored copy.
- Other CommonMark link forms (autolinks `<a.md>`, HTML `<a href>`); ROADMAPs do not use them today. If one appears, it is a new finding.
- The repo's own 61 existing `--report` violations in claude-skills `plans/`; that sweep is SRA-P41's.
