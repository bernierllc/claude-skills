---
name: plan-labels
description: Use when a repo keeps plan files (plans/, .plans/, docs/**/plans/, packages/*/plans/) and needs every plan to carry a valid status label, an owner and a ROADMAP link, when wiring the plan-label lint into a repo's CI and pre-commit hook, or when a commit or CI run fails with a `[status]`, `[owner]`, `[done]`, `[listed]`, `[label-location]` or `[pseudo-label]` plan-labels error. One stdlib Python check, run whole-tree in CI and on the git index at pre-commit, with a --report mode for sweeps.
version: 1.1.2
author: Bernier LLC
---

# Plan labels: every plan says whether it is approved, parked or finished

A plan file is approved work unless it says otherwise, so the label has to be in one place a script can read. `check-plan-labels.py` is the one owner of these rules. A repo that already checks some of them in its own validator retires the overlapping rules there (see the end of this file), so the two never drift apart.

## What counts as a plan

Scan roots, searched recursively:

- `plans/` and `.plans/` at the repo root
- `docs/**/plans/`
- `packages/*/plans/`

Anything under a directory named `archive/`, `completed/` or `node_modules/` is skipped: archived plans are out of scope, and dependencies are never walked. Fenced code follows CommonMark (a fence closes only on a bare run of the same character at least as long as the opener), matching the `tools` notion-sync-check. Inside a scan root, every `.md` file is a **plan** except:

- `ROADMAP.md` and `README.md`;
- a **reference** doc: frontmatter `kind: reference`, or a name ending `-spec.md`, `-inventory.md` or `-notes.md`. A reference doc must be linked from a plan or a ROADMAP.

A file with no frontmatter is a plan (and fails the status and owner rules until it gets frontmatter).

## The rules

| Rule | Fails when |
|---|---|
| `status` | frontmatter `status:` is missing or not one of `approved`, `future`, `backlog`, `done`, `superseded` |
| `owner` | frontmatter `owner:` is missing or empty |
| `done` | a `done` or `superseded` plan still has an open task (`- [ ]`, `* [ ]`, `+ [ ]`, `1. [ ]`, `1) [ ]`, at any indent, outside code fences); a `superseded` plan has no `superseded_by:` naming an existing file |
| `listed` | the plan is not linked from its scan root's `ROADMAP.md` (else from the repo-root `plans/ROADMAP.md` or `.plans/ROADMAP.md`); a relative `.md` link in a ROADMAP points at nothing |
| `label-location` | a park label sits anywhere but frontmatter `status: future\|backlog` or a `(Future)` / `(Backlog)` suffix at the very end of a heading: a `Status: Backlog` body line, a bold `**Backlog**` prefix, a suffix mid-heading; or a ROADMAP `Future`/`Backlog` section lists a plan whose `status:` says otherwise |
| `pseudo-label` | `Later`, `Tier <n>`, `scheduling pending` or `Ready to begin` appears in a heading, a frontmatter value, a `Status:`/`Priority:` line, or the lead text of a ROADMAP list item |
| `allow-reason` | an allow comment has no reason |

A minimal plan:

```markdown
---
status: approved
owner: payments-team
---

# Invoice retries

## Step 3: dead-letter queue (Future)
```

### Exempting one line

Put `<!-- plan-labels: allow <reason> -->` on the line. The reason is required and is printed on every run, so an exemption is always visible:

```markdown
## Later: what the vendor calls this phase <!-- plan-labels: allow quoting the vendor's own phase name -->
```

## Running it

From the repo root:

```bash
python3 .claude/skills/plan-labels/scripts/check-plan-labels.py            # whole working tree (CI)
python3 .claude/skills/plan-labels/scripts/check-plan-labels.py --staged   # what the commit will contain (pre-commit)
python3 .claude/skills/plan-labels/scripts/check-plan-labels.py --report   # counts per rule, always exit 0
python3 .claude/skills/plan-labels/scripts/check-plan-labels.py --enable   # turn on the blocking pre-commit hook (see below)
```

Exit codes: `0` clean, `1` violations, `2` the check itself could not run (unreadable file, git error, bad flag). A crash never reads as clean.

Each violation prints as `path:line: [rule] message. Fix: ...`.

**`--staged`** reads only the git index (`git ls-files`, `git show :path`), never the working tree, so unstaged edits neither hide nor cause failures. It reports violations for the paths the commit touches, plus every doc linked from the HEAD or index version of a touched ROADMAP or plan: a commit that only edits a ROADMAP and drops an unchanged plan's last link still fails. A commit that touches nothing under a scan root exits 0 at once. The same rules apply mid-merge, because the index is what the merge commit will hold.

## Installing it in a repo

1. Install the skill (`aec install skill plan-labels`, or copy this directory).
2. From the repo root, run the installer:

   ```bash
   python3 <this skill>/scripts/install-workflow.py
   ```

   It vendors this skill to `.claude/skills/plan-labels/` (without its tests) and writes `.github/workflows/plan-labels.yml` with the push trigger set to the repo's default branch (from `origin/HEAD`, else `main`, with a note). It writes nothing and exits 1 when:
   - a destination or a directory above it is a symlink or leaves the repo;
   - plans live in a top-level directory the check never scans (`planning/`, `my-plans/`): move them to `plans/` first, or the check passes on an empty tree;
   - `plans/` or `.plans/` is ignored by git: CI would never see it.

   An existing copy is kept unless you pass `--force`.
3. Run `--report`, fix what it lists (or get the repo's plan sweep to 0 first), then commit both paths. CI runs the committed copy, so a change to the checker is checked by itself.
4. Install the pre-commit hook: `aec` installs the `git` entry in this skill's `hooks.json` into the repo's active hooks directory. It starts in report-only mode, so installing it never blocks a commit.
5. Once `--report` reads 0 violations, enable enforcement: run `--enable` and commit the marker file it writes (below).

### The enforce marker

The pre-commit hook blocks only in a repo that has opted in by committing `.claude/skills/plan-labels/enforce`. Without that file the hook runs `--report`, prints the counts and a one-line note to stderr, and lets the commit through. A fresh install on a repo whose plans are not yet clean therefore cannot block anyone.

`check-plan-labels.py --enable` is the only supported way to create the marker. Run it from the repository root (elsewhere it exits 2 and writes nothing). It checks the whole working tree first and refuses (exit 1, listing every violation) while any remain. It also refuses (exit 2) when git ignores the marker path, since an ignored marker would never be committed. On a clean tree it writes the file and names it; commit it. `install-workflow.py --force` keeps an existing marker when it refreshes the vendored copy. To stop enforcing, delete the marker and commit that.

### The pre-commit hook

The hook picks its mode from the enforce marker: `--staged` (blocking) when `.claude/skills/plan-labels/enforce` is in the git index (committed, or staged in this commit), else `--report`. It reads the index, not the working tree, so deleting the file without committing that deletion does not turn enforcement off. It then runs, in order:

1. the copy of `.claude/skills/plan-labels/scripts/check-plan-labels.py` in the git index, else the one in HEAD, read once into a private temp file (`mktemp`) and run as `python3 -I <file>`. The read must exit 0 and the file's raw hash (`git hash-object --no-filters`) must equal the blob id, so a truncated or failed read blocks the commit instead of running a partial script. It never runs the working-tree file, so an unstaged edit to the checker cannot change the result; a staged edit is what the commit will hold, so it is what runs;
2. else, in report-only mode only, `aec run-script skill:plan-labels check-plan-labels.py -- --report`. Enforce mode never trusts this fallback, because a successful aec run does not prove the committed checker ran;
3. else it reports that no checker was found, naming the install command (a failure in enforce mode).

The temp file lives in a private directory made with `mktemp -d`, and the hook refuses to run an empty checker (an intent-to-add entry lists as an empty blob). Limit: a different pre-commit hook that changes the index after this one has run is outside what this hook can guard; CI runs the whole-tree check on the pushed commit and catches it there.

Every git lookup the hook makes (marker, index, HEAD) is checked by its exit status: a lookup that errors blocks the commit (enforce mode is decided from the exact marker path only, so a tracked file under that path is not the marker). All of its output goes to stderr. In enforce mode it runs in a subshell ending `|| exit 1`, so a failing check cannot be masked by a later command in the same hook file, and a checker that cannot run (exit 2, or no checker at all) fails the commit and says why. In report-only mode nothing fails the commit: a checker that cannot run is still named on stderr, next to the note on how to enable enforcement.

## A repo that already validates plans

Some repos have their own plan validator (a `check-plan-sync` style script that syncs plans to a tracker). Keep it for what only it knows (tracker ids, sync state), and delete its copies of the rules above in the same PR that wires this check in. Two checks enforcing one rule drift apart and block where nobody is looking.

## Updating

`aec install skill plan-labels` upgrades the installed skill. Rerun `install-workflow.py --force` in each repo to refresh the vendored copy and the workflow, and commit both.
