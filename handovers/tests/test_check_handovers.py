"""Run: python3 -B -m unittest discover -s handovers/tests -p 'test_*.py'

Behavior tests for check-handovers.py: each failure mode gets its own fixture repo in a real temp dir, and the
script runs as a consuming repo would run it (a subprocess, cwd = the repo). Assertions read the JSON result or
the exit code and the named fix, never whole-output bytes.
"""
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SKILL = Path(__file__).resolve().parents[1]
SCRIPT = SKILL / "scripts" / "check-handovers.py"
TODAY = "2026-12-03"

GOOD = {
    "id": "hov:billing-api-invoices",
    "service": "billing-api",
    "needs": "[ifc:billing/invoices#Create, ifc:billing/invoices#Void]",
    "interim_seam": "src/billing/client.ts",
    "marker": "INTERIM(hov:billing-api-invoices)",
    "trigger": "billing-api publishes a runtime exposing every part in `needs`",
    "owner_plan": "plan:2026-12-01-invoices",
    "replace_steps": "plan:2026-12-01-invoices#step-4",
    "data_to_migrate": "none",
    "delete_on_replace": "[src/billing/client.ts]",
    "keep_green": "[tests/billing-seam.contract.test.ts]",
    "review_by": "2027-03-01",
    "status": "open",
}


def handover(fields=None, drop=()):
    f = {**GOOD, **(fields or {})}
    body = "\n".join(f"{k}: {v}" for k, v in f.items() if k not in drop)
    return f"---\n{body}\n---\n\n# Billing invoices interim\n"


class Repo:
    def __init__(self, git=False):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        if git:
            subprocess.run(["git", "init", "-q", str(self.root)], check=True)

    def write(self, rel, text):
        p = self.root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")
        return self

    def standard(self, **kw):
        """One valid open handover with its marked seam."""
        self.write("docs/handovers/invoices.md", handover(**kw))
        return self.write("src/billing/client.ts", "// INTERIM(hov:billing-api-invoices) direct call until billing-api ships\nexport {}\n")

    def run(self, *args):
        r = subprocess.run([sys.executable, "-B", str(SCRIPT), "--today", TODAY, *args],
                           cwd=self.root, capture_output=True, text=True)
        return r

    def result(self):
        r = self.run("--format", "json")
        return r.returncode, json.loads(r.stdout)

    def close(self):
        self._tmp.cleanup()


class CheckHandovers(unittest.TestCase):
    def repo(self, git=False):
        r = Repo(git)
        self.addCleanup(r.close)
        return r

    def failures(self, repo):
        code, out = repo.result()
        return code, out["failures"]

    def assertFails(self, repo, problem_part, fix_part):
        code, fails = self.failures(repo)
        self.assertEqual(code, 1, fails)
        hit = [f for f in fails if problem_part in f["problem"]]
        self.assertTrue(hit, f"no failure mentioning {problem_part!r}: {fails}")
        self.assertIn(fix_part, hit[0]["fix"])
        return fails

    # --- clean cases -------------------------------------------------------------------------------------
    def test_valid_open_handover_passes_and_is_listed(self):
        for git in (False, True):
            with self.subTest(git=git):
                repo = self.repo(git).standard()
                r = repo.run()
                self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
                self.assertIn("hov:billing-api-invoices", r.stdout)
                self.assertIn("2027-03-01", r.stdout)
                self.assertIn("billing-api publishes a runtime", r.stdout)

    def test_repo_without_handovers_passes(self):
        repo = self.repo().write("src/a.ts", "export {}\n")
        code, out = repo.result()
        self.assertEqual((code, out["failures"], out["open"]), (0, [], []))

    def test_block_lists_and_quotes_parse(self):
        text = handover(drop=("needs",)).replace("---\nid:", "---\nneeds:\n  - 'ifc:billing/invoices#Create'\n  - ifc:billing/invoices#Void  # comment\nid:")
        repo = self.repo().standard()
        repo.write("docs/handovers/invoices.md", text)
        code, out = repo.result()
        self.assertEqual(code, 0, out["failures"])
        self.assertEqual(out["open"][0]["needs"], ["ifc:billing/invoices#Create", "ifc:billing/invoices#Void"])

    def test_unindented_block_lists_parse(self):
        text = handover(drop=("needs",)).replace("---\nid:", "---\nneeds:\n- ifc:billing/invoices#Create\n- ifc:billing/invoices#Void\nid:")
        repo = self.repo().standard()
        repo.write("docs/handovers/invoices.md", text)
        code, out = repo.result()
        self.assertEqual(code, 0, out["failures"])
        self.assertEqual(out["open"][0]["needs"], ["ifc:billing/invoices#Create", "ifc:billing/invoices#Void"])

    def test_comment_after_quoted_scalar_is_dropped(self):
        for q in ('"', "'"):
            with self.subTest(quote=q):
                repo = self.repo().standard(fields={"status": f"{q}open{q} # waiting", "review_by": f"{q}2027-03-01{q}  # q1"})
                code, out = repo.result()
                self.assertEqual(code, 0, out["failures"])
                self.assertEqual(len(out["open"]), 1)

    def test_escaped_quotes_keep_the_whole_value(self):
        for raw, want in (("'provider''s API ships # all parts'  # note", "provider's API ships # all parts"),
                          ('"the \\"v2\\" runtime ships" # note', 'the "v2" runtime ships'),
                          ('"first\\nsecond c:\\\\x"', 'first\\nsecond c:\\x')):
            with self.subTest(raw=raw):
                code, out = self.repo().standard(fields={"trigger": raw}).result()
                self.assertEqual(code, 0, out["failures"])
                self.assertEqual(out["open"][0]["trigger"], want)

    def test_git_subdirectory_root_skips_ignored_files(self):
        repo = self.repo(git=True)
        repo.write(".gitignore", "app/ignored/\n").write("app/ignored/example.ts", "// INTERIM(hov:x-y)\n")
        repo.write("app/src/a.ts", "export {}\n")
        r = subprocess.run([sys.executable, "-B", str(SCRIPT), "--root", "app", "--today", TODAY, "--format", "json"],
                           cwd=repo.root, capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    # --- failure modes -----------------------------------------------------------------------------------
    def test_scalar_field_written_as_list_fails(self):
        for field, value in (("interim_seam", "[src/billing/client.ts]"), ("review_by", "[2027-03-01]"), ("id", "[hov:billing-api-invoices]")):
            with self.subTest(field=field):
                repo = self.repo().standard(fields={field: value})
                self.assertFails(repo, f"field `{field}` is a list, not a single value", f"`{field}: <value>`")

    def test_list_valued_seam_does_not_skip_the_marker_check(self):
        repo = self.repo().standard(fields={"interim_seam": "[src/billing/client.ts]"}).write("src/billing/client.ts", "export {}\n")
        code, _ = self.failures(repo)
        self.assertEqual(code, 1)

    def test_marker_with_no_handover_file_fails(self):
        repo = self.repo().standard().write("src/other.ts", "// INTERIM(hov:search-api-ranking)\n")
        self.assertFails(repo, "INTERIM(hov:search-api-ranking)` names no handover file", "docs/handovers/<slug>.md")

    def test_marker_with_no_handover_found_in_git_repo_including_untracked(self):
        repo = self.repo(git=True).standard().write("lib/x.py", "# INTERIM(hov:search-api-ranking)\n")
        self.assertFails(repo, "names no handover file", "id: hov:search-api-ranking")

    def test_open_handover_without_marker_in_seam_fails(self):
        repo = self.repo().standard().write("src/billing/client.ts", "export {}\n")
        self.assertFails(repo, "has no `INTERIM(hov:billing-api-invoices)` marker", "at the top of src/billing/client.ts")

    def test_open_handover_whose_seam_is_missing_fails(self):
        repo = self.repo().write("docs/handovers/invoices.md", handover())
        self.assertFails(repo, "does not exist", "interim_seam")

    def test_review_by_passed_on_open_handover_fails(self):
        repo = self.repo().standard(fields={"review_by": "2026-12-02"})
        self.assertFails(repo, "review_by 2026-12-02 has passed", "new `review_by:` date")

    def test_review_by_passed_is_fine_once_replaced(self):
        repo = self.repo().write("docs/handovers/invoices.md", handover({"review_by": "2026-01-01", "status": "replaced"}))
        code, fails = self.failures(repo)
        self.assertEqual((code, fails), (0, []))

    def test_review_by_not_a_date_fails(self):
        self.assertFails(self.repo().standard(fields={"review_by": "soon"}), "not a YYYY-MM-DD date", "2027-03-01")

    def test_each_missing_field_fails_naming_it(self):
        for field in GOOD:
            with self.subTest(field=field):
                repo = self.repo().standard(drop=(field,))
                self.assertFails(repo, f"field `{field}` is missing", f"add `{field}:`")

    def test_needs_entry_not_an_ifc_id_fails(self):
        for bad in ("ai.generate", "ifc:billing/invoices", "ifc:billing#Create", "billing/invoices#Create"):
            with self.subTest(bad=bad):
                repo = self.repo().standard(fields={"needs": f"[ifc:billing/invoices#Create, {bad}]"})
                self.assertFails(repo, f"`needs` entry `{bad}` is not an interface part id", "ifc:<ctx>/<name>#<Part>")

    def test_list_field_written_as_scalar_fails(self):
        self.assertFails(self.repo().standard(fields={"keep_green": "tests/seam.test.ts"}), "`keep_green` is not a list", "keep_green: [")

    def test_id_not_matching_service_and_file_name_fails(self):
        repo = self.repo().write("docs/handovers/bills.md", handover())
        repo.write("src/billing/client.ts", "// INTERIM(hov:billing-api-invoices)\n")
        self.assertFails(repo, "does not match service `billing-api` and file name `bills`", "id: hov:billing-api-bills")

    def test_marker_field_not_matching_id_fails(self):
        repo = self.repo().standard(fields={"marker": "INTERIM(hov:billing-api-other)"})
        self.assertFails(repo, "does not match id `hov:billing-api-invoices`", "marker: INTERIM(hov:billing-api-invoices)")

    def test_unknown_status_fails(self):
        self.assertFails(self.repo().standard(fields={"status": "done"}), "status `done`", "open, triggered or replaced")

    def test_replaced_handover_with_marker_left_behind_fails(self):
        repo = self.repo().standard(fields={"status": "replaced"})
        self.assertFails(repo, "says replaced", "delete the interim code and its marker")

    def test_no_frontmatter_fails(self):
        repo = self.repo().write("docs/handovers/invoices.md", "# just prose\n")
        self.assertFails(repo, "no frontmatter block", "`---` frontmatter")

    def test_text_output_names_each_fix_and_exits_1(self):
        repo = self.repo().standard(fields={"review_by": "2026-01-01"}).write("a.go", "// INTERIM(hov:x-y)\n")
        r = repo.run()
        self.assertEqual(r.returncode, 1)
        fail_lines = [l for l in r.stdout.splitlines() if l.startswith("FAIL ")]
        self.assertEqual(len(fail_lines), 2, r.stdout)
        self.assertTrue(all(". Fix: " in l for l in fail_lines), r.stdout)

    # --- hygiene -----------------------------------------------------------------------------------------
    def test_skill_docs_examples_are_not_scanned_as_markers(self):
        # A consuming repo vendors the skill (SKILL.md quotes an example marker); the checker skips its own dir.
        r = subprocess.run([sys.executable, "-B", str(SCRIPT), "--root", str(SKILL.parent), "--today", TODAY, "--format", "json"],
                           capture_output=True, text=True)
        self.assertNotIn("handovers/SKILL.md", r.stdout)

    def test_bad_today_is_a_usage_error(self):
        self.assertEqual(self.repo().run("--today", "tomorrow").returncode, 2)

    def test_running_writes_no_bytecode_into_the_skill(self):
        self.repo().standard().run()
        self.assertEqual(list(SKILL.rglob("__pycache__")), [], "the checker must not write bytecode into the skill dir")


if __name__ == "__main__":
    unittest.main()
