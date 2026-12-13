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

# What agency-agents' add-metadata.py does to the same file: re-wraps the
# description, adds contributors, bumps the version. Not a content change.
AGENT_METADATA_REWRITE = """---
name: Code Reviewer
description: >
  Reviews code changes for correctness.   Use after code is written.
version: 1.0.1
author: someone
contributors:
  - "someone-else"
tools: Read, Grep
---
Review the diff and report findings.
""".replace("---\nReview", "---\n\n# Code Reviewer\n\nReview")

# The shape agency-agents' build_front_matter actually writes: quoted scalars,
# a re-folded description, its fixed key order, unknown keys (the stamp) after tools.
AGENT_REAL_METADATA_SHAPE = '''---
name: "Code Reviewer"
description: >
  Reviews code changes for correctness. Use after code
  is written.
version: 1.1.0
author: someone
contributors:
  - "someone"
  - "another"
source: bernierllc/agency-agents
division: eng
color: blue
tools: Read, Grep
vibe: Calm and exact.
{stamp}
---

# Code Reviewer

Review the diff and report findings.
'''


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

    def run_tool(self, *args, today=CACHE_DAY):
        env = {**os.environ, "AGENT_REVIEW_TODAY": today}
        return subprocess.run([sys.executable, "-I", str(self.skill / "scripts/agent_review.py"), *args],
                              cwd=self.root, capture_output=True, text=True, env=env)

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


class TestVendoredParser(unittest.TestCase):
    def test_frontmatter_py_matches_the_repo_copy(self):
        upstream = SKILL.parent / "scripts/frontmatter.py"
        if not upstream.is_file():
            self.skipTest("not inside claude-skills")
        self.assertEqual((SKILL / "scripts/frontmatter.py").read_text(), upstream.read_text(),
                         "copy scripts/frontmatter.py into agent-definition-reviewer/scripts/ again")


class TestParsing(Repo):
    def test_quotes_inside_a_value_are_content(self):
        p = self.write("eng/reviewer.md", AGENT.replace("Review the diff", "Review").replace(
            "tools: Read, Grep", "argument-hint: Run ls 'My Files'"))
        self.run_tool("stamp", "eng/reviewer.md")
        p.write_text(p.read_text().replace("'My Files'", "My Files"))
        self.assertEqual(self.status("eng/reviewer.md"), "changed")

    def test_re_quoting_a_value_is_not_a_change(self):
        p = self.write("eng/reviewer.md", AGENT)
        self.run_tool("stamp", "eng/reviewer.md")
        # add-metadata.py re-quotes only name and description; every other key is compared as written
        p.write_text(p.read_text().replace("name: Code Reviewer", 'name: "Code Reviewer"').replace(
            "description: >\n  Reviews", "description: >-\n  Reviews"))
        self.assertEqual(self.status("eng/reviewer.md"), "ok")

    def test_add_metadata_escaped_quote_rewrite_is_not_a_change(self):
        p = self.write("eng/reviewer.md", AGENT.replace("description: >\n  Reviews code changes for correctness.",
                                                         'description: Reviews "risky" code changes.'))
        self.run_tool("stamp", "eng/reviewer.md")
        p.write_text(p.read_text().replace('description: Reviews "risky" code changes. Use after code is written.',
                                           'description: "Reviews \\"risky\\" code changes. Use after code is written."'))
        self.assertIn('\\"risky\\"', p.read_text())
        self.assertEqual(self.status("eng/reviewer.md"), "ok")

    def test_structured_fields_keep_their_structure(self):
        base = AGENT.replace("tools: Read, Grep\n", "tools: # read-only\n  - Read\n  - Grep\nmcpServers:\n  github:\n    command: gh\n")
        cases = {
            "block list item": base.replace("  - Grep\n", "  - Grep\n  - Bash\n"),
            "comment": base.replace("# read-only", "# read-write"),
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

    def test_invalid_name_or_description_is_malformed_and_names_the_key(self):
        for label, text in {
            "unterminated quote": AGENT.replace("description: >\n  Reviews", 'description: "Reviews'),
            "bad escape": AGENT.replace("description: >\n  Reviews", 'description: "Reviews \\q'),
            "flow list": AGENT.replace("description: >\n  Reviews code changes for correctness. Use after code is written.", "description: [Reviews]"),
        }.items():
            with self.subTest(label):
                self.write("eng/reviewer.md", text)
                r = self.run_tool("check", "eng/reviewer.md")
                self.assertEqual((r.returncode, r.stdout.split()[0]), (1, "malformed"))
                self.assertIn("'description'", r.stderr)
                self.assertNotIn("'v'", r.stderr)

    def test_layout_edits_are_changes(self):
        base = AGENT.replace("tools: Read, Grep\n", "tools: Read\nexample: |-\n  one\n\n  two\nmcpServers:\n  {github: {command: gh}}\n").replace(
            "Review the diff and report findings.", "    code block\n\nReview the diff.")
        cases = {
            "blank line in a literal block": base.replace("  one\n\n  two", "  one\n  two"),
            "value moved onto its key line": base.replace("mcpServers:\n  {github", "mcpServers: {github"),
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

    def test_frontmatter_this_reader_does_not_model_is_malformed(self):
        for label, text in {
            "explicit key after a bookkeeping field": AGENT.replace("tools: Read, Grep\n", "? tools\n: Read\n"),
            "explicit name key": AGENT.replace("name: Code Reviewer\n", "? name\n: Code Reviewer\n"),
            "multi-line double-quoted description": AGENT.replace(
                "description: >\n  Reviews code changes for correctness. Use after code is written.", 'description: "Reviews\n  #alpha\n  code"'),
            "anchored flow list": AGENT.replace(
                "description: >\n  Reviews code changes for correctness. Use after code is written.", "description: &desc [Review]"),
        }.items():
            with self.subTest(label):
                self.write("eng/reviewer.md", text)
                r = self.run_tool("check", "eng/reviewer.md")
                self.assertEqual((r.returncode, r.stdout.split()[:1]), (1, ["malformed"]), r.stderr)

    def test_plain_description_folded_onto_indented_lines_is_read(self):
        text = AGENT.replace("description: >\n  Reviews code changes for correctness. Use after code is written.",
                             "description: Reviews code changes\n             for correctness. Use after code is written.")
        self.write("eng/reviewer.md", text)
        self.assertEqual(self.status("eng/reviewer.md"), "unreviewed")
        self.write("eng/reviewer.md", text.replace("             for", "  # note\n             for"))
        self.assertEqual(self.run_tool("check", "eng/reviewer.md").stdout.split()[:1], ["malformed"])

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

    def test_untracked_ignore_file_does_not_hide_staged_agents(self):
        self.write("eng/reviewer.md", AGENT)
        self.git("add", "eng/reviewer.md")
        self.write(".agent-review-ignore", "*.md\n")
        self.assertNotEqual(self.commit().returncode, 0)
        self.git("add", ".agent-review-ignore")
        self.assertEqual(self.commit().returncode, 0, "a committed ignore entry is a reviewed decision")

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
        self.assertEqual(self.commit("symlink").returncode, 0)
        (self.root / "eng/reviewer.md").unlink()
        self.write("eng/reviewer.md", AGENT)
        self.git("add", "eng/reviewer.md")
        self.assertIn("T", self.git("diff", "--cached", "--name-status").stdout)
        r = self.commit()
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("unreviewed", r.stderr)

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
