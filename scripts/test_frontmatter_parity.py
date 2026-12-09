"""frontmatter.py reads a YAML subset by hand (gates run without third-party packages; see its docstring). This
compares it with PyYAML's `safe_load` so the two cannot drift apart: on inputs covering every construct it handles
and on every SKILL.md in the repo.

Skipped where PyYAML is not installed. In CI that is the "Repo script tests" step (it runs before the one that
installs PyYAML), so this runs on a developer machine with `pip install pyyaml` and wherever CI installs it first.

Run: python3 -m unittest discover -s scripts -p 'test_*.py'
"""
import re
import sys
import unittest
from pathlib import Path

try:
    import yaml
except ImportError:  # the gate scripts never need it
    yaml = None

sys.path.insert(0, str(Path(__file__).resolve().parent))
from frontmatter import parse_frontmatter_text  # noqa: E402

REPO = Path(__file__).resolve().parent.parent

KNOWN_INVALID_YAML = {"git-conventions/SKILL.md", "skill-reviewer/skills/skill-reviewer/SKILL.md"}

CASES = [
    "name: a\nversion: 1.2.3",
    "version: 3.0.0  # standalone repo; renamed (was 2.2.0)",
    "version: '4.0.0'  # note",
    'name: "x"   # note',
    "description: see issue#12",
    "description: 'use # for comments'",
    "description: 'it''s fine'",
    'description: "Says \\"hi\\" \\\\ ok"',
    "author: # none\nname: a",
    "description: first part\n  second part\n  third\nname: a",
    "description: first\n\n  second\nname: a",
    "description: a\n\n\n  b",
    "description: 'one\n  two'",
    "description: 'one\n\n  two'",
    'description: "one\n\n  two"',
    "description: first\n\nname: a",
    'description: "one\\\n  two"',
    'description: "one\\\n\n  two"',
    'description: "bell\\a and \\x41 and \\n"',
    'description: "\\0\\a\\b\\e\\f\\n\\r\\t\\v\\/\\"\\\\\\ "',
    'description: "\\u00e9 \\U0001F600"',
    'description: "a\\Nb\\_c\\Ld\\Pe"',
    "description: >-\n  Read-only audit of a repo\n  BEFORE running its install.\nauthor: x",
    "description: |\n  First line.\n    indented\n  Last line.\nversion: 2.16.0",
    "description: >\n  one\n  two\n\n  three",
    "description: >-\n  text\nname: after",
    "name: a\nmetadata:\n  version: \"9.9.9\"\nversion: 1.0.0",
]


def yaml_strings(body: str) -> dict:
    loaded = yaml.safe_load(body) or {}
    return {k: v for k, v in loaded.items() if isinstance(v, str)}


def compare(test: unittest.TestCase, body: str, label: str) -> None:
    ours = parse_frontmatter_text(f"---\n{body}\n---\n") or {}
    # frontmatter.py trims block scalars so a manifest description never ends in a newline; others compare exactly
    trim_block = re.search(r":[ \t]*[|>]", body) is not None
    for key, value in yaml_strings(body).items():
        test.assertEqual(ours.get(key), value.strip() if trim_block else value, f"{label}: key {key!r}")


@unittest.skipIf(yaml is None, "PyYAML is not installed (pip install pyyaml); the parity check is skipped")
class ParityWithPyYaml(unittest.TestCase):
    def test_constructs_the_reader_handles(self):
        for body in CASES:
            with self.subTest(body=body):
                compare(self, body, repr(body))

    def test_every_skill_md_in_the_repo(self):
        files = sorted(p for p in REPO.rglob("SKILL.md") if ".git" not in p.parts and "node_modules" not in p.parts)
        self.assertGreater(len(files), 50)
        rejected = set()
        for path in files:
            text = path.read_text(encoding="utf-8")
            if not text.startswith("---") or text.find("\n---", 3) == -1:
                continue
            body = text[3:text.find("\n---", 3)].lstrip("\r\n")
            rel = path.relative_to(REPO).as_posix()
            try:
                yaml.safe_load(body)
            except yaml.YAMLError:
                rejected.add(rel)
                continue
            with self.subTest(skill=rel):
                compare(self, body, rel)
        # The reader is more lenient than YAML on these (a plain scalar holding `: `). Pinned, so a new file that
        # PyYAML rejects fails here instead of passing unnoticed.
        self.assertEqual(rejected, KNOWN_INVALID_YAML)


if __name__ == "__main__":
    unittest.main()
