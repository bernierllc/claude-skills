#!/usr/bin/env python3
"""Fail when a PR adds or changes a skill without a `Skill review:` line in its `## Review` section.

usage: check-skill-review.py BASE_REF HEAD_SHA BODY_FILE

skill-reviewer (`/skill-reviewer review <path>`) is LLM-driven, so CI cannot run it. What CI can check
is that someone did. For every skill the PR adds or changes, the PR body's `## Review` section must
carry one line, shaped like review-gate's `Fallback review:` line:

    Skill review: <skill> on <full 40-hex commit> — verdict: <clean|findings fixed|findings tracked>

<skill> is the SKILL.md frontmatter `name`. The commit is the one that was reviewed. The line stays
valid while that skill's directory is byte-identical (same git tree) at the PR head, so an unrelated
push does not invalidate it, and any later edit to the skill does.

A skill is the deepest directory containing a SKILL.md, the same definition check-version-bumps.py
uses. Changes to UPSTREAM.md, README.md, CHANGELOG.md, LICENSE and NOTICE directly inside the skill
directory are documentation and need no review; every other change does, including the first import
of a vendored skill. Deleted skills need none. The `## Review` section itself is parsed by
review-gate's own `review_region`, loaded from check-review-gate.py beside this file.

Exit 0 when every changed skill is attested (or none changed), 1 with the lines to add, 2 on a usage error.
"""
from __future__ import annotations

import importlib.util
import re
import subprocess
import sys
from pathlib import Path, PurePosixPath

from frontmatter import frontmatter_field

HERE = Path(__file__).resolve().parent
USAGE = "usage: check-skill-review.py BASE_REF HEAD_SHA BODY_FILE"
DOC_FILES = frozenset({"UPSTREAM.md", "README.md", "CHANGELOG.md", "LICENSE", "NOTICE"})
VERDICTS = ("clean", "findings fixed", "findings tracked")
ATTESTATION = re.compile(
    r"Skill review: ([a-z0-9][a-z0-9-]*) on ([0-9a-f]{40}) — verdict: (" + "|".join(VERDICTS) + ")",
    re.I | re.A,
)
LINE_SHAPE = "Skill review: <skill> on <full 40-hex commit> — verdict: <clean|findings fixed|findings tracked>"


def _load(filename: str):
    """Load a sibling script whose name is not an importable identifier."""
    spec = importlib.util.spec_from_file_location(filename.removesuffix(".py").replace("-", "_"), HERE / filename)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


bumps = _load("check-version-bumps.py")  # skill_mds, nul_split, git: the one definition of "a skill"


def tree_of(commit: str, directory: PurePosixPath) -> str | None:
    """Git tree id of `directory` at `commit`, or None when the commit or the directory does not exist."""
    r = subprocess.run(["git", "rev-parse", "--verify", "-q", f"{commit}:{directory}"], capture_output=True, text=True)
    return r.stdout.strip() if r.returncode == 0 else None


def skills_needing_review(base: str, head: str) -> dict[PurePosixPath, list[str]]:
    """Skill directories (at `head`) with at least one changed file that is not skill-directory documentation."""
    changed = map(PurePosixPath, bumps.nul_split(bumps.git("diff", "--name-only", "--no-renames", "-z", f"{base}...{head}")))
    skill_dirs = sorted(
        (p.parent for p in bumps.skill_mds(bumps.nul_split(bumps.git("ls-tree", "-r", "-z", "--name-only", head)))),
        key=lambda d: len(d.parts),
        reverse=True,
    )
    needing: dict[PurePosixPath, list[str]] = {}
    for path in changed:
        owner = next((d for d in skill_dirs if d in path.parents), None)
        if owner is None or (path.parent == owner and path.name in DOC_FILES):
            continue
        needing.setdefault(owner, []).append(str(path))
    return needing


def attestations(body: str) -> tuple[dict[str, list[str]], list[str]]:
    """Return ({skill name: [reviewed commits]}, problems) from the body's `## Review` section."""
    gate = _load("check-review-gate.py")
    region, problems = gate.review_region(body)
    found: dict[str, list[str]] = {}
    for line in region:
        if not line.lower().startswith("skill review:"):
            continue
        m = ATTESTATION.fullmatch(line)
        if m is None:
            problems.append(f"## Review line {line!r} is not an exact attestation: {LINE_SHAPE}")
            continue
        found.setdefault(m.group(1).lower(), []).append(m.group(2).lower())
    return found, problems


def main(argv: list[str]) -> int:
    if len(argv) != 3:
        print(USAGE, file=sys.stderr)
        return 2
    base, head, body_file = argv
    try:
        body = Path(body_file).read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as e:  # a bad path is a usage error, never a verdict
        print(f"skill review: cannot read {body_file}: {e}", file=sys.stderr)
        return 2

    needing = skills_needing_review(base, head)
    if not needing:
        print(f"Skill review OK (0 added or changed skill(s) vs {base})")
        return 0

    found, problems = attestations(body)
    for skill_dir, files in sorted(needing.items()):
        name = frontmatter_field(bumps.git("show", f"{head}:{skill_dir}/SKILL.md"), "name")
        if name is None:
            problems.append(f"{skill_dir}: SKILL.md has no frontmatter name")
            continue
        current = tree_of(head, skill_dir)
        commits = found.get(name.lower(), [])
        if any(tree_of(c, skill_dir) == current for c in commits):
            continue
        shown = ", ".join(files[:3]) + (f" (+{len(files) - 3} more)" if len(files) > 3 else "")
        if commits:
            why = "every attested commit has a different version of this skill (or is not in this checkout); review it again"
        else:
            why = "no attestation line"
        problems.append(f"{skill_dir} ({name}), changed {shown}: {why}. Add to ## Review: "
                        f"Skill review: {name} on {head} — verdict: <clean|findings fixed|findings tracked>")

    for p in problems:
        print(f"skill review: {p}", file=sys.stderr)
    if problems:
        print("\nRun `/skill-reviewer review <skill path>` per skill (CONTRIBUTING.md, \"Skill review\"), then put one line "
              "per skill in the PR body's ## Review section and re-run this job.", file=sys.stderr)
        return 1
    print(f"Skill review OK ({len(needing)} added or changed skill(s) vs {base})")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
