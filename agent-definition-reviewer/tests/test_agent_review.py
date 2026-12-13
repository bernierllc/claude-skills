"""Tests for agent_review.py and the pre-commit hook in hooks.json, against real git repos."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SKILL = Path(__file__).resolve().parent.parent
CACHE_DAY = "2026-12-13"

AGENT = """---
name: Code Reviewer
description: >
  Reviews code changes for correctness. Use after code is written.
version: 1.0.0
author: someone
tools: Read, Grep
---

# Code Reviewer

Review the diff and report findings.
"""

# What agency-agents' add-metadata.py does to the same file: bumps the version, adds contributors (owned fields
# only; every other line is written back as is). Not a content change.
AGENT_METADATA_REWRITE = AGENT.replace("version: 1.0.0\nauthor: someone\n",
                                       'version: 1.0.1\nauthor: someone\ncontributors:\n  - "someone-else"  # added\n')

# A fuller metadata shape: every bookkeeping field, a stamp appended at the end, one fewer blank line before the body.
AGENT_REAL_METADATA_SHAPE = AGENT.replace("version: 1.0.0\nauthor: someone\n", '''version: 1.1.0
author: someone
contributors:
  - "someone"
  - another
source: bernierllc/agency-agents
division: eng
color: "#1A5276"
emoji: 🔍
''').replace("tools: Read, Grep\n", "tools: Read, Grep\nvibe: Calm and exact.\n{stamp}\n").replace("---\n\n#", "---\n#")


class Repo(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.root)
        self.skill = self.root / ".claude/skills/agent-definition-reviewer"
        shutil.copytree(SKILL, self.skill, ignore=shutil.ignore_patterns("tests", "__pycache__"))
        self.set_cache(CACHE_DAY, CACHE_DAY)
        self.git("init", "-q", "-b", "main")
        self.git("config", "user.email", "t@example.com")
        self.git("config", "user.name", "t")
        self.git("config", "commit.gpgsign", "false")
        (self.root / "README.md").write_text("# not an agent\n")
        self.git("add", ".")
        self.git("commit", "-q", "-m", "init")
        self.env = {**os.environ, "AGENT_REVIEW_TODAY": CACHE_DAY}

    def set_cache(self, version, checked):
        cache = self.skill / "guidance/cache.md"
        text = cache.read_text()
        lines = text.split("\n")
        for i, line in enumerate(lines[:5]):
            if line.startswith("version:"):
                lines[i] = f"version: {version}"
            if line.startswith("checked:"):
                lines[i] = f"checked: {checked}"
        cache.write_text("\n".join(lines))

    def git(self, *args, check=True):
        return subprocess.run(["git", *args], cwd=self.root, capture_output=True, text=True, check=check)

    def run_tool(self, *args, today=CACHE_DAY, cwd=None):
        env = {**os.environ, "AGENT_REVIEW_TODAY": today}
        return subprocess.run([sys.executable, "-I", str(self.skill / "scripts/agent_review.py"), *args],
                              cwd=cwd or self.root, capture_output=True, text=True, env=env)

    def write(self, rel, text):
        p = self.root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)
        return p

    def status(self, rel):
        out = self.run_tool("check", rel).stdout
        return out.split()[0]


class TestCheckAndStamp(Repo):
    def test_unstamped_agent_is_unreviewed_and_non_agents_are_ignored(self):
        self.write("eng/reviewer.md", AGENT)
        self.write("docs/guide.md", "---\ntitle: Guide\n---\nnot an agent\n")
        r = self.run_tool("check", "--all")
        self.assertEqual(r.returncode, 1)
        self.assertIn("unreviewed eng/reviewer.md", r.stdout.replace("  ", " ").replace("  ", " "))
        self.assertNotIn("guide.md", r.stdout)
        self.assertNotIn("SKILL.md", r.stdout)

    def test_stamp_makes_ok_and_does_not_change_the_hash(self):
        p = self.write("eng/reviewer.md", AGENT)
        self.assertEqual(self.run_tool("stamp", "eng/reviewer.md").returncode, 0)
        text = p.read_text()
        self.assertIn(f"reviewed_against: agent-guidance/{CACHE_DAY}\n", text)
        self.assertIn("reviewed_hash: sha256:", text)
        self.assertTrue(text.endswith("Review the diff and report findings.\n"), "body untouched")
        self.assertEqual(self.status("eng/reviewer.md"), "ok")
        # stamping again replaces the lines instead of adding more
        self.run_tool("stamp", "eng/reviewer.md")
        self.assertEqual(p.read_text().count("reviewed_hash:"), 1)
        self.assertEqual(p.read_text(), text)

    def test_body_or_description_edit_is_changed(self):
        p = self.write("eng/reviewer.md", AGENT)
        self.run_tool("stamp", "eng/reviewer.md")
        p.write_text(p.read_text().replace("report findings", "fix everything"))
        self.assertEqual(self.status("eng/reviewer.md"), "changed")
        self.run_tool("stamp", "eng/reviewer.md")
        p.write_text(p.read_text().replace("Use after code is written.", "Use always."))
        self.assertEqual(self.status("eng/reviewer.md"), "changed")

    def test_tools_edit_is_changed(self):
        p = self.write("eng/reviewer.md", AGENT)
        self.run_tool("stamp", "eng/reviewer.md")
        p.write_text(p.read_text().replace("tools: Read, Grep", "tools: Read, Grep, Bash"))
        self.assertEqual(self.status("eng/reviewer.md"), "changed")

    def test_metadata_script_rewrite_is_not_a_change(self):
        p = self.write("eng/reviewer.md", AGENT)
        self.run_tool("stamp", "eng/reviewer.md")
        stamp = [l for l in p.read_text().split("\n") if l.startswith("reviewed_")]
        p.write_text(AGENT_METADATA_REWRITE.replace("tools: Read, Grep\n", "tools: Read, Grep\n" + "\n".join(stamp) + "\n"))
        self.assertEqual(self.status("eng/reviewer.md"), "ok")

    def test_real_metadata_shape_is_not_a_change(self):
        p = self.write("eng/reviewer.md", AGENT)
        self.run_tool("stamp", "eng/reviewer.md")
        stamp = "\n".join(l for l in p.read_text().split("\n") if l.startswith("reviewed_"))
        p.write_text(AGENT_REAL_METADATA_SHAPE.format(stamp=stamp))
        self.assertEqual(self.status("eng/reviewer.md"), "ok")

    def test_ignore_file_and_gitignore_are_respected(self):
        self.write("eng/reviewer.md", AGENT)
        self.write("examples/sample.md", AGENT)
        self.write("build/copy.md", AGENT)
        self.write(".gitignore", "build/\n")
        self.write(".agent-review-ignore", "# examples are not agents\nexamples/*\n")
        r = self.run_tool("check", "--paths-only", ".")
        self.assertEqual(r.stdout.split(), ["eng/reviewer.md"])
        r = self.run_tool("check", "--paths-only", "--all")
        self.assertEqual(r.stdout.split(), ["eng/reviewer.md"])

    def test_since_checks_only_content_changed_on_the_branch(self):
        self.write("eng/old.md", AGENT)
        self.write("eng/touched.md", AGENT.replace("Code Reviewer", "Touched"))
        self.git("add", ".")
        self.git("commit", "-q", "-m", "unreviewed agents already on main")
        self.git("checkout", "-q", "-b", "feat")
        p = self.root / "eng/touched.md"
        p.write_text(p.read_text().replace("version: 1.0.0", "version: 1.0.1"))
        self.write("eng/new.md", AGENT.replace("Code Reviewer", "New"))
        self.git("add", ".")
        self.git("commit", "-q", "-m", "work")
        r = self.run_tool("check", "--since", "main", "--paths-only")
        self.assertEqual(r.returncode, 1)
        self.assertEqual(r.stdout.split(), ["eng/new.md"])

    def test_older_stamp_is_outdated_in_bulk_but_not_blocking_at_commit(self):
        self.write("eng/reviewer.md", AGENT)
        self.run_tool("stamp", "eng/reviewer.md")
        self.set_cache("2027-01-20", "2027-01-20")
        r = self.run_tool("check", "--all", today="2027-01-20")
        self.assertEqual(r.returncode, 1)
        self.assertIn("outdated", r.stdout)
        self.git("add", "eng/reviewer.md")
        self.assertEqual(self.run_tool("check", "--staged", today="2027-01-20").returncode, 0)

    def test_paths_only_lists_just_the_work(self):
        self.write("a/one.md", AGENT)
        self.write("a/two.md", AGENT.replace("Code Reviewer", "Other"))
        self.run_tool("stamp", "a/one.md")
        r = self.run_tool("check", "--paths-only", "a")
        self.assertEqual(r.stdout.split(), ["a/two.md"])


class TestParsing(Repo):
    def test_quotes_inside_a_value_are_content(self):
        p = self.write("eng/reviewer.md", AGENT.replace("Review the diff", "Review").replace(
            "tools: Read, Grep", "argument-hint: Run ls 'My Files'"))
        self.run_tool("stamp", "eng/reviewer.md")
        p.write_text(p.read_text().replace("'My Files'", "My Files"))
        self.assertEqual(self.status("eng/reviewer.md"), "changed")

    def test_spelling_that_reads_the_same_is_not_a_change(self):
        """The hash covers what tools read (values, body), not how the frontmatter spells it."""
        for label, edit in {
            "quoted key": lambda t: t.replace("tools: Read", "'tools': Read"),
            "spacing after the colon": lambda t: t.replace("tools: Read", "tools:    Read"),
            "re-quoted name": lambda t: t.replace("name: Code Reviewer", 'name: "Code Reviewer"'),
            "comment": lambda t: t.replace("tools: Read, Grep", "tools: Read, Grep  # read-only"),
            "key order": lambda t: t.replace("author: someone\ntools: Read, Grep\n", "tools: Read, Grep\nauthor: someone\n"),
            "body line endings": lambda t: t.replace("\n", "\r\n"),
        }.items():
            with self.subTest(label):
                p = self.write("eng/reviewer.md", AGENT)
                self.run_tool("stamp", "eng/reviewer.md")
                stamped = p.read_bytes().decode()
                p.write_bytes(edit(stamped).encode())
                self.assertNotEqual(p.read_bytes().decode(), stamped)
                self.assertEqual(self.status("eng/reviewer.md"), "ok")

    def test_nested_key_order_and_whitespace_only_lines_before_the_body_are_not_changes(self):
        nested = AGENT.replace("tools: Read, Grep\n", "tools: Read, Grep\nmcpServers:\n  a:\n    command: x\n    args: [1, 2]\n")
        for label, edit in {
            "nested key order": lambda t: t.replace("    command: x\n    args: [1, 2]\n", "    args: [1, 2]\n    command: x\n"),
            "whitespace-only line before the body": lambda t: t.replace("---\n\n#", "---\n \t\n#"),
        }.items():
            with self.subTest(label):
                p = self.write("eng/reviewer.md", nested)
                self.run_tool("stamp", "eng/reviewer.md")
                stamped = p.read_text()
                p.write_text(edit(stamped))
                self.assertNotEqual(p.read_text(), stamped)
                self.assertEqual(self.status("eng/reviewer.md"), "ok")
        p.write_text(p.read_text().replace("args: [1, 2]", "args: [2, 1]"))
        self.assertEqual(self.status("eng/reviewer.md"), "changed", "list order is content")

    def test_an_alias_of_the_root_names_the_file_in_the_root(self):
        """An absolute path through any name for the root is that root-relative path: the rules and the write
        both apply to <root>/agent.md. A name for a directory below the root is outside it."""
        side = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, side)
        p = self.write("agent.md", AGENT)
        self.write("sub/keep.md", "x\n")
        os.symlink(self.root, side / "alias")
        os.symlink(self.root / "sub", side / "subalias")
        self.assertEqual(self.run_tool("stamp", str(side / "alias/agent.md")).returncode, 0)
        self.assertIn("reviewed_hash", p.read_text())
        self.assertEqual(self.status(str(side / "alias/agent.md")), "ok")
        r = self.run_tool("check", str(side / "subalias/keep.md"))
        self.assertEqual(r.returncode, 2)
        self.assertIn("outside", r.stderr)

    def test_a_name_spelled_differently_from_the_disk_is_refused(self):
        """On a case-insensitive disk `.GEMINI` opens `.gemini`: refused, so the .gemini rule cannot be dodged."""
        gem = self.write(".gemini/agents/demo.md", AGENT)
        self.git("add", "-A")
        self.assertEqual(self.run_tool("stamp", ".GEMINI/agents/demo.md").returncode, 2)
        self.assertEqual(gem.read_text(), AGENT)

    def test_a_git_ignored_link_to_a_directory_is_skipped(self):
        (self.root / "real").mkdir()
        os.symlink("real", self.root / "alias.md")
        self.write(".gitignore", "alias.md\n")
        r = self.run_tool("check", "alias.md")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_dotdot_after_a_name_is_refused(self):
        """`alias/sub/../../x` is `x` as text but `real/x` to the OS: refused, never guessed."""
        self.write("demo.md", AGENT)
        real = self.write("real/demo.md", AGENT)
        (self.root / "real/inner/sub").mkdir(parents=True)
        os.symlink("real/inner", self.root / "alias")
        self.assertEqual(self.run_tool("stamp", "alias/sub/../../demo.md").returncode, 2)
        self.assertEqual(self.run_tool("check", "docs/../demo.md").returncode, 2)
        self.assertEqual(real.read_text(), AGENT)
        self.assertEqual((self.root / "demo.md").read_text(), AGENT)

    def test_gemini_in_any_letter_case_is_noted_not_read(self):
        """A case-only rename left unstaged on macOS: git lists `.GEMINI`, the disk has `.gemini`."""
        self.write(".GEMINI/agents/demo.md", AGENT)
        self.git("add", "-A")
        self.git("commit", "-qm", "gemini")
        os.rename(self.root / ".GEMINI", self.root / ".gemini")
        r = self.run_tool("check", "--all", "--paths-only")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertNotIn("demo.md", r.stdout)

    def test_a_path_below_a_git_ignored_link_is_skipped(self):
        self.write("pkg-src/demo.md", "no frontmatter\n")
        (self.root / "node_modules").mkdir()
        os.symlink("../pkg-src", self.root / "node_modules/pkg")
        self.write(".gitignore", "node_modules/\n")
        r = self.run_tool("check", "node_modules/pkg/demo.md")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("git-ignored", r.stderr)

    def test_the_ignore_file_must_be_a_regular_file(self):
        self.write("demo.md", AGENT)
        os.symlink("*.md", self.root / ".agent-review-ignore")
        self.git("add", "-A")
        self.assertEqual(self.run_tool("check", "--staged").returncode, 2)
        self.assertEqual(self.run_tool("check", "--all").returncode, 2)
        self.git("commit", "-qm", "link")
        self.assertEqual(self.run_tool("check", "--since", "HEAD^").returncode, 2)

    def test_git_paths_are_read_from_the_root_wherever_it_runs(self):
        self.write("eng/reviewer.md", AGENT)
        self.write("docs/readme.txt", "x\n")
        os.symlink("eng/reviewer.md", self.root / "alias.md")
        self.git("add", "-A")
        self.git("config", "diff.relative", "true")
        docs = self.root / "docs"
        self.assertIn("eng/reviewer.md", self.run_tool("check", "--all", "--paths-only", cwd=docs).stdout)
        r = self.run_tool("check", "--staged", cwd=docs)
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("alias.md", r.stderr)
        self.git("commit", "-qm", "agents")
        r = self.run_tool("check", "--since", "HEAD^", cwd=docs)
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("alias.md", r.stderr)

    def test_replacing_a_linked_ignore_file_with_a_regular_one_passes(self):
        self.write("demo.md", AGENT)
        os.symlink("elsewhere", self.root / ".agent-review-ignore")
        self.git("add", "-A")
        self.git("commit", "-qm", "link")
        os.unlink(self.root / ".agent-review-ignore")
        self.write(".agent-review-ignore", "demo.md\n")
        self.git("add", "-A")
        r = self.run_tool("check", "--staged")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.git("commit", "-qm", "repair")
        r = self.run_tool("check", "--since", "HEAD^")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_an_ignore_file_in_another_letter_case_is_not_the_ignore_file(self):
        self.write("demo.md", AGENT)
        self.write(".AGENT-REVIEW-IGNORE", "*.md\n")
        self.assertEqual(self.status("demo.md"), "unreviewed")

    def test_an_ignore_file_that_is_not_utf8_is_refused(self):
        self.write("demo.md", AGENT)
        (self.root / ".agent-review-ignore").write_bytes("# caf\xe9\n*.md\n".encode("latin-1"))
        r = self.run_tool("check", "--all")
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertIn("UTF-8", r.stderr)
        self.git("add", "-A")
        self.assertEqual(self.run_tool("check", "--staged").returncode, 2)

    def test_stamp_refuses_a_bad_ignore_file_even_with_a_broken_cache(self):
        self.write("demo.md", AGENT)
        os.symlink("elsewhere", self.root / ".agent-review-ignore")
        (self.skill / "guidance/cache.md").write_text("not a cache\n")
        r = self.run_tool("stamp", "demo.md")
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertIn("agent-review-ignore", r.stderr)

    def test_an_ignored_link_that_replaced_a_tracked_md_directory_hides_it_everywhere(self):
        self.write("group/alias.md/old.md", AGENT)
        self.git("add", "-A")
        self.git("commit", "-qm", "dir")
        shutil.rmtree(self.root / "group/alias.md")
        self.write("real/x.txt", "x\n")
        os.symlink("../real", self.root / "group/alias.md")
        self.write(".gitignore", "/group/alias.md\n")
        for target in ("group", "group/alias.md"):
            r = self.run_tool("check", target)
            self.assertEqual(r.returncode, 0, target + r.stdout + r.stderr)
            self.assertNotIn("malformed", r.stdout + r.stderr)

    @unittest.skipUnless(sys.platform == "darwin", "git precomposes Unicode names only on macOS")
    def test_a_decomposed_name_can_be_stamped_by_either_spelling(self):
        import unicodedata
        nfd = unicodedata.normalize("NFD", "caf\u00e9-reviewer.md")
        self.write(nfd, AGENT)
        listed = self.run_tool("check", "--all", "--paths-only").stdout.split()
        self.assertEqual(listed, [unicodedata.normalize("NFC", nfd)])
        for name in (listed[0], nfd):
            r = self.run_tool("stamp", name)
            self.assertEqual(r.returncode, 0, name + r.stdout + r.stderr)
        self.git("add", "-A")
        self.assertEqual(self.run_tool("check", "--staged").returncode, 0)

    @unittest.skipUnless(sys.platform == "darwin", "git precomposes Unicode names only on macOS")
    def test_an_ignore_entry_matches_either_spelling(self):
        import unicodedata
        nfd = unicodedata.normalize("NFD", "caf\u00e9-reviewer.md")
        self.write(nfd, AGENT)
        for entry in (unicodedata.normalize("NFC", nfd), nfd):
            self.write(".agent-review-ignore", entry + "\n")
            self.assertEqual(self.run_tool("check", "--all", "--paths-only").stdout.split(), [], entry)
            self.run_tool("stamp", nfd)
            self.assertNotIn("reviewed_hash", (self.root / nfd).read_text(), entry)

    @unittest.skipUnless(sys.platform == "darwin", "git precomposes Unicode names only on macOS")
    def test_a_name_committed_decomposed_can_be_stamped_after_precomposition_is_enabled(self):
        import unicodedata
        nfd = unicodedata.normalize("NFD", "caf\u00e9-reviewer.md")
        self.git("config", "core.precomposeUnicode", "false")
        self.write(nfd, AGENT)
        self.write(".gitignore", "*.md\n")
        self.git("add", "-f", nfd, ".gitignore")
        self.git("commit", "-qm", "decomposed")
        self.git("config", "core.precomposeUnicode", "true")
        listed = self.run_tool("check", "--all", "--paths-only").stdout.split()
        self.assertEqual(len(listed), 1, listed)
        for name in (listed[0], unicodedata.normalize("NFC", nfd)):
            r = self.run_tool("stamp", name)
            self.assertEqual(r.returncode, 0, name + r.stdout + r.stderr)
            self.assertNotIn("git-ignored", r.stderr, name)
        self.assertIn("reviewed_hash", (self.root / nfd).read_text())
        self.git("add", "-u")
        r = self.run_tool("check", "--staged")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.git("commit", "-qm", "stamped")
        r = self.run_tool("check", "--since", "HEAD^")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    @unittest.skipUnless(sys.platform == "darwin", "git precomposes Unicode names only on macOS")
    def test_a_directory_lists_a_name_committed_decomposed_after_precomposition_is_enabled(self):
        import unicodedata
        nfd = unicodedata.normalize("NFD", "caf\u00e9")
        self.git("config", "core.precomposeUnicode", "false")
        self.write(f"{nfd}/reviewer.md", AGENT)
        self.write("real/x.txt", "x\n")
        os.symlink("real", self.root / f"{nfd}-link")
        self.write(".gitignore", "*.md\n*-link\n")  # no untracked composed twin: only the decomposed entries list them
        self.git("add", "-f", "-A")
        self.git("commit", "-qm", "decomposed")
        self.git("config", "core.precomposeUnicode", "true")
        for given in (nfd, unicodedata.normalize("NFC", nfd)):
            r = self.run_tool("check", given, "--paths-only")
            self.assertEqual(len(r.stdout.split()), 1, given + r.stdout + r.stderr)
            r = self.run_tool("check", f"{given}-link/x.md")
            self.assertNotIn("git-ignored", r.stderr, given)

    def test_names_differing_only_in_unicode_form_stay_distinct_off_macos(self):
        import unicodedata
        nfc = "caf\u00e9-reviewer.md"
        self.git("config", "core.precomposeUnicode", "true")
        code = ("import sys; sys.platform = 'linux'; sys.path.insert(0, sys.argv[1]); import agent_review as a; "
                "a.repo_root(); print(a.ignored(sys.argv[2], [sys.argv[3]]), a.git_spelling(sys.argv[2]) == sys.argv[3])")
        r = subprocess.run([sys.executable, "-I", "-c", code, str(self.skill / "scripts"),
                            unicodedata.normalize("NFD", nfc), nfc], cwd=self.root, capture_output=True, text=True)
        self.assertEqual(r.stdout.split(), ["False", "False"], r.stdout + r.stderr)

    def test_an_index_path_that_looks_like_a_stage_is_read_as_a_path(self):
        self.write("reviewer.md", AGENT)
        self.run_tool("stamp", "reviewer.md")
        self.write("0:reviewer.md", AGENT)
        self.git("add", "-A")
        r = self.run_tool("check", "--staged")
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("0:reviewer.md", r.stdout + r.stderr, r.stdout + r.stderr)

    def test_yaml_1_1_booleans_are_text(self):
        self.write("on.md", AGENT.replace("name: Code Reviewer", "name: on"))
        self.assertEqual(self.status("on.md"), "unreviewed")

    def test_an_ignore_file_that_is_a_directory_is_refused(self):
        self.write("demo.md", AGENT)
        self.write(".agent-review-ignore/x", "*.md\n")
        self.git("add", "-A")
        self.assertEqual(self.run_tool("check", "--staged").returncode, 2)
        self.git("commit", "-qm", "dir")
        self.assertEqual(self.run_tool("check", "--since", "HEAD^").returncode, 2)
        self.assertEqual(self.run_tool("check", "--since", "HEAD").returncode, 2)

    def test_stamp_refuses_a_bad_ignore_file_even_with_a_stale_cache(self):
        self.write("demo.md", AGENT)
        os.symlink("elsewhere", self.root / ".agent-review-ignore")
        self.assertEqual(self.run_tool("stamp", "demo.md", today="2099-01-01").returncode, 2)

    def test_an_ignored_link_that_replaced_a_tracked_directory_hides_its_paths(self):
        self.write("alias/old.md", AGENT)
        self.git("add", "-A")
        self.git("commit", "-qm", "dir")
        shutil.rmtree(self.root / "alias")
        self.write("real/new.md", AGENT)
        os.symlink("real", self.root / "alias")
        self.write(".gitignore", "/alias\n")
        r = self.run_tool("check", "alias/new.md")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("git-ignored", r.stderr)
        self.assertNotIn("alias/", self.run_tool("check", "--all", "--paths-only").stdout)

    def test_a_linked_md_directory_is_found_outside_git(self):
        shutil.rmtree(self.root / ".git")
        (self.root / "real").mkdir()
        os.symlink("real", self.root / "alias.md")
        r = self.run_tool("check", "--all")
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("malformed", r.stdout)

    def test_a_repo_whose_name_ends_in_a_space(self):
        repo = self.root / "spaced "
        repo.mkdir()
        subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
        (repo / "demo.md").write_text(AGENT)
        env = {**os.environ, "AGENT_REVIEW_TODAY": CACHE_DAY}
        tool = [sys.executable, "-I", str(self.skill / "scripts/agent_review.py")]
        r = subprocess.run(tool + ["check", "demo.md"], cwd=repo, capture_output=True, text=True, env=env)
        self.assertEqual(r.stdout.split()[:1], ["unreviewed"], r.stdout + r.stderr)
        r = subprocess.run(tool + ["check", "--all", "--paths-only"], cwd=repo, capture_output=True, text=True, env=env)
        self.assertIn("demo.md", r.stdout)

    def test_keys_that_differ_only_by_type_are_malformed(self):
        self.write("demo.md", AGENT.replace("---\n", "---\n12: a\n'12': b\n", 1))
        self.assertEqual(self.status("demo.md"), "malformed")
        self.assertEqual(self.run_tool("stamp", "demo.md").returncode, 2)

    def test_a_file_that_is_not_markdown_is_never_an_agent(self):
        txt = self.write("agent.txt", AGENT)
        r = self.run_tool("check", "agent.txt")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(self.run_tool("stamp", "agent.txt").returncode, 2)
        self.assertEqual(txt.read_text(), AGENT)

    def test_stamp_refuses_what_check_skips(self):
        self.write("docs/SKILL.md", AGENT)
        self.write("examples/sample.md", AGENT)
        self.write("build/copy.md", AGENT)
        self.write(".agent-review-ignore", "examples/*\n")
        self.write(".gitignore", "build/\n")
        for rel in ("docs/SKILL.md", "examples/sample.md", "build/copy.md"):
            with self.subTest(rel):
                self.assertEqual(self.run_tool("stamp", rel).returncode, 2)
                self.assertEqual((self.root / rel).read_text(), AGENT)
                r = self.run_tool("check", rel)
                self.assertEqual(r.returncode, 0); self.assertIn("0 agent definition(s)", r.stdout)

    def test_skipped_paths_are_never_opened(self):
        """A git-ignored link named directly is skipped, as --all skips it; an ignored file is skipped before it
        is read, so an unreadable one cannot stop the scan."""
        self.write(".gitignore", "build/\nlinked.md\n")
        self.write(".agent-review-ignore", "private.md\n")
        os.symlink("README.md", self.root / "linked.md")
        secret = self.write("private.md", AGENT)
        secret.chmod(0)
        self.addCleanup(secret.chmod, 0o644)
        r = self.run_tool("check", "linked.md")
        self.assertEqual(r.returncode, 0); self.assertIn("0 agent definition(s)", r.stdout)
        r = self.run_tool("check", "--all")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_a_tracked_directory_replaced_by_a_link_is_malformed(self):
        """--all classifies what git lists before asking whether it exists: a tracked agent now behind a linked
        directory is reported, not silently dropped."""
        self.write("real/agent.md", AGENT)
        self.git("add", "-A")
        self.git("commit", "-q", "--no-verify", "-m", "agent")
        shutil.rmtree(self.root / "real")
        (self.root / "empty").mkdir()
        os.symlink("empty", self.root / "real")
        r = self.run_tool("check", "--all")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("malformed", r.stdout)

    def test_a_link_cancelled_by_dotdot_is_still_a_link(self):
        """`alias/..` is the link target's parent to the OS but alias's own parent as text: refused, never written through."""
        self.write(".gemini/agents/sub/keep.md", "x\n")
        gem = self.write(".gemini/agents/agent.md", AGENT)
        self.write("agent.md", AGENT)
        os.symlink(".gemini/agents/sub", self.root / "alias")
        self.assertEqual(self.run_tool("stamp", "alias/../agent.md").returncode, 2)
        self.assertEqual(gem.read_text(), AGENT)
        self.assertEqual(self.run_tool("check", "alias/../agent.md").returncode, 2)

    def test_a_file_reached_through_a_linked_directory_is_never_opened(self):
        target = self.write("elsewhere/reviewer.md", AGENT)
        os.symlink("elsewhere", self.root / "shadow")
        target.chmod(0)
        self.addCleanup(target.chmod, 0o644)
        r = self.run_tool("check", "shadow/reviewer.md")
        self.assertNotIn("Traceback", r.stderr)
        self.assertEqual(r.stdout.split()[0], "malformed")

    def test_a_link_beside_the_repo_is_not_a_way_in(self):
        outside = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, outside)
        gem = self.write(".gemini/agents/example.md", AGENT)
        os.symlink(self.root / ".gemini/agents/example.md", outside / "alias.md")
        self.assertEqual(self.run_tool("check", str(outside / "alias.md")).returncode, 2)
        self.assertEqual(self.run_tool("stamp", str(outside / "alias.md")).returncode, 2)
        self.assertEqual(gem.read_text(), AGENT)

    def test_a_linked_directory_named_directly_is_malformed(self):
        self.write("real/x.md", AGENT)
        os.symlink("real", self.root / "shadow")
        r = self.run_tool("check", "shadow")
        self.assertEqual(r.returncode, 1)
        self.assertEqual(r.stdout.split()[:2], ["malformed", "shadow"])

    def test_dotdot_must_follow_a_real_directory(self):
        p = self.write("agent.md", AGENT)
        self.assertEqual(self.run_tool("stamp", "missing/../agent.md").returncode, 2)
        self.assertEqual(p.read_text(), AGENT)

    def test_a_git_ignored_file_named_directly_is_skipped(self):
        self.write(".gitignore", "ignored.md\n")
        self.write("ignored.md", AGENT)
        r = self.run_tool("check", "ignored.md")
        self.assertEqual(r.returncode, 0)
        self.assertIn("0 agent definition(s)", r.stdout)

    def test_a_directory_named_like_a_glob_is_that_directory(self):
        self.write("eng[old]/reviewer.md", AGENT)
        self.write("engo/other.md", AGENT)
        self.git("add", "-A")
        r = self.run_tool("check", "eng[old]", "--paths-only")
        self.assertEqual(r.stdout.split(), ["eng[old]/reviewer.md"])

    def test_links_are_never_followed_on_any_part_of_the_path(self):
        self.write(".gemini/agents/x.md", AGENT)
        self.write("eng/reviewer.md", AGENT)
        os.symlink(".gemini/agents/x.md", self.root / "alias.md")
        os.symlink("eng", self.root / "eng2")
        os.symlink("eng/reviewer.md", self.root / "link.md")
        self.write(".agent-review-ignore", "link.md\n")
        for rel in ("alias.md", "eng2/reviewer.md"):
            with self.subTest(rel):
                self.assertEqual(self.status(rel), "malformed")
                self.assertEqual(self.run_tool("stamp", rel).returncode, 2)
        r = self.run_tool("check", "link.md")
        self.assertEqual(r.returncode, 0)
        self.assertIn("0 agent definition(s)", r.stdout, "an ignored link is skipped")

    def test_structured_fields_keep_their_structure(self):
        base = AGENT.replace("tools: Read, Grep\n", "tools: # read-only\n  - Read\n  - Grep\nmcpServers:\n  github:\n    command: gh\n")
        cases = {
            "block list item": base.replace("  - Grep\n", "  - Grep\n  - Bash\n"),
            "nesting": base.replace("    command: gh\n", "  command: gh\n"),
        }
        comment_between = AGENT.replace("tools: Read, Grep\n", "tools:\n  - Read\n# more\n  - Grep\n")
        indentless = AGENT.replace("tools: Read, Grep\n", "tools: # c\n- Read\n- Grep\n")
        for label, start in {"column-zero comment between items": comment_between, "indentless list": indentless}.items():
            cases[label] = (start, start.replace("Grep\n", "Bash\n"))
        cases = {k: v if isinstance(v, tuple) else (base, v) for k, v in cases.items()}
        for label, (start, edited) in cases.items():
            with self.subTest(label):
                p = self.write("eng/reviewer.md", start)
                self.assertEqual(self.run_tool("stamp", "eng/reviewer.md").returncode, 0)
                p.write_text(p.read_text().replace(start.split("\n---\n")[0], edited.split("\n---\n")[0]))
                self.assertEqual(self.status("eng/reviewer.md"), "changed")

    def test_layout_edits_are_changes(self):
        base = AGENT.replace("tools: Read, Grep\n", "tools: Read\nexample: |-\n  one\n\n  two\nmcpServers:\n  {github: {command: gh}}\n").replace(
            "Review the diff and report findings.", "    code block\n\nReview the diff.")
        cases = {
            "blank line in a literal block": base.replace("  one\n\n  two", "  one\n  two"),
            "indented code block in the body": base.replace("    code block", "code block"),
        }
        for label, edited in cases.items():
            with self.subTest(label):
                p = self.write("eng/reviewer.md", base)
                self.assertEqual(self.run_tool("stamp", "eng/reviewer.md").returncode, 0)
                stamped = p.read_text()
                head, sep, rest = stamped.partition("\n---\n")
                e_head, _, e_rest = edited.partition("\n---\n")
                b_head, _, b_rest = base.partition("\n---\n")
                p.write_text(head.replace(b_head, e_head) + sep + e_rest)
                self.assertNotEqual(p.read_text(), stamped)
                self.assertEqual(self.status("eng/reviewer.md"), "changed")

    def test_frontmatter_yaml_cannot_read_safely_is_malformed(self):
        for label, text in {
            "indented mapping": AGENT.replace("name: Code Reviewer\ndescription: >\n  Reviews", "  name: Code Reviewer\n  description: >\n    Reviews"),
            "empty description": AGENT.replace("description: >\n  Reviews code changes for correctness. Use after code is written.", 'description: ""'),
            "description that is not text": AGENT.replace("description: >\n  Reviews code changes for correctness. Use after code is written.", "description: [a, b]"),
            "repeated key": AGENT.replace("tools: Read, Grep\n", "tools: Read, Grep\ntools: Bash\n"),
            "repeated key spelled with an escape": AGENT.replace("tools: Read, Grep\n", 'tools: Read, Grep\n"na\\u006de": Other\n'),
            "comment inside a plain value": AGENT.replace("description: >\n  Reviews code changes", "description: Reviews code\n  # note\n  changes"),
            "escaped agent keys with a repeat": "---\n\"\\x6eame\": N\n\"\\x64escription\": D\n\"\\u006eame\": M\n---\nbody\n",
            "anchor and alias": AGENT.replace("author: someone", "author: &cap sonnet\nmodel: *cap"),
            "merge key": AGENT.replace("author: someone", "vibe: {model: sonnet}\n<<: {model: opus}"),
            "repeated key inside a merge source": AGENT.replace("author: someone", "<<: {tools: read, tools: write}"),
            "alias amplification": AGENT.replace("author: someone", "a: &a [x, x]\nb: &b [*a, *a]\nc: [*b, *b]"),
            "tag": AGENT.replace("author: someone", "author: !!str someone"),
            "set": AGENT.replace("author: someone", "model: !!set {a, b}"),
            "bare CR": AGENT.replace("author: someone", "author: someone\rmodel: sonnet"),
            "impossible date": AGENT.replace("author: someone", "date: 2026-02-30"),
            "escaped agent keys before a parse error": "---\n\"\\x6eame\": N\n\"\\x64escription\": D\ntools: [a\n---\nbody\n",
            "escaped agent keys before an undefined alias": "---\n\"\\x6eame\": N\n\"\\x64escription\": D\ntools: *nope\n---\nbody\n",
            "frontmatter YAML cannot read that names nothing": "---\ntitle: a: b\n---\nbody\n",
        }.items():
            with self.subTest(label):
                p = self.write("eng/reviewer.md", text)
                r = self.run_tool("check", "eng/reviewer.md")
                self.assertEqual((r.returncode, r.stdout.split()[:1]), (1, ["malformed"]), r.stderr)
                self.assertEqual(self.run_tool("stamp", "eng/reviewer.md").returncode, 2)
                self.assertEqual(p.read_bytes().decode(), text)  # bytes: read_text turns a bare CR into LF

    def test_any_yaml_is_read(self):
        for label, text in {
            "explicit key": AGENT.replace("tools: Read, Grep\n", "? tools\n: Read\n"),
            "explicit name key with a comment": AGENT.replace("name: Code Reviewer\n", "? name # note\n: Code Reviewer\n"),
            "escaped emoji in a quoted bookkeeping value": AGENT.replace("author: someone", 'author: someone\nemoji: "\\U0001F5FA\\uFE0F"'),
            "escaped key": AGENT.replace("name: Code Reviewer", '"na\\u006de": Code Reviewer'),
            "flow mapping": "---\n{name: Code Reviewer, description: Reviews code.}\n---\n\nReview the diff.\n",
        }.items():
            with self.subTest(label):
                p = self.write("eng/reviewer.md", text)
                self.assertEqual(self.status("eng/reviewer.md"), "unreviewed")
                if label != "flow mapping":  # a stamp line cannot be appended to a flow mapping; stamp refuses (below)
                    self.assertEqual(self.run_tool("stamp", "eng/reviewer.md").returncode, 0)
                    self.assertEqual(self.status("eng/reviewer.md"), "ok")
                    p.write_text(p.read_text().replace("Review the diff", "Read the diff"))
                    self.assertEqual(self.status("eng/reviewer.md"), "changed")

    def test_a_bookkeeping_line_that_changes_another_field_is_a_change(self):
        for label, (text, edit) in {
            "key line inside a quoted description": (AGENT.replace("description: >\n  Reviews code changes", 'description: "Reviews\nauthor: code\n  changes"\nx: >\n  y'), ("author: code", "author: none")),
            "name line inside a quoted description": (AGENT.replace("description: >\n  Reviews code changes", 'description: "Reviews\nname: fake\"\nx: >\n  y'), ("name: fake", "name: real")),
        }.items():
            with self.subTest(label):
                p = self.write("eng/reviewer.md", text)
                self.assertEqual(self.run_tool("stamp", "eng/reviewer.md").returncode, 0, label)
                self.assertEqual(self.status("eng/reviewer.md"), "ok")
                p.write_text(p.read_text().replace(*edit))
                self.assertEqual(self.status("eng/reviewer.md"), "changed")

    def test_stamp_refuses_to_write_where_it_would_change_more_than_the_stamp(self):
        for label, text in {
            "multi-line stamp value": AGENT.replace("tools: Read, Grep\n", "tools: Read, Grep\nreviewed_hash: >-\n  stale\n"),
            "plain stamp value folded onto the next line": AGENT.replace("tools: Read, Grep\n", "tools: Read, Grep\nreviewed_hash: sha256:0\n  stale\n"),
            "document end marker": AGENT.replace("tools: Read, Grep\n", "tools: Read, Grep\n...\n"),
            "flow mapping": "---\n{name: Code Reviewer, description: Reviews code.}\n---\n\nReview the diff.\n",
        }.items():
            with self.subTest(label):
                p = self.write("eng/reviewer.md", text)
                self.assertEqual(self.run_tool("stamp", "eng/reviewer.md").returncode, 2)
                self.assertEqual(p.read_text(), text)
                self.assertNotEqual(self.status("eng/reviewer.md"), "ok")

    def test_stamp_uses_the_indentation_of_an_indented_mapping(self):
        text = "---\n  name: N\n  description: D\n---\nbody\n"
        p = self.write("eng/reviewer.md", text)
        self.assertEqual(self.run_tool("stamp", "eng/reviewer.md").returncode, 0)
        self.assertIn("\n  reviewed_hash: sha256:", p.read_text())
        self.assertEqual(self.status("eng/reviewer.md"), "ok")

    def test_gemini_definitions_are_out_of_scope(self):
        # Gemini CLI validates agent frontmatter strictly, so a stamp would stop it loading the agent
        p = self.write(".gemini/agents/reviewer.md", AGENT)
        self.assertEqual(self.run_tool("stamp", ".gemini/agents/reviewer.md").returncode, 2)
        self.assertEqual(p.read_text(), AGENT)
        r = self.run_tool("check", ".gemini/agents/reviewer.md")
        self.assertEqual(r.returncode, 0)
        self.assertIn("Gemini CLI", r.stderr)

    def test_gemini_directory_above_the_base_is_out_of_scope(self):
        # run from ~/.gemini/agents outside git, or in a repository whose root is a .gemini directory
        with tempfile.TemporaryDirectory() as tmp:
            agents = Path(tmp) / ".gemini" / "agents"
            agents.mkdir(parents=True)
            for cwd in (agents, agents.parent):
                if cwd == agents.parent:
                    subprocess.run(["git", "init", "-q", str(cwd)], check=True)
                p = cwd / "reviewer.md"
                p.write_text(AGENT)
                self.assertEqual(self.run_tool("stamp", "reviewer.md", cwd=cwd).returncode, 2)
                self.assertEqual(p.read_text(), AGENT)
                self.assertIn("Gemini CLI", self.run_tool("check", "reviewer.md", cwd=cwd).stderr)

    def test_home_gemini_linked_into_a_dotfiles_repo_is_out_of_scope(self):
        with tempfile.TemporaryDirectory() as tmp:
            home, dotfiles = Path(tmp) / "home", Path(tmp) / "dotfiles"
            (dotfiles / "gemini" / "agents").mkdir(parents=True)
            home.mkdir()
            os.symlink(dotfiles / "gemini", home / ".gemini")
            subprocess.run(["git", "init", "-q", str(dotfiles)], check=True)
            p = dotfiles / "gemini" / "agents" / "reviewer.md"
            p.write_text(AGENT)
            env = {**os.environ, "AGENT_REVIEW_TODAY": CACHE_DAY, "HOME": str(home)}
            for given in (str(home / ".gemini/agents/reviewer.md"), "gemini/agents/reviewer.md"):
                r = subprocess.run([sys.executable, "-I", str(self.skill / "scripts/agent_review.py"), "stamp", given],
                                   cwd=dotfiles, capture_output=True, text=True, env=env)
                self.assertEqual(r.returncode, 2, r.stderr)
                self.assertEqual(p.read_text(), AGENT)

    def run_with_home(self, home, *args):
        env = {**os.environ, "AGENT_REVIEW_TODAY": CACHE_DAY, "HOME": str(home)}
        return subprocess.run([sys.executable, "-I", str(self.skill / "scripts/agent_review.py"), *args],
                              cwd=self.root, capture_output=True, text=True, env=env)

    def test_links_inside_home_gemini_agents_are_followed_to_their_end(self):
        """`~/.gemini` a real directory, its `agents` linked into this repo, and a link there leading further in."""
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            (home / ".gemini").mkdir()
            first = self.write("config/agents/first.md", AGENT)
            nested = self.write("team/nested.md", AGENT)
            os.symlink(self.root / "config/agents", home / ".gemini/agents")
            os.symlink(self.root / "team", self.root / "config/agents/team")
            self.write("eng/plain.md", AGENT)
            for rel, p in (("config/agents/first.md", first), ("team/nested.md", nested)):
                with self.subTest(rel):
                    self.assertEqual(self.run_with_home(home, "stamp", rel).returncode, 2)
                    self.assertEqual(p.read_text(), AGENT)
                    self.assertIn("Gemini CLI", self.run_with_home(home, "check", rel).stderr)
            self.assertEqual(self.run_with_home(home, "stamp", "eng/plain.md").returncode, 0, "a file Gemini never reaches")

    def test_a_link_into_home_gemini_is_a_link_first(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            (home / ".gemini/agents").mkdir(parents=True)
            (home / ".gemini/agents/x.md").write_text(AGENT)
            os.symlink(home / ".gemini/agents/x.md", self.root / "alias.md")
            r = self.run_with_home(home, "check", "alias.md")
            self.assertEqual(r.returncode, 1, r.stderr)
            self.assertEqual(r.stdout.split()[0], "malformed")

    def test_a_path_below_an_ignored_link_is_never_listed(self):
        """Nothing below a symlink is read while naming the path, so an unreadable target directory cannot crash it."""
        with tempfile.TemporaryDirectory() as outside:
            private = Path(outside) / "private"
            private.mkdir()
            os.symlink(outside, self.root / "alias")
            (self.root / ".gitignore").write_text("alias\n")
            private.chmod(0)
            try:
                r = self.run_tool("check", "alias/private/reviewer.md")
            finally:
                private.chmod(0o700)
            self.assertNotIn("Traceback", r.stderr)
            self.assertIn("git-ignored", r.stderr)

    def test_stamp_leaves_a_stamp_key_line_inside_a_quoted_value_alone(self):
        text = AGENT.replace("description: >\n  Reviews code changes", 'description: "Reviews  \nreviewed_against: code  \n  changes"\nx: >\n  y')
        p = self.write("eng/reviewer.md", text)
        self.assertEqual(self.run_tool("stamp", "eng/reviewer.md").returncode, 0)
        self.assertIn('description: "Reviews  \nreviewed_against: code  \n  changes"', p.read_text())
        self.assertEqual(self.status("eng/reviewer.md"), "ok")

    def test_any_yaml_spelling_of_name_and_description_is_read(self):
        for label, description in {
            "plain value on the next lines": "description:\n  Reviews code\n  changes.",
            "multi-line double-quoted": 'description: "Reviews\n  code"',
            "block literal": "description: |\n  Reviews code.",
        }.items():
            with self.subTest(label):
                self.write("eng/reviewer.md", AGENT.replace(
                    "description: >\n  Reviews code changes for correctness. Use after code is written.", description))
                self.assertEqual(self.status("eng/reviewer.md"), "unreviewed")

    def test_restamp_replaces_separated_stamp_lines_in_place(self):
        p = self.write("eng/reviewer.md", AGENT)
        self.run_tool("stamp", "eng/reviewer.md")
        text = p.read_text()
        hash_line = next(l for l in text.split("\n") if l.startswith("reviewed_hash:"))
        text = text.replace(hash_line + "\n", "").replace("tools: Read, Grep\n", "")
        text = text.replace("\n---\n\n#", "\ntools: Read, Grep\n" + hash_line + "\n  # after the hash\n---\n\n#")
        p.write_text(text.replace("Review the diff", "Read the diff"))
        self.assertEqual(self.run_tool("stamp", "eng/reviewer.md").returncode, 0)
        lines = p.read_text().split("\n")
        self.assertTrue(lines[lines.index("tools: Read, Grep") + 1].startswith("reviewed_hash:"))
        self.assertEqual(self.status("eng/reviewer.md"), "ok")

    def test_restamp_in_place_keeps_an_indented_comment_with_its_field(self):
        p = self.write("eng/reviewer.md", AGENT)
        self.run_tool("stamp", "eng/reviewer.md")
        p.write_text(p.read_text().replace("\n---\n\n#", "\n  # after the stamp\nmodel: sonnet\n---\n\n#"))
        self.assertEqual(self.run_tool("stamp", "eng/reviewer.md").returncode, 0)
        self.assertIn("reviewed_hash: sha256:", p.read_text().split("  # after the stamp")[0])
        self.assertEqual(self.status("eng/reviewer.md"), "ok")

    def test_restamp_keeps_comments_and_blank_lines(self):
        p = self.write("eng/reviewer.md", AGENT)
        self.run_tool("stamp", "eng/reviewer.md")
        p.write_text(p.read_text().replace("\n---\n\n#", "\n\n# keep me\n---\n\n#").replace("Review the diff", "Read the diff"))
        self.assertEqual(self.run_tool("stamp", "eng/reviewer.md").returncode, 0)
        self.assertIn("\n\n# keep me\n", p.read_text())
        self.assertEqual(self.status("eng/reviewer.md"), "ok")

    def test_quoted_keys_are_read(self):
        p = self.write("eng/reviewer.md", AGENT.replace("description:", "'description':"))
        self.assertEqual(self.status("eng/reviewer.md"), "unreviewed")
        self.run_tool("stamp", "eng/reviewer.md")
        p.write_text(p.read_text().replace("Use after code is written.", "Use always."))
        self.assertEqual(self.status("eng/reviewer.md"), "changed")

    def test_indented_dashes_in_a_block_scalar_are_not_the_delimiter(self):
        text = AGENT.replace("tools: Read, Grep\n", "tools: Read, Grep\nexample: |\n  before\n  ---\n  after\n")
        p = self.write("eng/reviewer.md", text)
        self.assertEqual(self.run_tool("stamp", "eng/reviewer.md").returncode, 0)
        out = p.read_text()
        self.assertIn("  ---\n  after\nreviewed_against:", out)
        self.assertEqual(self.status("eng/reviewer.md"), "ok")
        p.write_text(out.replace("  after", "  changed"))
        self.assertEqual(self.status("eng/reviewer.md"), "changed")

    def test_stamp_keeps_crlf_and_bom(self):
        p = self.root / "eng/reviewer.md"
        p.parent.mkdir(parents=True)
        p.write_bytes(("\ufeff" + AGENT).replace("\n", "\r\n").encode())
        self.assertEqual(self.run_tool("stamp", "eng/reviewer.md").returncode, 0)
        raw = p.read_bytes().decode()
        self.assertTrue(raw.startswith("\ufeff---\r\n"))
        self.assertNotIn("\n", raw.replace("\r\n", ""), "every line ending is still CRLF")
        self.assertIn("reviewed_hash: sha256:", raw)
        self.assertEqual(self.status("eng/reviewer.md"), "ok")

    def test_a_bare_date_is_not_a_stamp(self):
        p = self.write("eng/reviewer.md", AGENT)
        self.run_tool("stamp", "eng/reviewer.md")
        p.write_text(p.read_text().replace("agent-guidance/", ""))
        self.assertEqual(self.status("eng/reviewer.md"), "unreviewed")

    def test_since_reads_head_not_the_working_tree(self):
        self.git("checkout", "-q", "-b", "feat")
        self.write("eng/reviewer.md", AGENT)
        self.git("add", ".")
        self.git("commit", "-q", "-m", "unreviewed agent")
        self.run_tool("stamp", "eng/reviewer.md")  # stamped on disk only
        self.write(".agent-review-ignore", "eng/*\n")  # and an uncommitted ignore
        r = self.run_tool("check", "--since", "main", "--paths-only")
        self.assertEqual(r.stdout.split(), ["eng/reviewer.md"])

    def test_all_skips_a_tracked_file_deleted_in_the_working_tree(self):
        self.commit_unreviewed = TestHook.commit_unreviewed.__get__(self)
        self.commit_unreviewed("eng/gone.md")
        (self.root / "eng/gone.md").unlink()
        self.write("eng/reviewer.md", AGENT)
        r = self.run_tool("check", "--all", "--paths-only")
        self.assertEqual((r.returncode, r.stdout.split()), (1, ["eng/reviewer.md"]))


class TestCache(Repo):
    def test_stale_cache_blocks_stamp_and_is_named_in_check(self):
        self.write("eng/reviewer.md", AGENT)
        r = self.run_tool("stamp", "eng/reviewer.md", today="2027-01-12")
        self.assertEqual(r.returncode, 1)
        self.assertIn("refresh it before stamping", r.stderr)
        self.assertNotIn("reviewed_hash", (self.root / "eng/reviewer.md").read_text())
        r = self.run_tool("check", "eng/reviewer.md", today="2027-01-12")
        self.assertIn("refresh it first", r.stdout)
        self.assertEqual(self.run_tool("cache", today="2027-01-12").returncode, 1)
        self.assertEqual(self.run_tool("cache", today="2027-01-11").returncode, 0, "29 days is not stale")

    def test_checked_moves_only_checked_and_changed_moves_both(self):
        self.run_tool("cache", "--checked", today="2027-02-01")
        text = (self.skill / "guidance/cache.md").read_text()
        self.assertIn("version: 2026-12-13\n", text)
        self.assertIn("checked: 2027-02-01\n", text)
        self.run_tool("cache", "--checked", "--changed", today="2027-02-02")
        text = (self.skill / "guidance/cache.md").read_text()
        self.assertIn("version: 2027-02-02\n", text)
        self.assertIn("checked: 2027-02-02\n", text)

    def test_changed_never_moves_a_future_version_backwards(self):
        self.set_cache("2027-03-01", CACHE_DAY)
        self.run_tool("cache", "--checked", "--changed")
        self.assertIn("version: 2027-03-01.1\n", (self.skill / "guidance/cache.md").read_text())

    def test_a_second_change_on_the_same_day_outdates_that_days_stamps(self):
        self.write("eng/reviewer.md", AGENT)
        self.run_tool("stamp", "eng/reviewer.md")
        self.run_tool("cache", "--checked", "--changed")
        self.assertIn(f"version: {CACHE_DAY}.1\n", (self.skill / "guidance/cache.md").read_text())
        self.assertEqual(self.status("eng/reviewer.md"), "outdated")
        self.run_tool("stamp", "eng/reviewer.md")
        self.assertIn(f"reviewed_against: agent-guidance/{CACHE_DAY}.1\n", (self.root / "eng/reviewer.md").read_text())
        self.assertEqual(self.status("eng/reviewer.md"), "ok")


class TestHook(Repo):
    def setUp(self):
        super().setUp()
        cmd = json.loads((SKILL / "hooks.json").read_text())["git"][0]["command"]
        hook = self.root / ".git/hooks/pre-commit"
        hook.write_text("#!/bin/sh\n" + cmd + "\n")
        hook.chmod(0o755)

    def commit(self, msg="change"):
        return subprocess.run(["git", "commit", "-q", "-m", msg], cwd=self.root, capture_output=True, text=True, env=self.env)

    def test_hook_blocks_unreviewed_then_passes_after_stamp(self):
        self.write("eng/reviewer.md", AGENT)
        self.git("add", "eng/reviewer.md")
        r = self.commit()
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("need a review", r.stderr)
        self.run_tool("stamp", "eng/reviewer.md")
        self.git("add", "eng/reviewer.md")
        self.assertEqual(self.commit().returncode, 0)

    def test_hook_reads_the_index_not_the_working_tree(self):
        p = self.write("eng/reviewer.md", AGENT)
        self.git("add", "eng/reviewer.md")
        self.run_tool("stamp", "eng/reviewer.md")  # stamped on disk, not staged
        self.assertNotEqual(self.commit().returncode, 0)

    def commit_unreviewed(self, rel):
        self.write(rel, AGENT)
        self.git("add", rel)
        self.git("commit", "-q", "--no-verify", "-m", "an agent from before the hook")

    def test_hook_passes_metadata_only_and_rename_commits(self):
        # agency-agents' pre-push hook commits add-metadata rewrites of unreviewed agents.
        self.commit_unreviewed("eng/reviewer.md")
        self.write("eng/reviewer.md", AGENT_REAL_METADATA_SHAPE.format(stamp="").replace("\n\n---", "\n---"))
        self.git("add", "eng/reviewer.md")
        self.assertEqual(self.commit("chore: update agent metadata").returncode, 0)
        self.git("mv", "eng/reviewer.md", "eng/eng-reviewer.md")
        self.assertEqual(self.commit("rename").returncode, 0)
        p = self.root / "eng/eng-reviewer.md"
        p.write_text(p.read_text().replace("report findings", "fix everything"))
        self.git("add", "-A")
        self.assertNotEqual(self.commit("real edit").returncode, 0)

    def merge_setup(self):
        """main and side both edit eng/reviewer.md (unreviewed, committed without the hook); side also adds an agent."""
        self.commit_unreviewed("eng/reviewer.md")
        self.git("checkout", "-q", "-b", "side")
        p = self.root / "eng/reviewer.md"
        p.write_text(p.read_text().replace("report findings", "report side findings"))
        self.write("eng/side.md", AGENT.replace("Code Reviewer", "Side"))
        self.git("add", "-A")
        self.git("commit", "-q", "--no-verify", "-m", "side work")
        self.git("checkout", "-q", "main")
        p.write_text(p.read_text().replace("report findings", "report main findings"))
        self.git("commit", "-q", "--no-verify", "-am", "main work")
        self.git("merge", "-q", "--no-commit", "side", check=False)
        return p

    def test_merge_passes_files_identical_to_a_parent_and_checks_conflict_resolutions(self):
        p = self.merge_setup()
        p.write_text(p.read_text().split("<<<<<<<")[0] + "Review the diff and report merged findings.\n")
        self.git("add", "eng/reviewer.md")
        r = self.run_tool("check", "--staged", "--paths-only")
        self.assertEqual(r.stdout.split(), ["eng/reviewer.md"], "eng/side.md matches side; the resolution matches no parent")
        p.write_text(self.git("show", "side:eng/reviewer.md").stdout)  # take side's version
        self.git("add", "eng/reviewer.md")
        self.assertEqual(self.run_tool("check", "--staged").returncode, 0)

    @unittest.skipUnless(sys.platform == "darwin", "git precomposes Unicode names only on macOS")
    def test_a_merge_that_respells_a_parent_file_in_nfc_is_checked_as_new(self):
        import unicodedata
        nfc = "eng/caf\u00e9.md"
        nfd = unicodedata.normalize("NFD", nfc)
        self.git("config", "core.precomposeUnicode", "false")
        self.git("checkout", "-qb", "side")
        self.write(nfd, AGENT)  # unreviewed on the side branch
        self.git("add", "-A")
        self.git("commit", "-qnm", "side adds a decomposed name")  # unreviewed: past the hook
        self.git("checkout", "-q", "main")
        self.write("other.txt", "x\n")
        self.git("add", "-A")
        self.git("commit", "-qnm", "main moves on")
        self.git("merge", "--no-ff", "--no-commit", "side")
        self.git("mv", nfd, "eng/tmp.md")  # renamed to NFC through a temporary name, then precomposition enabled
        self.git("mv", "eng/tmp.md", nfc)
        self.git("config", "core.precomposeUnicode", "true")
        self.assertIn(nfc, self.git("ls-files", "-z", "eng").stdout.split("\0"))
        r = self.run_tool("check", "--staged", "--paths-only")
        self.assertEqual(r.stdout.split(), [nfc], "the parent's other spelling never excuses it")

    def cacheinfo(self, path, text):
        oid = subprocess.run(["git", "hash-object", "-w", "--stdin"], cwd=self.root, input=text, capture_output=True,
                             text=True, check=True).stdout.strip()
        self.git("update-index", "--add", "--cacheinfo", f"100644,{oid},{path}")

    @unittest.skipUnless(sys.platform == "darwin", "git precomposes Unicode names only on macOS")
    def test_an_unreviewed_name_beside_its_reviewed_twin_in_the_other_form_is_checked(self):
        import unicodedata
        nfc = "eng/caf\u00e9.md"
        nfd = unicodedata.normalize("NFD", nfc)
        self.write("eng/x.md", AGENT)
        self.run_tool("stamp", "eng/x.md")
        stamped = (self.root / "eng/x.md").read_text()
        (self.root / "eng/x.md").unlink()
        self.git("config", "core.precomposeUnicode", "false")  # two index entries no filesystem here could hold
        self.cacheinfo(nfc, stamped)
        self.cacheinfo(nfd, AGENT)
        self.git("config", "core.precomposeUnicode", "true")
        r = self.run_tool("check", "--staged")
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("unreviewed", r.stdout + r.stderr)
        self.git("commit", "-qnm", "twins")
        self.assertEqual(self.run_tool("check", "--since", "HEAD^").returncode, 1)

    @unittest.skipUnless(sys.platform == "darwin", "git precomposes Unicode names only on macOS")
    def test_respelling_an_agent_in_nfc_and_removing_its_frontmatter_is_malformed(self):
        import unicodedata
        nfc = "eng/caf\u00e9.md"
        nfd = unicodedata.normalize("NFD", nfc)
        self.git("config", "core.precomposeUnicode", "false")
        self.write(nfd, AGENT)
        self.run_tool("stamp", nfd)
        self.git("add", "-A")
        self.git("commit", "-qnm", "a reviewed agent under a decomposed name")
        self.git("rm", "-q", "--cached", nfd)
        self.cacheinfo(nfc, "no frontmatter any more\n")  # unlike the agent, so git pairs no rename
        self.git("config", "core.precomposeUnicode", "true")
        r = self.run_tool("check", "--staged")
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("no longer parses", r.stderr)
        self.git("commit", "-qnm", "respelled and emptied")
        self.assertEqual(self.run_tool("check", "--since", "HEAD^").returncode, 1)

    @unittest.skipUnless(sys.platform == "darwin", "git precomposes Unicode names only on macOS")
    def test_a_parent_name_kept_in_a_merge_is_no_baseline_for_its_twin(self):
        import unicodedata
        nfc = "eng/caf\u00e9.md"
        nfd = unicodedata.normalize("NFD", nfc)
        self.git("config", "core.precomposeUnicode", "false")
        self.git("checkout", "-qb", "side")
        self.write(nfd, AGENT)
        self.git("add", "-A")
        self.git("commit", "-qnm", "side adds an unreviewed decomposed name")
        self.git("checkout", "-q", "main")
        self.write("other.txt", "x\n")
        self.git("add", "-A")
        self.git("commit", "-qnm", "main moves on")
        self.git("merge", "--no-ff", "--no-commit", "side")
        self.cacheinfo(nfc, AGENT)  # the parent's entry stays; its twin is new
        self.git("config", "core.precomposeUnicode", "true")
        r = self.run_tool("check", "--staged", "--paths-only")
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertEqual(r.stdout.split(), [nfc])

    @unittest.skipUnless(sys.platform == "darwin", "git precomposes Unicode names only on macOS")
    def test_one_name_respelled_into_two_entries_checks_the_one_git_did_not_pair(self):
        nfd, nfc, sign = "eng/A\u030a.md", "eng/\u00c5.md", "eng/\u212b.md"  # one spelling under precomposition
        self.git("config", "core.precomposeUnicode", "false")
        self.write(nfd, AGENT)
        self.git("add", "-A")
        self.git("commit", "-qnm", "an unreviewed decomposed name")
        self.git("rm", "-q", "--cached", nfd)
        self.cacheinfo(nfc, AGENT)
        self.cacheinfo(sign, AGENT)
        self.git("config", "core.precomposeUnicode", "true")
        r = self.run_tool("check", "--staged", "--paths-only")
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertEqual(len(r.stdout.split()), 1, r.stdout)
        self.git("commit", "-qnm", "two spellings")
        self.assertEqual(self.run_tool("check", "--since", "HEAD^").returncode, 1)

    @unittest.skipUnless(sys.platform == "darwin", "git precomposes Unicode names only on macOS")
    def test_an_addition_beside_a_rename_of_its_other_spelling_is_checked(self):
        import unicodedata
        nfc = "eng/caf\u00e9.md"
        nfd = unicodedata.normalize("NFD", nfc)
        self.git("config", "core.precomposeUnicode", "false")
        self.write(nfd, AGENT)
        self.git("add", "-A")
        self.git("commit", "-qnm", "an unreviewed decomposed name")
        self.git("mv", nfd, "eng/archive.txt")
        self.cacheinfo(nfc, AGENT.replace("version: 1.0.0", "version: 1.0.1"))
        self.git("config", "core.precomposeUnicode", "true")
        r = self.run_tool("check", "--staged", "--paths-only")
        self.assertEqual(r.stdout.split(), [nfc], r.stderr)
        self.git("commit", "-qnm", "renamed away and re-added")
        self.assertEqual(self.run_tool("check", "--since", "HEAD^").returncode, 1)

    def test_removing_an_ignore_entry_checks_the_files_it_hid(self):
        self.write(".agent-review-ignore", "eng/hidden.md\n")
        self.git("add", ".agent-review-ignore")
        self.commit_unreviewed("eng/hidden.md")
        self.write(".agent-review-ignore", "# nothing ignored\n")
        self.git("add", ".agent-review-ignore")
        r = self.run_tool("check", "--staged", "--paths-only")
        self.assertEqual(r.stdout.split(), ["eng/hidden.md"], r.stderr)
        self.assertNotEqual(self.commit("unignore").returncode, 0)
        self.git("commit", "-qnm", "unignore")
        self.assertEqual(self.run_tool("check", "--since", "HEAD^").returncode, 1)

    def test_running_the_tool_writes_no_bytecode_into_the_skill(self):
        self.write("eng/x.md", AGENT)
        self.run_tool("check", "--all")
        self.assertEqual(list(self.skill.rglob("*.pyc")), [])

    def test_paths_only_z_writes_utf8_bytes_whatever_the_stream_encoding(self):
        name = "eng/caf\u00e9\nb.md"
        self.write(name, AGENT)
        for enc in ("utf-16", "ascii"):
            env = {**os.environ, "AGENT_REVIEW_TODAY": CACHE_DAY, "PYTHONIOENCODING": enc}
            r = subprocess.run([sys.executable, str(self.skill / "scripts/agent_review.py"), "check", "--all",  # no -I: it ignores PYTHONIOENCODING
                                "--paths-only", "-z"], cwd=self.root, capture_output=True, env=env)
            self.assertEqual(r.stdout, name.encode() + b"\0", (enc, r.stderr))

    def test_moving_a_gemini_definition_out_needs_a_review(self):
        self.commit_unreviewed(".gemini/agents/x.md")
        (self.root / ".claude/agents").mkdir(parents=True)
        self.git("mv", ".gemini/agents/x.md", ".claude/agents/x.md")
        r = self.run_tool("check", "--staged", "--paths-only")
        self.assertEqual(r.stdout.split(), [".claude/agents/x.md"])

    def test_snapshot_checks_never_ask_the_working_tree_about_gemini(self):
        """A staged agent stays checked when its working-tree directory is swapped for a link into `~/.gemini`."""
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            (home / ".gemini/agents").mkdir(parents=True)
            self.write("eng/reviewer.md", AGENT)
            self.git("add", "eng/reviewer.md")
            shutil.rmtree(self.root / "eng")
            os.symlink(home / ".gemini/agents", self.root / "eng")
            env = {**os.environ, "AGENT_REVIEW_TODAY": CACHE_DAY, "HOME": str(home)}
            r = subprocess.run([sys.executable, "-I", str(self.skill / "scripts/agent_review.py"), "check", "--staged",
                                "--paths-only"], cwd=self.root, capture_output=True, text=True, env=env)
            self.assertEqual(r.stdout.split(), ["eng/reviewer.md"], r.stderr)

    def test_hook_runs_from_a_subdirectory(self):
        self.write("eng/reviewer.md", AGENT)
        self.git("add", "eng/reviewer.md")
        r = subprocess.run(["git", "commit", "-q", "-m", "x"], cwd=self.root / "eng", capture_output=True, text=True,
                           env=self.env)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("need a review", r.stderr)

    def test_untracked_ignore_file_does_not_hide_staged_agents(self):
        self.write("eng/reviewer.md", AGENT)
        self.git("add", "eng/reviewer.md")
        self.write(".agent-review-ignore", "*.md\n")
        self.assertNotEqual(self.commit().returncode, 0)
        self.git("add", ".agent-review-ignore")
        self.assertEqual(self.commit().returncode, 0, "a committed ignore entry is a reviewed decision")

    def test_stamping_a_file_that_is_not_utf8_is_a_usage_error(self):
        (self.root / "eng").mkdir()
        (self.root / "eng/x.md").write_bytes(b"---\nname: \xff\n---\n")
        r = self.run_tool("stamp", "eng/x.md")
        self.assertEqual(r.returncode, 2, r.stderr)
        self.assertIn("not UTF-8", r.stderr)
        self.assertNotIn("Traceback", r.stderr)

    def test_paths_only_z_separates_names_with_nul(self):
        name = "eng/a\nb.md"
        self.write(name, AGENT)
        r = self.run_tool("check", "--all", "--paths-only", "-z")
        self.assertEqual(r.stdout, name + "\0")

    def test_breaking_an_existing_agent_is_malformed(self):
        self.commit_unreviewed("eng/reviewer.md")
        p = self.root / "eng/reviewer.md"
        p.write_text(p.read_text().replace("tools: Read, Grep\n---", "tools: Read, Grep\n"))
        self.git("add", "eng/reviewer.md")
        r = self.commit()
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("malformed", r.stderr)

    def test_symlink_replaced_by_an_agent_is_checked(self):
        (self.root / "eng").mkdir()
        os.symlink("../README.md", self.root / "eng/reviewer.md")
        self.git("add", "-A")
        self.git("commit", "-q", "--no-verify", "-m", "symlink")
        (self.root / "eng/reviewer.md").unlink()
        self.write("eng/reviewer.md", AGENT)
        self.git("add", "eng/reviewer.md")
        self.assertIn("T", self.git("diff", "--cached", "--name-status").stdout)
        r = self.commit()
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("unreviewed", r.stderr)

    def test_a_rename_from_a_skipped_path_is_checked_as_new(self):
        for old, ignore in (("docs/SKILL.md", ""), ("docs/notes.md", "docs/notes.md\n")):
            with self.subTest(old):
                self.write(".agent-review-ignore", ignore)
                self.commit_unreviewed(old)
                self.git("add", "-A")
                self.git("commit", "-q", "--no-verify", "-m", "ignore list")
                base = self.git("rev-parse", "HEAD").stdout.strip()
                (self.root / ".claude/agents").mkdir(parents=True, exist_ok=True)
                self.git("mv", old, ".claude/agents/example.md")
                r = self.run_tool("check", "--staged")
                self.assertEqual(r.returncode, 1)
                self.assertIn("unreviewed", r.stderr)
                self.git("commit", "-q", "--no-verify", "-m", "move")
                self.assertEqual(self.run_tool("check", "--since", base).returncode, 1)
                self.git("rm", "-q", ".claude/agents/example.md")
                self.git("commit", "-q", "--no-verify", "-m", "reset")

    def test_a_rename_from_an_ineligible_old_path_is_checked_as_new(self):
        """The old side of a rename is judged by its own revision: not .md, or ignored there (even when the same
        change un-ignores it), it was never checked as an agent."""
        for old, ignore in (("docs/old.txt", ""), ("docs/notes.md", "docs/notes.md\n")):
            with self.subTest(old):
                self.write(".agent-review-ignore", ignore)
                self.commit_unreviewed(old)
                self.git("add", "-A")
                self.git("commit", "-q", "--no-verify", "-m", "ignore list")
                base = self.git("rev-parse", "HEAD").stdout.strip()
                new = "docs/agent.md"
                self.git("mv", old, new)
                self.write(".agent-review-ignore", "")
                self.git("add", "-A")
                r = self.run_tool("check", "--staged")
                self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
                self.assertIn("unreviewed", r.stderr)
                self.git("commit", "-q", "--no-verify", "-m", "move")
                self.assertEqual(self.run_tool("check", "--since", base).returncode, 1)
                self.git("rm", "-q", new)
                self.git("commit", "-q", "--no-verify", "-m", "reset")

    def test_a_file_that_replaced_a_symlink_is_new(self):
        """A symlink's blob is its target text: it was never an agent, so a regular file with the same bytes is new."""
        text = AGENT if len(AGENT.encode()) < 1000 else AGENT[:900]
        os.symlink(text, self.root / "agent.md")
        self.git("add", "agent.md")
        self.git("commit", "-q", "--no-verify", "-m", "link")
        base = self.git("rev-parse", "HEAD").stdout.strip()
        (self.root / "agent.md").unlink()
        self.write("agent.md", text)
        self.git("add", "agent.md")
        r = self.run_tool("check", "--staged")
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.git("commit", "-q", "--no-verify", "-m", "file")
        self.assertEqual(self.run_tool("check", "--since", base).returncode, 1)

    def test_diff_modes_never_read_skipped_entries(self):
        """A submodule is no file, and an ignored one is never read: both pass, staged and on the branch."""
        head = self.git("rev-parse", "HEAD").stdout.strip()
        base = head
        self.write(".agent-review-ignore", "external.md\n")
        self.git("add", ".agent-review-ignore")
        for name in ("external.md", "plain.md"):
            self.git("update-index", "--add", "--cacheinfo", f"160000,{'e' * 40},{name}")  # a commit only the submodule has
        r = self.run_tool("check", "--staged")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.git("commit", "-q", "--no-verify", "-m", "submodules")
        r = self.run_tool("check", "--since", base)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_a_carriage_return_in_a_file_name_is_kept(self):
        self.write("agent\rname.md", AGENT)
        self.git("add", "-A")
        for args in (["check", "--all"], ["check", "--staged"]):
            with self.subTest(args):
                r = self.run_tool(*args)
                self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
                self.assertIn("unreviewed", r.stdout + r.stderr)

    def test_diff_modes_take_no_path_or_all(self):
        for mode in (["--staged"], ["--since", "HEAD"]):
            for extra in (["/outside.md"], ["--all"]):
                with self.subTest(mode + extra):
                    r = self.run_tool("check", *mode, *extra)
                    self.assertEqual(r.returncode, 2)
                    self.assertIn("take no PATH or --all", r.stderr)

    def test_a_md_symlink_is_malformed_unless_ignored(self):
        """Links are never followed (no target or path resolution to get wrong): a .md link is refused, whatever
        it points at, until .agent-review-ignore lists it."""
        self.commit_unreviewed("vendor/agent.md")
        self.write("real.txt", "not an agent\n")
        (self.root / "eng").mkdir()
        os.symlink("../vendor/agent.md", self.root / "eng/reviewer.md")
        os.symlink("../real.txt", self.root / "eng/notes.md")
        self.git("add", "-A")
        r = self.commit("links")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("eng/reviewer.md: a symlink", r.stderr)
        self.assertIn("eng/notes.md: a symlink", r.stderr)
        r = self.run_tool("check", "--all", "--paths-only")
        self.assertIn("eng/reviewer.md", r.stdout.split())
        self.assertEqual(self.run_tool("stamp", "eng/reviewer.md").returncode, 2)
        self.write(".agent-review-ignore", "eng/notes.md\neng/reviewer.md\n")
        self.git("add", "-A")
        self.assertEqual(self.commit("links, listed").returncode, 0)

    def test_git_line_ending_conversion_keeps_a_stamp_ok(self):
        self.write(".gitattributes", "*.md text eol=crlf\n")
        self.git("add", ".gitattributes")
        self.git("commit", "-q", "-m", "attributes")
        p = self.root / "eng/reviewer.md"
        p.parent.mkdir()
        p.write_bytes(AGENT.replace("\n", "\r\n").encode())
        self.assertEqual(self.run_tool("stamp", "eng/reviewer.md").returncode, 0)
        self.git("add", "eng/reviewer.md")
        self.assertNotIn(b"\r", self.git("show", ":eng/reviewer.md").stdout.encode(), "git stored LF")
        self.assertEqual(self.commit("stamped").returncode, 0)
        self.git("checkout", "-q", "-b", "feat")
        self.assertEqual(self.run_tool("check", "--since", "HEAD~1").returncode, 0)

    def test_flow_mapping_version_bump_is_not_a_change_and_a_name_edit_is(self):
        self.write("eng/reviewer.md", "---\n{version: 1.0.0, name: N, description: D}\n---\nbody\n")
        self.git("add", "-A")
        self.git("commit", "-q", "--no-verify", "-m", "flow agent")
        self.write("eng/reviewer.md", "---\n{version: 1.0.1, name: N, description: D}\n---\nbody\n")
        self.git("add", "-A")
        self.assertEqual(self.commit("bump").returncode, 0)
        self.write("eng/reviewer.md", "---\n{version: 1.0.1, name: M, description: D}\n---\nbody\n")
        self.git("add", "-A")
        self.assertNotEqual(self.commit("rename agent").returncode, 0)

    def test_non_utf8_files(self):
        self.write("notes/latin1.md", "")
        (self.root / "notes/latin1.md").write_bytes("---\nname: caf\u00e9\n---\n".encode("latin-1"))
        self.git("add", "-A")
        r = self.commit("latin-1 note")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("not UTF-8", r.stderr)
        self.commit_unreviewed("eng/reviewer.md")
        (self.root / "eng/reviewer.md").write_bytes(AGENT.replace("Review the diff", "Review the caf\u00e9").encode("latin-1"))
        self.git("add", "eng/reviewer.md")
        r = self.commit()
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("malformed", r.stderr)

    def test_hook_ignores_commits_without_agent_files(self):
        self.write("notes.txt", "x")
        self.git("add", "notes.txt")
        self.assertEqual(self.commit().returncode, 0)

    def test_hook_blocks_when_the_checker_is_missing(self):
        shutil.rmtree(self.skill)
        self.write("notes.txt", "x")
        self.git("add", "-A")
        r = self.commit()
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("aec install skill agent-definition-reviewer", r.stderr)


if __name__ == "__main__":
    unittest.main()
