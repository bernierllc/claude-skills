#!/usr/bin/env python3
"""Walk all skill directories, read SKILL.md frontmatter, and output skills-manifest.json.

With --check, write nothing and exit non-zero if the committed manifest's
`skills` block disagrees with the SKILL.md files on disk. `generatedAt` is
deliberately excluded from the comparison — it changes on every run and would
make the check unusable in CI.
"""

import importlib.util
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from frontmatter import FrontmatterError, is_retired, parse_frontmatter  # noqa: E402  (one reader for every script)

# The digest is defined once, in the review-gate script that consumer gates compare it with. Loaded by path:
# the file name has dashes and nothing here is a package.
_spec = importlib.util.spec_from_file_location(
    "check_vendored_skill", Path(__file__).resolve().parent.parent / "review-gate/scripts/check-vendored-skill.py"
)
check_vendored_skill = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(check_vendored_skill)


class DuplicateSkillName(Exception):
    pass


def build_skills(repo_root: Path) -> dict:
    """Derive the manifest's `skills` block from every SKILL.md on disk."""
    skills = {}
    paths: dict[str, Path] = {}

    for skill_md in sorted(repo_root.rglob("SKILL.md")):
        if is_retired(skill_md, repo_root):
            continue  # kept for reference, not installable (a RETIRED marker file; see frontmatter.is_retired)
        fm = parse_frontmatter(skill_md, skill_md.relative_to(repo_root).as_posix())
        if fm and "name" in fm:
            # The manifest (and aec) key on name: a duplicate silently shadows one skill.
            if fm["name"] in paths:
                raise DuplicateSkillName(
                    f"two skills are named {fm['name']!r}: "
                    f"{paths[fm['name']].relative_to(repo_root)} and {skill_md.relative_to(repo_root)}"
                )
            paths[fm["name"]] = skill_md
            entry = {
                "version": fm.get("version", "0.0.0"),
                "description": fm.get("description", ""),
            }
            if "author" in fm:
                entry["author"] = fm["author"]
            # aec scans only two levels for a skill, so a deeper one (a vendored mirror keeps it at
            # <mirror>/skills/<name>) is found by this path; without it aec installs the mirror root.
            rel = skill_md.parent.relative_to(repo_root).as_posix()
            if rel != fm["name"]:
                entry["path"] = rel
            # What `aec install skill` copies (the tracked directory, dotfiles excluded); consumer gates compare
            # their vendored copy with it, so a version string alone never proves a copy is current.
            entry["contentDigest"] = check_vendored_skill.tracked_digest(skill_md.parent)
            skills[fm["name"]] = entry

    return skills


def check(repo_root: Path, output_path: Path) -> int:
    if not output_path.exists():
        print(f"{output_path.name} is missing — run scripts/generate-manifest.py")
        return 1

    on_disk = build_skills(repo_root)
    committed = json.loads(output_path.read_text(encoding="utf-8")).get("skills", {})
    if on_disk == committed:
        print(f"{output_path.name} is up to date ({len(on_disk)} skills)")
        return 0

    for name in sorted(set(on_disk) - set(committed)):
        print(f"  missing from manifest: {name} ({on_disk[name]['version']})")
    for name in sorted(set(committed) - set(on_disk)):
        print(f"  stale manifest entry:  {name}")
    for name in sorted(set(on_disk) & set(committed)):
        if on_disk[name] != committed[name]:
            print(
                f"  drifted: {name} manifest={committed[name]['version']} "
                f"SKILL.md={on_disk[name]['version']}"
                + (" (files changed)" if on_disk[name].get("contentDigest") != committed[name].get("contentDigest") else "")
            )
    print("\nRun scripts/generate-manifest.py and commit the result.")
    return 1


def main() -> int:
    try:
        return run()
    except DuplicateSkillName as e:
        print(f"error: {e}. Rename or remove one; `name:` must be unique.", file=sys.stderr)
        return 1
    except FrontmatterError as e:
        print(f"error: {e}", file=sys.stderr)
        return 2


def run() -> int:
    repo_root = Path(__file__).resolve().parent.parent
    output_path = repo_root / "skills-manifest.json"

    if "--check" in sys.argv[1:]:
        return check(repo_root, output_path)

    skills = build_skills(repo_root)
    manifest = {
        "manifestVersion": 1,
        "generatedAt": datetime.now(timezone.utc).isoformat(),
        "skills": skills,
    }
    # Literal UTF-8 (descriptions contain em dashes) so regenerating an unchanged
    # tree produces no diff. Skill order follows the sorted SKILL.md paths above.
    output_path.write_text(
        json.dumps(manifest, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    print(f"Generated {output_path} with {len(skills)} skills")
    return 0


if __name__ == "__main__":
    sys.exit(main())
