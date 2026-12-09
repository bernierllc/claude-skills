"""Tests for generate-manifest.py.

Run: python3 -m unittest discover -s scripts -p 'test_*.py'
"""
import importlib.util
import subprocess
import tempfile
import unittest
from pathlib import Path

_spec = importlib.util.spec_from_file_location(
    "generate_manifest", Path(__file__).resolve().parent / "generate-manifest.py"
)
generate_manifest = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(generate_manifest)


def git(root: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True, check=True).stdout


def write_skill(root: Path, rel: str, name: str) -> None:
    if not (root / ".git").exists():
        git(root, "init", "-q")
    path = root / rel / "SKILL.md"
    path.parent.mkdir(parents=True)
    path.write_text(f"---\nname: {name}\nversion: 1.0.0\n---\n")
    git(root, "add", "-A")


class BuildSkills(unittest.TestCase):
    def test_duplicate_names_fail(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            write_skill(root, "gdocs", "gdocs")
            write_skill(root, "document-skills/gdocs", "gdocs")
            with self.assertRaises(generate_manifest.DuplicateSkillName) as ctx:
                generate_manifest.build_skills(root)
            self.assertIn("document-skills/gdocs/SKILL.md", str(ctx.exception))

    def test_unique_names_build(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            write_skill(root, "a", "a")
            write_skill(root, "b", "b")
            self.assertEqual(set(generate_manifest.build_skills(root)), {"a", "b"})


class ManifestFields(unittest.TestCase):
    def test_comment_and_block_scalar_values(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            git(root, "init", "-q")
            for rel, body in (("c", "name: c\nversion: 3.0.0  # standalone repo\ndescription: 'x'"),
                              ("f", "name: f\nversion: 1.0.0\ndescription: >-\n  one\n  two"),
                              ("l", "name: l\nversion: 1.0.0\ndescription: |\n  one\n  two")):
                (root / rel).mkdir()
                (root / rel / "SKILL.md").write_text(f"---\n{body}\n---\n")
            git(root, "add", "-A")
            skills = generate_manifest.build_skills(root)
            self.assertEqual(skills["c"]["version"], "3.0.0")
            self.assertEqual(skills["f"]["description"], "one two")
            self.assertEqual(skills["l"]["description"], "one\ntwo")

    def test_retired_skills_are_not_listed(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            write_skill(root, "suite/skills/old", "old")
            write_skill(root, "live", "live")
            (root / "suite/RETIRED").write_text("kept for reference\n")
            self.assertEqual(set(generate_manifest.build_skills(root)), {"live"})


class InstallPath(unittest.TestCase):
    def test_a_nested_skill_gets_a_path_and_a_top_level_one_does_not(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            write_skill(root, "top", "top")
            write_skill(root, "mirror/skills/deep", "deep")
            skills = generate_manifest.build_skills(root)
            self.assertNotIn("path", skills["top"])
            self.assertEqual(skills["deep"]["path"], "mirror/skills/deep")

    def test_every_committed_manifest_entry_resolves_to_a_skill_dir_its_digest_covers(self):
        # The real manifest: aec installs <path or name>, so SKILL.md must be there and the digest must hash
        # exactly that directory (what a consumer gets), not the mirror root.
        import json
        repo = Path(__file__).resolve().parent.parent
        skills = json.loads((repo / "skills-manifest.json").read_text(encoding="utf-8"))["skills"]
        self.assertGreater(len(skills), 50)
        for name, entry in skills.items():
            with self.subTest(skill=name):
                skill_dir = repo / entry.get("path", name)
                self.assertTrue((skill_dir / "SKILL.md").is_file(), f"{skill_dir} has no SKILL.md")
                self.assertEqual(entry["contentDigest"], generate_manifest.check_vendored_skill.tracked_digest(skill_dir))


class ContentDigest(unittest.TestCase):
    """The digest consumer gates compare their vendored copy with (CS-VENDORED-BEHIND-BLOCKS step 1)."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        write_skill(self.root, "s", "s")
        (self.root / "s/scripts").mkdir()
        (self.root / "s/scripts/run.py").write_text("print(1)\n")
        git(self.root, "add", "-A")

    def tearDown(self):
        self.tmp.cleanup()

    def digest(self) -> str:
        return generate_manifest.build_skills(self.root)["s"]["contentDigest"]

    def test_blob_ids_are_gits(self):
        cvs = generate_manifest.check_vendored_skill
        self.assertEqual(cvs.blob_id(b"print(1)\n"), git(self.root, "hash-object", "s/scripts/run.py").strip())

    def test_equals_the_digest_of_a_clean_copy(self):
        # What the doctor hashes on disk in a consumer repo is the same function of the same files.
        self.assertEqual(self.digest(), generate_manifest.check_vendored_skill.dir_digest(self.root / "s"))
        self.assertRegex(self.digest(), r"^sha256:[0-9a-f]{64}$")

    def test_any_file_change_changes_it(self):
        before = self.digest()
        (self.root / "s/scripts/run.py").write_text("print(2)\n")
        self.assertNotEqual(self.digest(), before)

    def test_untracked_and_dot_files_do_not_count(self):
        before = self.digest()
        (self.root / "s/node_modules").mkdir()
        (self.root / "s/node_modules/x.js").write_text("junk")
        (self.root / "s/.DS_Store").write_text("junk")
        (self.root / "s/scripts/__pycache__").mkdir()
        (self.root / "s/scripts/__pycache__/run.pyc").write_text("junk")
        self.assertEqual(self.digest(), before)

    def test_check_names_a_files_only_change(self):
        import contextlib, io, json
        out = self.root / "skills-manifest.json"
        out.write_text(json.dumps({"skills": generate_manifest.build_skills(self.root)}))
        (self.root / "s/scripts/run.py").write_text("print(2)\n")
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            self.assertEqual(generate_manifest.check(self.root, out), 1)
        self.assertIn("(files changed)", buf.getvalue())


if __name__ == "__main__":
    unittest.main()
