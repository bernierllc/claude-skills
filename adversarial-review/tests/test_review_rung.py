"""Run: python3 adversarial-review/tests/test_review_rung.py (CI: unittest discover)

Pins scripts/review-rung.py (the reviewer fallback chain state) and that SKILL.md tells agents to use it:
the rule lived only in pr-review-loop.md, which agents do not load, so they asked Matt about quota instead.
"""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SKILL = Path(__file__).resolve().parents[1]
TOOL = SKILL / "scripts" / "review-rung.py"


class ReviewRung(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.state = os.path.join(self.tmp.name, "review-rungs.json")

    def tearDown(self):
        self.tmp.cleanup()

    def read_state(self):
        with open(self.state) as f:
            return json.load(f)

    def rung(self, *args):
        env = {**os.environ, "REVIEW_RUNGS_FILE": self.state}
        return subprocess.run([sys.executable, str(TOOL), *args], capture_output=True, text=True, env=env)

    def test_chain_order_and_fallthrough(self):
        self.assertEqual(self.rung("next").stdout.strip(), "codex-local")
        self.rung("out", "codex-local", "--reason", "out of credits")
        self.assertEqual(self.rung("next").stdout.strip(), "cursor")
        self.rung("out", "cursor", "--reason", "usage limit", "--until", "2999-01-01T00:00:00Z")
        self.assertEqual(self.rung("next").stdout.strip(), "claude-sonnet")
        self.rung("out", "claude-sonnet", "--reason", "x")
        r = self.rung("next")
        self.assertEqual((r.returncode, r.stdout), (1, ""))

    def test_rung_returns_after_until_or_ok(self):
        r = self.rung("out", "codex-local", "--reason", "x", "--until", "2000-01-01T00:00:00Z")
        self.assertIn("not in the future", r.stderr)
        self.assertEqual(self.rung("next").stdout.strip(), "codex-local")
        self.rung("out", "codex-local", "--reason", "x")
        self.assertIn("run `ok codex-local` once it works again", self.rung("next").stderr)
        self.rung("ok", "codex-local")
        self.assertEqual(self.rung("next").stdout.strip(), "codex-local")
        self.assertEqual(self.read_state()["rungs"]["codex-local"]["status"], "available")

    def test_agy_is_never_a_rung_and_bad_input_is_refused(self):
        self.assertNotEqual(self.rung("out", "agy", "--reason", "x").returncode, 0)
        self.assertNotEqual(self.rung("out", "cursor", "--reason", "x", "--until", "next week").returncode, 0)
        self.assertNotEqual(self.rung("out", "cursor", "--reason", " ").returncode, 0)
        self.assertFalse(os.path.exists(self.state))

    def test_a_reset_without_a_zone_is_utc_and_never_breaks_next_or_show(self):
        for until in ("2999-12-06", "2999-12-06T00:00:00"):
            self.rung("out", "codex-local", "--reason", "x")
            self.assertEqual(self.rung("out", "cursor", "--reason", "resets", "--until", until).returncode, 0)
            self.assertEqual(self.read_state()["rungs"]["cursor"]["until"], "2999-12-06T00:00:00Z")
            self.assertEqual(self.rung("next").stdout.strip(), "claude-sonnet")
            show = self.rung("show")
            self.assertEqual(show.returncode, 0, show.stderr)
            self.assertIn("cursor         out", show.stdout)
        self.rung("out", "cursor", "--reason", "x", "--until", "2000-01-01")
        self.assertEqual(self.rung("next").stdout.strip(), "cursor")

    def test_an_offset_reset_is_converted_to_utc(self):
        self.assertEqual(self.rung("out", "cursor", "--reason", "x", "--until", "2026-12-06T17:00:00-08:00").returncode, 0)
        self.assertEqual(self.read_state()["rungs"]["cursor"]["until"], "2026-12-07T01:00:00Z")
        self.assertNotEqual(self.rung("out", "cursor", "--reason", "x", "--until", "").returncode, 0)

    def test_a_bad_state_file_fails_loudly_and_a_bad_until_fails_closed(self):
        for bad in ("", "{not json", '{"rungs": null}', "[]"):
            with open(self.state, "w") as f:
                f.write(bad)
            r = self.rung("next")
            self.assertEqual(r.returncode, 2, bad)
            self.assertNotIn("Traceback", r.stderr)
            self.assertIn("review-rung:", r.stderr)
        for entries in ({"codex-local": "out"}, {"cursor": None}):
            with open(self.state, "w") as f:
                json.dump({"rungs": entries}, f)
            for cmd in ("next", "show"):
                r = self.rung(cmd)
                self.assertEqual(r.returncode, 2, (entries, cmd, r.stderr))
                self.assertNotIn("Traceback", r.stderr)
        for bad, warning in (({"status": "out", "until": "soon"}, "unreadable until"),
                             ({"status": "out", "until": 123}, "unreadable until"),
                             ({"status": "exhausted"}, "unknown status")):
            with open(self.state, "w") as f:
                json.dump({"rungs": {"codex-local": bad}}, f)
            r = self.rung("next")
            self.assertEqual(r.stdout.strip(), "cursor", bad)
            self.assertIn(warning, r.stderr)
        with open(self.state, "w") as f:
            json.dump({"rungs": {"agy": "x"}}, f)  # not a rung: never read, never blocks
        self.assertEqual(self.rung("next").stdout.strip(), "codex-local")
        r = self.rung("out", "cursor", "--reason", "x", "--until", "0001-01-01T00:00:00+01:00")
        self.assertEqual(r.returncode, 2)
        self.assertNotIn("Traceback", r.stderr)

    def test_an_unwritable_state_dir_fails_without_a_traceback(self):
        d = os.path.join(self.tmp.name, "ro")
        os.makedirs(d)
        os.chmod(d, 0o500)
        self.state = os.path.join(d, "review-rungs.json")
        try:
            r = self.rung("out", "cursor", "--reason", "x")
        finally:
            os.chmod(d, 0o700)
        self.assertEqual(r.returncode, 2)
        self.assertNotIn("Traceback", r.stderr)

    def test_an_empty_state_path_means_the_default_never_the_working_directory(self):
        home = os.path.join(self.tmp.name, "home")
        env = {**os.environ, "REVIEW_RUNGS_FILE": "", "HOME": home}
        r = subprocess.run([sys.executable, str(TOOL), "out", "cursor", "--reason", "x"],
                           capture_output=True, text=True, env=env, cwd=self.tmp.name)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue(os.path.exists(os.path.join(home, ".claude", "references", "review-rungs.json")))

    def test_a_missing_state_directory_is_created(self):
        self.state = os.path.join(self.tmp.name, "new", "dir", "review-rungs.json")
        self.assertEqual(self.rung("out", "cursor", "--reason", "x").returncode, 0)
        self.assertEqual(self.read_state()["rungs"]["cursor"]["status"], "out")

    def test_concurrent_refusals_are_all_kept(self):
        env = {**os.environ, "REVIEW_RUNGS_FILE": self.state}
        procs = [subprocess.Popen([sys.executable, str(TOOL), "out", r, "--reason", "x"], env=env)
                 for r in ("codex-local", "cursor", "claude-sonnet") * 4]
        for proc in procs:
            self.assertEqual(proc.wait(), 0)
        rungs = self.read_state()["rungs"]
        self.assertTrue(all(rungs[r]["status"] == "out" for r in rungs), rungs)
        self.assertEqual([f for f in os.listdir(self.tmp.name) if f.startswith(".review-rungs.") and f != ".review-rungs.lock"], [])

    def test_skill_tells_agents_to_use_it(self):
        doc = " ".join((SKILL / "SKILL.md").read_text(encoding="utf-8").split())
        self.assertIn("Pick primary with `python3 <skill dir>/scripts/review-rung.py next`; log refusals with `out <rung>`", doc)
        help_text = " ".join(self.rung("--help").stdout.split())
        for line in ("Never ask Matt to top up a quota or approve a fallback", "without --until it stays out until `ok`",
                     "`next` prints codex-local: attest it as codex", "1 = every rung is out (wait, spend nothing)"):
            self.assertIn(line, help_text)


if __name__ == "__main__":
    unittest.main()
