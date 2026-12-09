# The READY note

Every side session ends by writing one, in the notes folder, named
`<short name>-READY-<row>.md` (the short name is defined in the brief). The coordinator re-measures it before recording anything, so
every value must be measurable: full paths, full SHA-256 values, commands that can be re-run.

Keep the section order. Write "none" rather than dropping a section.

```markdown
# <short name> READY: <row> r<round> (<one-line subject>)

None of the brief's Never actions were taken, and no ledger or review log was edited. <Anything
else not done that the reader might assume was.>

**Fingerprint (verbatim):** `<fingerprint line from the review skill's fingerprint command>`
<or "none: no reviewer round for this row">

## Paths, hashes, ids

| What | Path | SHA-256 |
|---|---|---|
| Handoff / design / draft | `<absolute path>` | `<full hash>` |
| Patch | `<absolute path>` | `<full hash>` |
| Evidence per-file hash list | `<absolute path>` | `<full hash of the list file>` |
| Worktree (uncommitted) | `<absolute path>`, branch <name> | see the fingerprint below |
| Other worktrees I made (rebase, negative-control scratch, a batch row's), one per line, or "none" | `<absolute path>`: <what it was for> | n/a |

**Worktree fingerprint:** `<the 64-character hash from: measure_ready.py worktree-hash <worktree>>`

The command prints `worktree-hash <hash> files=<n> head=<commit>`; write the hash alone. The
whole line is also accepted.

A per-file hash list has one `<sha256>  <path>` line per file, each path absolute or relative to
the worktree or to the list's own folder (never to a subfolder: those entries read "missing").

A patch includes new files with `git diff --no-index /dev/null <file>` (exit 1 means it differs,
not an error), never `git add -N`: that writes the worktree's index, which changes the worktree
fingerprint and can carry an intent-to-add entry into a landing commit.

Write every path and hash in backticks, one path and one full hash per line, so the coordinator's
`measure_ready.py check` can read them. Write each path in full, from `/`: a shortened path
(`…/name.md`) cannot be measured and fails the check. Compute the worktree fingerprint as your last act, after
every edit: any later change to the worktree makes the coordinator's check fail.

Base: <full commit>. Stacked on, in landing order (one patch per line, or "not stacked"):
- `<absolute patch path>` `<full hash>`
Ids: <decision, handoff, ready ids from the review skill, if any>.

## Checks

One line per check: the command or tool, its result, and the log path. Include the build gate
readings before each run, the wait for a build slot before each run (from `build_slot:` lines),
any "gate passed without measuring" line (the gate could not take a reading, so it did not check
it), any build stopped under memory pressure (exit 76) and its rerun,
and what was left on disk (simulators, build folders) and why.

**Context:** baseline <tokens> (your first `get_usage` reading after the brief's opening reads,
before your first change); startup: <its `get_usage` categories with tokens, largest first>; now <tokens> of <window> (measured just before writing this note), so
<tokens> since baseline; checkpoint first written at <tokens> (the reading just before your first
checkpoint write) | checkpoint not needed (below the figure); compacted since the brief: <yes | no>;
handoff: <context | none>. Write
"handoff: context" when you stopped mid-row past the brief's hard ceiling or after a compaction,
and say where you stopped in Notes for the coordinator. If the tool is missing or unavailable, write "unmeasured"
and why. The coordinator uses this to decide whether your next round goes to you or a successor.

## Negative controls

Count; where the predictions file is (written before any control ran); how many matched; each miss
with its explanation; what no test or control covers.

## Fresh-context check

<If one ran: points raised, each with its disposition (fixed, rebutted, deferred, referred);
whether the fixes got a second pass.>

## Open decisions

One row per decision or open finding. Every row has a likelihood, written level first as
`references/likelihood.md` shows (for example `🟡 **Unlikely** · 5g (reasoned)`), or on the user's
own scale when the brief names one, or a citation of another row's rating that names the row
(`per A858`, `same as W-3 and W-4`); "per those rows" names none. `measure_ready.py` fails a row
whose Likelihood cell has neither, and lists each citation so the coordinator checks the cited row
has a rating.

| Row | Decision or finding | Likelihood | Before / after for the user | Data at risk | Recommendation |
|---|---|---|---|---|---|

## Bug-echo candidate

<The pattern the fix corrected, in one sentence a scan can search for; the files and lines where
you fixed it; the recommended mode (identify-only or identify-and-fix) under the project's
after-fix rule, with the reason. Or "none: <why>" for a mechanical change, a design row, or a
pattern an earlier scan already covered (name it).>

## Proposed ledger text

The exact text for the coordinator to append, per row it touches. State the status cell's length
after the append, measured, and the budget it must stay under. New rows: suggested text and
fields, none created.

## Routing message

<Verbatim from the handoff's last section, in a text block, or "none".>

## Notes for the coordinator

Deviations from the brief or design, self-caught errors and where they are logged, and anything
the coordinator must not assume.
```

Do not write a finish time in the text. The coordinator takes times from the file's stamp.
