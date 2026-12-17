---
name: plan-labels
description: Use when a repo keeps plan files (plans/, .plans/, docs/**/plans/, packages/*/plans/) and needs every plan to carry a valid status label, an owner and a ROADMAP link, when wiring the plan-label lint into a repo's CI and pre-commit hook, or when a commit or CI run fails with a `[status]`, `[owner]`, `[done]`, `[listed]`, `[label-location]` or `[pseudo-label]` plan-labels error. One stdlib Python check, run whole-tree in CI and on the git index at pre-commit, with a --report mode for sweeps.
version: 1.2.2
author: Bernier LLC
---

# Plan labels: every plan says whether it is approved, parked or finished

A plan file is approved work unless it says otherwise, so the label has to be in one place a script can read. `check-plan-labels.py` is the one owner of these rules. A repo that already checks some of them in its own validator retires the overlapping rules there (see the end of this file), so the two never drift apart.

## What counts as a plan

Scan roots, searched recursively:

- `plans/` and `.plans/` at the repo root
- `docs/**/plans/`
- `packages/*/plans/`

Anything under a directory named `archive/`, `completed/` or `node_modules/` is skipped: archived plans are out of scope, and dependencies are never walked.

The whole-tree check reads only paths git tracks or would track (`git ls-files --cached --others --exclude-standard`), so gitignored build output under a scan root, such as a generated `docs/**/dist/`, is never a plan. A tracked file deleted from the working tree is not checked. When git cannot list everything (it fails, or reports a directory it could not open), the check exits 2 rather than pass on a partial list.

Fenced code follows CommonMark (a fence closes only on a bare run of the same character at least as long as the opener), matching the `tools` notion-sync-check. Inside a scan root, every `.md` file is a **plan** except:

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
python3 .claude/skills/plan-labels/scripts/check-plan-labels.py            # whole tree: tracked and untracked, not ignored (CI)
python3 .claude/skills/plan-labels/scripts/check-plan-labels.py --staged   # what the commit will contain (pre-commit)
python3 .claude/skills/plan-labels/scripts/check-plan-labels.py --report   # counts per rule, exit 0 unless the check cannot run (2)
python3 .claude/skills/plan-labels/scripts/check-plan-labels.py --enable   # turn on the blocking pre-commit hook (see below)
```

Exit codes: `0` clean, `1` violations, `2` the check itself could not run (unreadable file, git error, bad flag). A crash never reads as clean.

Each violation prints as `path:line: [rule] message. Fix: ...`.

**`--staged`** reads only the git index and the tree it produces (one tree id from `git write-tree`: the paths, the file contents and the set of touched paths are all read from that tree and from HEAD's tree, so an index change while the check runs cannot make them disagree), never the working tree, so unstaged edits neither hide nor cause failures. When it reads the tree it takes the index lock (`git write-tree`), so it fails with exit 2 (never a wrong answer) while another git process holds it. All modes must run from the worktree's top directory and exit 2 from anywhere else (a subdirectory, a parent directory with `GIT_DIR` set, inside `.git`, a bare repo), where they would see part of the tree or another tree. It reports violations for the paths the commit touches, plus every doc linked from the HEAD or index version of a touched ROADMAP or plan: a commit that only edits a ROADMAP and drops an unchanged plan's last link still fails. A commit that touches nothing under a scan root exits 0 at once. The same rules apply mid-merge, because the index is what the merge commit will hold.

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
4. Install the pre-commit hook: `aec` installs the `git` entry in this skill's `hooks.json` into the repo's active hooks directory. It starts in report-only mode, so installing it never blocks a commit for plan problems (it still blocks when git itself cannot be read, see below).
5. Once `--report` reads 0 violations, enable enforcement: run `--enable` and commit the marker file it writes (below).

### The enforce marker

The pre-commit hook blocks only in a repo that has opted in by committing `.claude/skills/plan-labels/enforce`. Without that file the hook runs `--report`, prints the counts and a one-line note to stderr, and lets the commit through. A fresh install on a repo whose plans are not yet clean therefore cannot block anyone.

`check-plan-labels.py --enable` is the only supported way to create the marker. Run it from the repository root (elsewhere it exits 2 and writes nothing). It checks the whole tree (tracked and untracked, not ignored) first and refuses (exit 1, listing every violation) while any remain. It also refuses (exit 2) when git ignores the marker path, since an ignored marker would never be committed. On a clean tree it writes the file and names it; commit it. `install-workflow.py --force` keeps an existing marker when it refreshes the vendored copy. To stop enforcing, delete the marker and commit that.

### The pre-commit hook

The hook decides from the tree the commit will hold (`git write-tree`), not from the index listing or the working tree: it is blocking (`--staged`) when `.claude/skills/plan-labels/enforce` is in that tree, else `--report`. An intent-to-add entry, a case-variant name or an unstaged deletion therefore cannot change the mode. It then runs, in order:

1. the checker `.claude/skills/plan-labels/scripts/check-plan-labels.py` as it is in that tree, which must be a regular file (a symlink is refused). It is read once into a private directory (`mkdir -m 700`, which refuses an existing path) inside the repo's own git directory, named `plan-labels.<hook pid>` (never a shared `TMPDIR`, where another user could swap the directory after the hash check) and run as `python3 -I <file>`. The trap is installed before the directory is made, and it removes that file and directory on every exit. `HUP`, `INT` and `TERM` are recorded, not acted on at once, so a signal can never cut the cleanup short; the cleanup itself ends by failing the hook (exit 1) when a signal was recorded, so no signal timing can let a commit through, and the checker is not started once one has been recorded. The cleanup only runs for a directory this hook made itself, which it knows only because `mkdir` reported success (a name already taken, or a `mkdir` killed before it reported, makes the hook fail and leaves that path untouched; a `mkdir` killed after it created the directory can leave a stale `plan-labels.<pid>` behind, which can block a later enforcing commit if its PID is reused), and only for a real directory, never a symlink, so a planted link at that name cannot make it delete another file. The hook's own shell (the one whose pid names the directory) also records `HUP`, `INT` and `TERM` and waits for the check to finish and clean up before it exits 1, so a signal sent to that shell alone cannot orphan the checker or leave the directory behind. Traps an earlier line of the same hook file set are put back afterwards where the shell can report them (macOS `/bin/sh`, bash); under dash they cannot be read back and are cleared, and a DEBUG trap that prints while they are read corrupts the readback, which can lose the earlier traps or run what it printed, so an earlier hook line must not print from a DEBUG trap. The hook never asks `aec` to run a checker: an `aec` on `PATH` can resolve to the working tree, which a commit has not yet reviewed, so a repo without the vendored checker in the commit gets the install message instead. The read must exit 0, the file must not be empty, and its raw hash (`git hash-object --no-filters`) must equal the blob id, so a truncated or failed read blocks the commit instead of running a partial script. It never runs the working-tree file, and it never falls back to HEAD's copy: a commit that deletes the checker while keeping the marker is blocked, because the commit would hold a marker with nothing to enforce it;
2. else it reports that no checker was found, naming the install command (a failure in enforce mode).

Every git call that decides the mode or selects the checker is checked by its exit status, and an error blocks the commit; in enforce mode so does a failed read or hash of the checker. All of its output goes to stderr. The hook resets what an earlier hook in the same file could have changed (the working directory, `IFS`, `set -u`, globbing, the pathspec variables) and sets `GIT_NO_REPLACE_OBJECTS=1`, so a `git replace` ref cannot make it read or run a different tree than the commit will hold. In enforce mode it runs in a subshell ending `|| exit 1`, so a failing check cannot be masked by a later command in the same hook file, and a checker that cannot run (exit 2, or no checker at all) fails the commit and says why. In report-only mode a checker that cannot run is named on stderr and does not fail the commit; the only report-mode failures are errors reading the index or the commit tree itself (`write-tree`, the marker lookup, the checker lookup), which block because the hook cannot trust what it read.

Limit: a different pre-commit hook that changes the index after this one has run, or an earlier hook in the same file that changes into another repository (the hook then sees that repository, not this one), is outside what this hook can guard, and CI's whole-tree check does not catch every such change either (a checker replaced by an empty one passes both). Keep other index-changing hooks ahead of this one.

## A repo that already validates plans

Some repos have their own plan validator (a `check-plan-sync` style script that syncs plans to a tracker). Keep it for what only it knows (tracker ids, sync state), and delete its copies of the rules above in the same PR that wires this check in. Two checks enforcing one rule drift apart and block where nobody is looking.

## Grouping Dependabot updates

By default Dependabot opens one PR per action per workflow file, and every one of those PRs restarts CI and review. Grouping folds them into one PR. This is documentation only: `install-workflow.py` never writes `.github/dependabot.yml`, so add it yourself. The comment names every workflow file the installer writes (a `tests` check fails when this list falls behind the installer).

```yaml
# .github/dependabot.yml
version: 2
updates:
  - package-ecosystem: "github-actions"
    directory: "/"
    schedule:
      interval: "weekly"
    groups:
      # One PR for every action bump in the workflow file this skill installs:
      #   .github/workflows/plan-labels.yml
      github-actions:
        patterns:
          - "*"
```

If the file already has a `github-actions` entry, add only the `groups:` block to it.

## Updating

`aec install skill plan-labels` upgrades the installed skill. Rerun `install-workflow.py --force` in each repo to refresh the vendored copy and the workflow, and commit both.
