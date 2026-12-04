#!/usr/bin/env python3
"""Vendor the plan-labels skill into the current repo and install its CI workflow.

Usage (from the repo root):
  install-workflow.py           write .claude/skills/plan-labels/ and .github/workflows/plan-labels.yml
  install-workflow.py --force   also replace an existing copy of either

It refuses, writing nothing, when:
  - a destination, or a directory above it, is a symlink or leaves the repo;
  - the repo keeps plans in a top-level directory the check never scans (e.g. `planning/`): the check would pass
    on an empty tree, so move the plans to `plans/` first;
  - a scan root (`plans/`, `.plans/`) exists but git ignores it: CI would never see those plans.
Python 3.9+, stdlib only. Exit codes: 0 installed (or already current), 1 refused, 2 bad arguments.
"""
from __future__ import annotations

import os
import shutil
import stat
import subprocess
import sys
import tempfile
from pathlib import Path

SCAN_ROOTS = ("plans", ".plans")  # top-level ones; docs/**/plans and packages/*/plans are found by the check itself
VENDORED_SKILL = Path(".claude") / "skills" / "plan-labels"
WORKFLOW = Path(".github") / "workflows" / "plan-labels.yml"
SKIP = shutil.ignore_patterns(".*", "__pycache__", "tests")  # what a repo needs is the checker, not our test suite


def _first_symlink(root: Path, dest: Path) -> Path | None:
    """The first component below `root`, down to and including `dest`, that is a symlink (or a Windows reparse
    point); None when there is none or the path is absent from some point down.
    shortcut: an lstat walk, not race-safe against a link planted mid-install; upgrade to review-gate's dir-fd
    walk if this ever runs where an attacker shares the checkout."""
    node = root
    parts = dest.relative_to(root).parts
    for i, part in enumerate(parts):
        node = node / part
        try:
            st = os.lstat(node)
        except FileNotFoundError:
            return None
        except OSError:
            return node  # cannot be inspected: refuse rather than assume clean
        if stat.S_ISLNK(st.st_mode) or getattr(st, "st_file_attributes", 0) & getattr(
                stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0):
            return node
        if i == len(parts) - 1 or not stat.S_ISDIR(st.st_mode):
            return None
    return None


def dest_problem(skill_root: Path, root: Path, dest: Path) -> str | None:
    """Why `dest` may not be written: a symlink on the way, a file where a directory must go, outside the repo,
    or overlapping this installer's own skill directory."""
    link = _first_symlink(root, dest)
    if link:
        return f"{link} is a symlink, so what it reaches is not this repo's"
    for ancestor in dest.relative_to(root).parents:
        blocker = root / ancestor
        if ancestor.parts and os.path.lexists(blocker) and not blocker.is_dir():
            return f"{blocker} exists and is not a directory"
    if dest == root / VENDORED_SKILL and os.path.lexists(dest) and not dest.is_dir():
        return f"{dest} exists and is not a directory"
    real, src = dest.resolve(), skill_root.resolve()
    if root.resolve() not in real.parents:
        return f"{real} is outside {root.resolve()}"
    if real != src and (src in real.parents or real in src.parents):  # real == src: run from the vendored copy
        return f"it overlaps this installer's own skill at {src}"
    return None


def plans_problem(root: Path) -> str | None:
    """Why this repo's plans would escape the check, or None."""
    for d in sorted(root.iterdir()):
        name = d.name
        if (name in SCAN_ROOTS or "plan" not in name.lower() or d.is_symlink() or not d.is_dir()
                or not any(d.rglob("*.md"))):
            continue
        return (f"{name}/ holds markdown but is not a scan root, so the check would never see it. "
                f"Move those plans to plans/ (or .plans/), then rerun")
    for name in SCAN_ROOTS:
        if not (root / name).is_dir():
            continue
        p = subprocess.run(["git", "check-ignore", "-q", f"{name}/"], cwd=root, capture_output=True)
        if p.returncode == 0:
            return (f"{name}/ is ignored by git, so CI would never see those plans. Remove the ignore rule "
                    f"(`git check-ignore -v {name}/` names it) and commit the plans, then rerun")
        if p.returncode != 1:
            return f"git check-ignore failed ({p.stderr.decode(errors='replace').strip()}); run this from a git repo"
    return None


def default_branch(root: Path) -> str:
    p = subprocess.run(["git", "symbolic-ref", "--short", "refs/remotes/origin/HEAD"], cwd=root,
                       capture_output=True, text=True)
    if p.returncode == 0 and p.stdout.strip().startswith("origin/"):
        return p.stdout.strip()[len("origin/"):]
    print("note: origin/HEAD is not set, so the workflow's push trigger uses `main`; edit "
          f"{WORKFLOW} if the default branch differs (or run `git remote set-head origin -a` and rerun --force)")
    return "main"


def replace_file(data: bytes, dest: Path) -> None:
    """Write `data` to a fresh sibling and rename it over `dest`: never writes through a link or a shared inode."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=f".{dest.name}.new-", dir=dest.parent)
    try:
        with os.fdopen(fd, "wb") as out:
            out.write(data)
        os.chmod(tmp, 0o644)
        os.replace(tmp, dest)
    except BaseException:
        if os.path.lexists(tmp):
            os.unlink(tmp)
        raise


def replace_dir(src: Path, dest: Path) -> None:
    """Copy `src` beside `dest`, then swap it in. The old tree is deleted only after the new one is in place."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    new = Path(tempfile.mkdtemp(prefix=f".{dest.name}.new-", dir=dest.parent))
    old = dest.with_name(f".{dest.name}.old")
    try:
        shutil.copytree(src, new, ignore=SKIP, dirs_exist_ok=True)
        if (dest / "enforce").is_file():  # the repo's committed opt-in; a refresh must not turn enforcement off
            shutil.copy2(dest / "enforce", new / "enforce")
        if dest.exists():
            if os.path.lexists(old):
                raise SystemExit(f"error: {old} is left from an interrupted install; delete it and rerun. "
                                 "Nothing was changed.")
            dest.rename(old)
        new.rename(dest)
    except BaseException:
        shutil.rmtree(new, ignore_errors=True)  # our own temp copy
        if os.path.lexists(old) and not dest.exists():
            old.rename(dest)  # put the previous copy back
        raise
    if old.exists():
        shutil.rmtree(old)


def main(argv: list[str]) -> int:
    if set(argv) - {"--force"} or len(argv) > 1:
        print(__doc__, file=sys.stderr)
        return 2
    force = argv == ["--force"]
    skill_root = Path(__file__).resolve().parents[1]
    template = skill_root / "templates" / "plan-labels.yml"
    root = Path.cwd()
    if not (root / ".git").exists():
        print("error: run this from the root of a git checkout", file=sys.stderr)
        return 1
    skill_dest, workflow_dest = root / VENDORED_SKILL, root / WORKFLOW
    for dest in (skill_dest, workflow_dest):  # every refusal before the first write
        problem = dest_problem(skill_root, root, dest)
        if problem:
            print(f"error: refusing to write {dest}: {problem}. Nothing was written.", file=sys.stderr)
            return 1
    problem = plans_problem(root)
    if problem:
        print(f"error: {problem}. Nothing was written.", file=sys.stderr)
        return 1

    if skill_dest.resolve() == skill_root.resolve():
        print(f"in place: {skill_dest} is the copy running this installer")
    elif skill_dest.exists() and not force:
        print(f"already exists: {skill_dest} (pass --force to replace it)")
    else:
        replace_dir(skill_root, skill_dest)
        print(f"wrote {skill_dest}")
    workflow = template.read_text().replace("__DEFAULT_BRANCH__", default_branch(root)).encode()
    if workflow_dest.is_file() and workflow_dest.read_bytes() == workflow:
        print(f"unchanged: {workflow_dest}")
    elif workflow_dest.exists() and not force:
        print(f"already exists: {workflow_dest} (pass --force to replace it)")
    else:
        replace_file(workflow, workflow_dest)
        print(f"wrote {workflow_dest}")
    print("next: run `python3 .claude/skills/plan-labels/scripts/check-plan-labels.py --report`, fix what it lists, "
          "then commit both paths")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
