"""check-plan-labels.py against real temporary git repos: every rule red and green, classification, the
multi-file layouts, --staged against the index, --report, and exit codes 0/1/2."""
from __future__ import annotations

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(__file__))
from helpers import LAYOUTS, Repo, plan  # noqa: E402

ROADMAP = "plans/ROADMAP.md"


def listed(*names: str) -> str:
    return "# Roadmap\n\n" + "".join(f"- [{n}]({n})\n" for n in names)


class Base(unittest.TestCase):
    def repo(self, files=None, commit=True) -> Repo:
        r = Repo(files, commit)
        self.addCleanup(r.close)
        return r

    def assertClean(self, p):
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)

    def assertRule(self, p, rule, where=""):
        self.assertEqual(p.returncode, 1, p.stdout + p.stderr)
        hits = [ln for ln in p.stdout.splitlines() if f"[{rule}]" in ln and where in ln]
        self.assertTrue(hits, f"no [{rule}] at {where!r} in:\n{p.stdout}")

    def one(self, doc: str, name: str = "a.md", roadmap: str | None = None) -> Repo:
        return self.repo({f"plans/{name}": doc, ROADMAP: roadmap if roadmap is not None else listed(name)})


class Layouts(Base):
    def test_every_layout_is_clean(self):
        for name, files in LAYOUTS.items():
            with self.subTest(layout=name):
                self.assertClean(self.repo(files).check())

    def test_no_plans_at_all_is_clean(self):
        self.assertClean(self.repo().check())


class Classification(Base):
    def test_reference_by_suffix_and_kind_skips_plan_rules(self):
        files = {"plans/x-spec.md": "# spec, no frontmatter\n", "plans/y-notes.md": "# n\n",
                 "plans/z-inventory.md": "# i\n", "plans/k.md": "---\nkind: reference\n---\n# k\n",
                 "plans/p.md": plan(body="[s](x-spec.md) [n](y-notes.md) [i](z-inventory.md) [k](k.md)\n"),
                 ROADMAP: listed("p.md")}
        self.assertClean(self.repo(files).check())

    def test_unlinked_reference_fails_listed(self):
        p = self.repo({"plans/x-spec.md": "# spec\n", "plans/p.md": plan(), ROADMAP: listed("p.md")}).check()
        self.assertRule(p, "listed", "plans/x-spec.md")

    def test_no_frontmatter_is_a_plan(self):
        p = self.one("# just prose\n").check()
        self.assertRule(p, "status", "plans/a.md:1")
        self.assertRule(p, "owner", "plans/a.md:1")

    def test_unterminated_frontmatter_is_no_frontmatter(self):
        self.assertRule(self.one("---\nstatus: approved\nowner: x\n# no closing fence\n").check(), "status")

    def test_archive_and_non_scan_roots_are_ignored(self):
        files = {"plans/archive/old.md": "# nope\n", "planning/x.md": "# nope\n", "docs/x.md": "# nope\n",
                 "packages/a/b/plans/x.md": "# not packages/*/plans\n"}
        self.assertClean(self.repo(files).check())

    def test_completed_plans_are_archived_and_skipped(self):
        bad = "no frontmatter, Later\n- [ ] open\n"
        files = {ROADMAP: listed(), "plans/completed/old.md": bad, "plans/billing/completed/older.md": bad,
                 "docs/team/plans/completed/x.md": bad}
        r = self.repo(files)
        self.assertClean(r.check())
        r.write({"plans/completed/new.md": bad})
        r.git("add", "-A")
        self.assertClean(r.check("--staged"))
        self.assertIn("1 markdown files", r.check("--report").stdout)  # only the ROADMAP

    def test_node_modules_is_never_walked(self):
        r = self.repo({ROADMAP: listed("a.md"), "plans/a.md": plan()})
        bad = "no frontmatter, Tier 2\n"
        r.write({"packages/x/node_modules/dep/plans/p.md": bad, "plans/node_modules/dep/q.md": bad,
                 "docs/node_modules/dep/plans/r.md": bad})
        os.chmod(r.dir / "packages/x/node_modules", 0)  # walking into it would raise: proves it is pruned, not read
        self.assertClean(r.check())


class StatusOwner(Base):
    def test_ignored_output_is_never_scanned(self):
        # A gitignored build directory under a scan root (docs/feature-map/dist) holds no plans, even if it has markdown.
        r = self.one(plan())
        r.write({".gitignore": "docs/site/dist/\n", "docs/site/dist/plans/stray.md": "# built, unlisted\n"})
        self.assertClean(r.check())

    def test_untracked_plan_is_still_checked_and_deleted_one_is_not(self):
        r = self.one(plan())
        r.write({"plans/new.md": "# no frontmatter\n"})
        self.assertRule(r.check(), "listed", "plans/new.md")
        os.remove(r.dir / "plans/new.md")
        os.remove(r.dir / "plans/a.md")
        r.write({ROADMAP: listed()})
        self.assertClean(r.check())

    def test_each_valid_status(self):
        for s in ("approved", "future", "backlog", "done"):
            with self.subTest(status=s):
                self.assertClean(self.one(plan(status=s)).check())

    def test_bad_and_missing_status(self):
        self.assertRule(self.one(plan(status="in-progress")).check(), "status", "plans/a.md:1")
        self.assertRule(self.one("---\nowner: x\n---\n").check(), "status")

    def test_missing_and_empty_owner(self):
        self.assertRule(self.one("---\nstatus: approved\n---\n").check(), "owner")
        self.assertRule(self.one(plan(owner='""')).check(), "owner")
        self.assertRule(self.one(plan(owner="[]")).check(), "owner")
        self.assertRule(self.one(plan(owner="[ , ]")).check(), "owner")
        self.assertClean(self.one(plan(owner="[ops, docs]")).check())

    def test_quoted_values_and_trailing_comments(self):
        self.assertClean(self.one("---\nstatus: \"approved\"  # yes\nowner: 'ops'\n---\n").check())


class Done(Base):
    def test_open_task_markers_fail_under_done(self):
        for marker in ("- [ ]", "* [ ]", "+ [ ]", "1. [ ]", "2) [ ]", "    - [ ]", "\t* [ ]"):
            with self.subTest(marker=marker):
                self.assertRule(self.one(plan(status="done", body=f"# p\n\n{marker} left\n")).check(),
                                "done", "plans/a.md:8")

    def test_closed_and_fenced_tasks_pass(self):
        body = "# p\n\n- [x] ok\n- [X] ok\n\n```\n- [ ] fenced\n```\n~~~\n* [ ] tilde\n~~~\n"
        self.assertClean(self.one(plan(status="done", body=body)).check())

    def test_inner_shorter_fence_does_not_close_a_longer_one(self):
        body = "# p\n\n````md\n```\n- [ ] inside the outer fence\n```\n- [ ] still inside\n````\n"
        self.assertClean(self.one(plan(status="done", body=body)).check())
        after = body + "- [ ] outside\n"
        self.assertRule(self.one(plan(status="done", body=after)).check(), "done", "a.md:14")

    def test_fence_closes_only_on_bare_same_char_run(self):
        # "```js" inside a fence is not a closer (it has an info string); 1.0.0 closed on it and exposed the task
        self.assertClean(self.one(plan(status="done", body="# p\n\n```\n```js\n- [ ] inside\n```\n")).check())
        # a tilde run never closes a backtick fence, nor a backtick run a tilde fence
        self.assertClean(self.one(plan(status="done", body="# p\n\n```\n~~~\n- [ ] inside\n```\n")).check())
        self.assertClean(self.one(plan(status="done", body="# p\n\n~~~\n```\n- [ ] inside\n~~~\n")).check())
        # and the real closer does close: a task after it is checked
        self.assertRule(self.one(plan(status="done", body="# p\n\n```\n```js\n```\n- [ ] after\n")).check(),
                        "done")

    def test_open_task_under_approved_is_fine(self):
        self.assertClean(self.one(plan(body="- [ ] todo\n")).check())

    def test_superseded_needs_existing_successor(self):
        self.assertRule(self.one(plan(status="superseded")).check(), "done")
        self.assertRule(self.one(plan(status="superseded", extra="superseded_by: gone.md\n")).check(), "done")
        files = {"plans/a.md": plan(status="superseded", extra="superseded_by: b.md\n"), "plans/b.md": plan(),
                 ROADMAP: listed("a.md", "b.md")}
        self.assertClean(self.repo(files).check())
        files["plans/a.md"] = plan(status="superseded", extra="superseded_by: plans/b.md\n")  # repo-relative also ok
        self.assertClean(self.repo(files).check())

    def test_superseded_with_open_task_fails(self):
        files = {"plans/a.md": plan(status="superseded", extra="superseded_by: b.md\n", body="- [ ] x\n"),
                 "plans/b.md": plan(), ROADMAP: listed("a.md", "b.md")}
        self.assertRule(self.repo(files).check(), "done")


class Listed(Base):
    def test_unlisted_plan(self):
        self.assertRule(self.one(plan(), roadmap="# Roadmap\n").check(), "listed", "plans/a.md:1")

    def test_no_roadmap(self):
        self.assertRule(self.repo({"plans/a.md": plan()}).check(), "listed", "plans/a.md")

    def test_broken_roadmap_link(self):
        p = self.one(plan(), roadmap=listed("a.md") + "- [gone](gone.md)\n").check()
        self.assertRule(p, "listed", "plans/ROADMAP.md:4")

    def test_own_scan_root_roadmap_wins_over_root(self):
        files = {"docs/x/plans/ROADMAP.md": "# x\n", "docs/x/plans/a.md": plan(),
                 ROADMAP: "- [a](../docs/x/plans/a.md)\n"}
        self.assertRule(self.repo(files).check(), "listed", "docs/x/plans/a.md")

    def test_external_and_anchor_links_ignored(self):
        rm = listed("a.md") + "- [site](https://example.com/x.md)\n- [anchor](a.md#step-2)\n- [img](x.png)\n"
        self.assertClean(self.one(plan(), roadmap=rm).check())


class LabelLocation(Base):
    def test_heading_suffix_at_end_passes(self):
        self.assertClean(self.one(plan(body="## Step 2: thing (Future)\n### Step 3 (backlog)\n")).check())

    def test_mid_heading_suffix(self):
        self.assertRule(self.one(plan(body="## Step 2 (Future): thing\n")).check(), "label-location", "a.md:6")

    def test_status_body_line(self):
        for line in ("Status: Backlog", "**Status:** future", "- Status: Future (needs design)"):
            with self.subTest(line=line):
                self.assertRule(self.one(plan(body=f"# p\n\n{line}\n")).check(), "label-location")

    def test_bold_prefix(self):
        for line in ("**Backlog** do it later", "- **Future**: x", "1. __backlog__ y", "## **Backlog** Step 1"):
            with self.subTest(line=line):
                self.assertRule(self.one(plan(body=f"# p\n\n{line}\n")).check(), "label-location")

    def test_roadmap_section_must_match_plan_status(self):
        rm = "# Roadmap\n\n## Backlog\n\n- [A](a.md)\n"
        self.assertRule(self.one(plan(), roadmap=rm).check(), "label-location", "plans/ROADMAP.md:5")
        self.assertClean(self.one(plan(status="backlog"), roadmap=rm).check())
        self.assertRule(self.one(plan(status="future"), roadmap=rm).check(), "label-location")

    def test_roadmap_subheading_stays_inside_park_section(self):
        rm = "# Roadmap\n\n## Future\n\n### Payments\n\n- [A](a.md)\n\n## Now\n\n- [B](b.md)\n"
        r = self.repo({"plans/a.md": plan(), "plans/b.md": plan(), ROADMAP: rm})
        p = r.check()
        self.assertRule(p, "label-location", "plans/ROADMAP.md:7")
        self.assertNotIn("ROADMAP.md:11", p.stdout)  # an equal-level heading ends the section

    def test_word_in_prose_is_fine(self):
        self.assertClean(self.one(plan(body="# p\n\nThe future of billing is backlog-free.\n")).check())


class PseudoLabels(Base):
    def test_each_pseudo_label_in_each_place(self):
        places = {
            "heading": lambda w: plan(body=f"## {w}: export\n"),
            "frontmatter": lambda w: plan(extra=f"priority: {w}\n"),
            "status line": lambda w: plan(body=f"# p\n\nPriority: {w}\n"),
        }
        for word in ("Later", "Tier 2", "tier3", "scheduling pending", "Ready to begin"):
            for place, make in places.items():
                with self.subTest(word=word, place=place):
                    self.assertRule(self.one(make(word)).check(), "pseudo-label")

    def test_roadmap_list_lead(self):
        self.assertRule(self.one(plan(), roadmap="- Later: [A](a.md)\n").check(), "pseudo-label", "ROADMAP.md:1")
        self.assertRule(self.one(plan(), roadmap="- [A](a.md) Tier 2 — x\n").check(), "pseudo-label")
        self.assertClean(self.one(plan(), roadmap="- [A](a.md): to do later, after tier 2 ships\n").check())

    def test_prose_and_words_containing_it_are_fine(self):
        self.assertClean(self.one(plan(body="# p\n\nWe will do this later. Collateral, bilateral.\n")).check())

    def test_allow_with_reason_exempts_and_is_printed(self):
        p = self.one(plan(body="## Later phase <!-- plan-labels: allow vendor's own phase name -->\n")).check()
        self.assertClean(p)
        self.assertIn("vendor's own phase name", p.stdout)

    def test_allow_in_frontmatter(self):
        doc = plan(extra="title: Later phase <!-- plan-labels: allow vendor phase name -->\n")
        p = self.one(doc).check()
        self.assertClean(p)
        self.assertIn("vendor phase name", p.stdout + p.stderr)
        self.assertRule(self.one(plan(extra="title: Later phase\n")).check(), "pseudo-label", "plans/a.md:4")

    def test_allow_without_reason_fails(self):
        p = self.one(plan(body="## Later phase <!-- plan-labels: allow -->\n")).check()
        self.assertRule(p, "allow-reason")
        self.assertRule(p, "pseudo-label")


class Modes(Base):
    def test_report_counts_and_exits_zero(self):
        p = self.one("# nothing\n", roadmap="# Roadmap\n").check("--report")
        self.assertClean(p)
        self.assertIn("status: 1", p.stdout)
        self.assertIn("listed: 1", p.stdout)
        self.assertIn("pseudo-label: 0", p.stdout)

    def test_bad_flags_exit_2(self):
        r = self.repo()
        for args in (("--bogus",), ("--staged", "--staged")):
            with self.subTest(args=args):
                self.assertEqual(r.check(*args).returncode, 2)

    @unittest.skipIf(hasattr(os, "geteuid") and os.geteuid() == 0, "root reads mode-000 files")
    def test_unreadable_file_exits_2(self):
        r = self.one(plan())
        os.chmod(r.dir / "plans/a.md", 0)
        p = r.check()
        self.assertEqual(p.returncode, 2, p.stdout + p.stderr)
        self.assertIn("cannot read", p.stderr)

    @unittest.skipIf(hasattr(os, "geteuid") and os.geteuid() == 0, "root lists mode-000 directories")
    def test_unreadable_directory_exits_2(self):
        r = self.repo({"plans/secret/x.md": "# bad\n", ROADMAP: listed()})
        os.chmod(r.dir / "plans/secret", 0)
        p = r.check()
        self.assertEqual(p.returncode, 2, p.stdout + p.stderr)
        self.assertIn("cannot list", p.stderr)

    @unittest.skipIf(hasattr(os, "geteuid") and os.geteuid() == 0, "root lists mode-000 directories")
    def test_unreadable_untracked_directory_exits_2(self):
        r = self.repo({ROADMAP: listed()})
        (r.dir / "plans/secret").mkdir()
        (r.dir / "plans/secret/x.md").write_text("# bad\n")
        os.chmod(r.dir / "plans/secret", 0)  # git ls-files warns and exits 0 here
        p = r.check()
        self.assertEqual(p.returncode, 2, p.stdout + p.stderr)
        self.assertIn("cannot list everything", p.stderr)

    def test_benign_git_stderr_does_not_fail_the_listing(self):
        r = self.repo({"plans/x.md": plan(), ROADMAP: listed("x.md")})
        from helpers import GIT_ENV
        p = r.check(env={**GIT_ENV, "GIT_TRACE": "1"})  # trace lines go to stderr on a complete listing
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)

    def test_unreadable_directory_fails_under_a_translated_locale(self):
        r = self.repo({ROADMAP: listed()})
        (r.dir / "plans/secret").mkdir()
        (r.dir / "plans/secret/x.md").write_text("# bad\n")
        os.chmod(r.dir / "plans/secret", 0)
        from helpers import GIT_ENV
        p = r.check(env={**GIT_ENV, "LC_ALL": "fr_FR.UTF-8", "LANG": "fr_FR.UTF-8", "LANGUAGE": "fr"})
        self.assertEqual(p.returncode, 2, p.stdout + p.stderr)

    def test_warning_naming_a_path_with_the_phrase_is_not_a_partial_listing(self):
        r = self.repo({ROADMAP: listed()})
        (r.dir / "plans/could not open directory").mkdir()
        os.symlink("nowhere", r.dir / "plans/could not open directory/.gitignore")  # git warns, naming it, and lists everything
        p = r.check()
        self.assertIn("could not open directory", p.stderr + str(r.git("ls-files", "-o", "--exclude-standard", "--", "plans").stderr))
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)

    def test_line_separator_in_a_path_does_not_start_a_diagnostic_line(self):
        for sep in ("\u2028", "\x1c", "\x0b", "\x0c", "\r"):  # str.splitlines would break on each
            with self.subTest(sep=repr(sep)):
                r = self.repo({ROADMAP: listed()})
                d = r.dir / f"plans/a{sep}warning: could not open directory b"
                d.mkdir()
                os.symlink("nowhere", d / ".gitignore")  # git warns, naming the path, and lists everything
                p = r.check()
                self.assertEqual(p.returncode, 0, p.stdout + p.stderr)

    def test_tracked_plan_replaced_by_directory_checks_its_contents(self):
        r = self.repo({"plans/task.md": plan(), ROADMAP: listed("task.md")})
        os.remove(r.dir / "plans/task.md")
        (r.dir / "plans/task.md").mkdir()
        (r.dir / "plans/task.md/README.md").write_text("# notes\n")
        p = r.check()
        self.assertNotIn("Is a directory", p.stdout + p.stderr)
        self.assertNotEqual(p.returncode, 2, p.stdout + p.stderr)

    def test_tracked_directory_replaced_by_symlink_is_not_read(self):
        import tempfile
        r = self.repo({"plans/sub/x.md": plan(), ROADMAP: listed("sub/x.md")})
        out = tempfile.mkdtemp()
        self.addCleanup(lambda: __import__("shutil").rmtree(out))
        with open(os.path.join(out, "x.md"), "w") as f:
            f.write("# bad\n")  # would fail [status] if read
        os.remove(r.dir / "plans/sub/x.md")
        os.rmdir(r.dir / "plans/sub")
        os.symlink(out, r.dir / "plans/sub")
        p = r.check()
        self.assertNotIn("status", p.stdout + p.stderr)

    def test_staged_outside_git_exits_2(self):
        import tempfile
        d = tempfile.mkdtemp()
        self.addCleanup(os.rmdir, d)
        from helpers import CHECK, GIT_ENV
        import subprocess
        p = subprocess.run([sys.executable, "-B", str(CHECK), "--staged"], cwd=d, capture_output=True, text=True,
                           env={**GIT_ENV, "GIT_CEILING_DIRECTORIES": os.path.dirname(d)})
        self.assertEqual(p.returncode, 2, p.stdout + p.stderr)


class Staged(Base):
    """--staged reads the index only, and scopes to what the commit touches plus docs linked from touched ROADMAPs."""

    def clean_repo(self) -> Repo:
        return self.repo({"plans/a.md": plan(), "plans/b.md": plan(), ROADMAP: listed("a.md", "b.md")})

    def test_nothing_staged_exits_zero_even_with_bad_tree(self):
        r = self.clean_repo()
        r.write({"plans/a.md": "# broken in the working tree only\n"})
        self.assertClean(r.check("--staged"))

    def test_staged_outside_scan_roots_exits_zero(self):
        r = self.repo({"plans/a.md": "# bad but untouched\n"})
        r.write({"src.txt": "x"})
        r.git("add", "src.txt")
        self.assertClean(r.check("--staged"))

    def test_reads_index_not_working_tree(self):
        r = self.clean_repo()
        r.write({"plans/a.md": "# bad\n"})
        r.git("add", "plans/a.md")
        r.write({"plans/a.md": plan()})  # fixed only in the working tree
        self.assertRule(r.check("--staged"), "status", "plans/a.md")
        r2 = self.clean_repo()
        r2.write({"plans/a.md": plan(owner="other")})
        r2.git("add", "plans/a.md")
        r2.write({"plans/a.md": "# broken, unstaged\n"})
        self.assertClean(r2.check("--staged"))

    def test_crlf_file_parses_like_lf_in_both_modes(self):
        # a CRLF file in the index: 1.1.0 never matched the closing fence, so the fence swallowed the rest
        crlf = plan(status="done", body="# p\n\n```\n- [ ] inside\n```\n- [ ] after\n").replace("\n", "\r\n")
        r = self.clean_repo()
        r.write({"plans/a.md": crlf})
        r.git("add", "plans/a.md")
        self.assertIn("i/crlf", r.git("ls-files", "--eol", "plans/a.md").stdout)  # the index holds CRLF
        for mode in (("--staged",), ()):
            p = r.check(*mode)
            self.assertRule(p, "done", "plans/a.md:")
            self.assertEqual(sum("[done]" in ln for ln in p.stdout.splitlines()), 1, p.stdout)  # only "after"
        r.write({"plans/a.md": crlf.replace("- [ ] after\r\n", "")})
        r.git("add", "plans/a.md")
        self.assertClean(r.check("--staged"))

    def test_partial_stage_reports_only_touched(self):
        r = self.repo({"plans/a.md": plan(), "plans/old.md": "# legacy, no frontmatter\n",
                       ROADMAP: listed("a.md", "old.md")})
        r.write({"plans/a.md": plan(owner="x")})
        r.git("add", "plans/a.md")
        self.assertClean(r.check("--staged"))
        self.assertEqual(r.check().returncode, 1)  # the whole tree still fails on old.md

    def test_roadmap_only_commit_dropping_a_link_fails(self):
        r = self.clean_repo()
        r.write({ROADMAP: listed("a.md")})
        r.git("add", ROADMAP)
        self.assertRule(r.check("--staged"), "listed", "plans/b.md")

    def test_deleted_plan_still_linked_fails(self):
        r = self.clean_repo()
        r.git("rm", "-q", "plans/b.md")
        self.assertRule(r.check("--staged"), "listed", "plans/ROADMAP.md")

    def test_renamed_plan_needs_its_link_updated(self):
        r = self.clean_repo()
        r.git("mv", "plans/b.md", "plans/c.md")
        p = r.check("--staged")
        self.assertRule(p, "listed", "plans/c.md")
        self.assertRule(p, "listed", "plans/ROADMAP.md")
        r.write({ROADMAP: listed("a.md", "c.md")})
        r.git("add", ROADMAP)
        self.assertClean(r.check("--staged"))

    def test_move_into_archive_with_stale_link_fails_then_passes(self):
        r = self.clean_repo()
        (r.dir / "plans/archive").mkdir()
        r.git("mv", "plans/b.md", "plans/archive/b.md")
        self.assertRule(r.check("--staged"), "listed", "plans/ROADMAP.md")
        r.write({ROADMAP: listed("a.md")})
        r.git("add", ROADMAP)
        self.assertClean(r.check("--staged"))

    def test_move_out_of_archive_brings_it_under_the_rules(self):
        r = self.repo({"plans/a.md": plan(), ROADMAP: listed("a.md"), "plans/archive/old.md": "# legacy\n"})
        r.git("mv", "plans/archive/old.md", "plans/old.md")
        p = r.check("--staged")
        self.assertRule(p, "status", "plans/old.md")
        self.assertRule(p, "listed", "plans/old.md")

    def test_new_bad_plan_fails(self):
        r = self.clean_repo()
        r.write({"plans/c.md": "---\nstatus: Later\nowner: x\n---\n"})
        r.git("add", "plans/c.md")
        p = r.check("--staged")
        self.assertRule(p, "status")
        self.assertRule(p, "pseudo-label")
        self.assertRule(p, "listed", "plans/c.md")

    def test_mid_merge_checks_the_index(self):
        r = self.clean_repo()
        r.git("checkout", "-q", "-b", "side")
        r.write({ROADMAP: listed("a.md")})  # side drops b's link
        r.git("commit", "-qam", "drop b")
        r.git("checkout", "-q", "main")
        r.write({"plans/a.md": plan(owner="main-team")})
        r.git("commit", "-qam", "edit a")
        r.git("merge", "--no-commit", "--no-ff", "side")
        self.assertRule(r.check("--staged"), "listed", "plans/b.md")

    def test_staged_dot_plans_and_nested_roots(self):
        r = self.repo(LAYOUTS["dot-plans"])
        r.write({".plans/two.md": plan()})
        r.git("add", ".plans/two.md")
        self.assertRule(r.check("--staged"), "listed", ".plans/two.md")
        r.write({".plans/ROADMAP.md": "# Roadmap\n\n- [One](one.md)\n- [Two](two.md)\n"})
        r.git("add", ".plans/ROADMAP.md")
        self.assertClean(r.check("--staged"))

    def test_initial_commit_without_head(self):
        r = self.repo({"plans/a.md": plan(), ROADMAP: listed("a.md")}, commit=False)
        r.git("add", "-A")
        self.assertClean(r.check("--staged"))
        r.write({"plans/a.md": "# bad\n"})
        r.git("add", "-A")
        self.assertRule(r.check("--staged"), "status")


if __name__ == "__main__":
    unittest.main()
