#!/usr/bin/env python3
"""Walk all skill directories, read SKILL.md frontmatter, and output skills-manifest.json.

With --check, write nothing and exit non-zero if the committed manifest's
`skills` block disagrees with the SKILL.md files on disk. `generatedAt` is
deliberately excluded from the comparison — it changes on every run and would
make the check unusable in CI.
"""

import importlib.util
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

# The digest is defined once, in the review-gate script that consumer gates compare it with. Loaded by path:
# the file name has dashes and nothing here is a package.
_spec = importlib.util.spec_from_file_location(
    "check_vendored_skill", Path(__file__).resolve().parent.parent / "review-gate/scripts/check-vendored-skill.py"
)
check_vendored_skill = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(check_vendored_skill)


def parse_frontmatter(filepath: Path) -> dict | None:
    """Extract YAML frontmatter from a SKILL.md file."""
    text = filepath.read_text(encoding="utf-8")
    match = re.match(r"^---\s*\n(.*?)\n---", text, re.DOTALL)
    if not match:
        return None

    frontmatter = {}
    for line in match.group(1).splitlines():
        # Simple key: value parser (handles quoted and unquoted values)
        kv = re.match(r'^(\w[\w-]*):\s*(.*)', line)
        if kv:
            key = kv.group(1)
            value = kv.group(2).strip()
            # Strip surrounding quotes
            if (value.startswith('"') and value.endswith('"')) or \
               (value.startswith("'") and value.endswith("'")):
                value = value[1:-1]
            frontmatter[key] = value
    return frontmatter


class DuplicateSkillName(Exception):
    pass


def build_skills(repo_root: Path) -> dict:
    """Derive the manifest's `skills` block from every SKILL.md on disk."""
    skills = {}
    paths: dict[str, Path] = {}

    for skill_md in sorted(repo_root.rglob("SKILL.md")):
        fm = parse_frontmatter(skill_md)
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
        print(f"error: {e}. Rename or remove one; `name:` must be unique.")
        return 1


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
