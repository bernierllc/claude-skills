#!/usr/bin/env python3
"""Tests for skills/carry-on/scripts/session_inventory.py.

Run from the repository root:
  python3 -m unittest discover -s tests -v

Each test that needs git builds a throwaway repository in a temporary folder; nothing outside it is
touched. The checks that matter most are the ones that decide what a handoff offers to delete or
counts as saved: the leftover split, unknown counts, and the untracked-file list a saved copy is
built from.
"""
import datetime as dt
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "skills" / "carry-on" / "scripts" / "session_inventory.py"
EXAMPLE = ROOT / "skills" / "carry-on" / "config.example.json"
sys.path.insert(0, str(SCRIPT.parent))
import session_inventory as si  # noqa: E402

GIT_ENV = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@example.invalid",
               GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@example.invalid",
               GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1")


def sh(cwd, *args):
    subprocess.run(["git", *args], cwd=cwd, env=GIT_ENV, check=True, capture_output=True)


class Repo:
    """A throwaway repository with one commit on main and a config file beside it."""

    def __init__(self, extra_config=None):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name) / "repo"
        self.root.mkdir()
        sh(self.root, "init", "-q", "-b", "main")
        (self.root / "README").write_text("x\n")
        sh(self.root, "add", "README")
        sh(self.root, "commit", "-q", "-m", "first")
        cfg = {"git_root": str(self.root)}
        cfg.update(extra_config or {})
        self.config = Path(self.tmp.name) / "carry-on.json"
        self.config.write_text(json.dumps(cfg))

    def write(self, rel, text="x\n"):
        p = self.root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)
        return p

    def git(self):
        return si.Git(si.Config(self.config))

    def cli(self, *args):
        return subprocess.run([sys.executable, str(SCRIPT), "--config", str(self.config), *args],
                              cwd=self.root, env=GIT_ENV, capture_output=True, text=True)

    def close(self):
        self.tmp.cleanup()


class UntrackedListTests(unittest.TestCase):
    """Finding 1: the saved copy's file list comes from the script, and every left-out file is named."""

    def setUp(self):
        self.repo = Repo()
        self.repo.write(".claude/commands/new-command.md")  # authored work under a noise folder
        self.repo.write("Sources/build/out.o")              # real build output
        self.repo.write("src/new.swift")
        self.repo.write("debug.log")

    def tearDown(self):
        self.repo.close()

    def test_noise_folder(self):
        rx = re.compile(si.DEFAULT_NOISE)
        self.assertEqual(si.noise_folder(rx, ".claude/commands/x.md"), ".claude/")
        self.assertEqual(si.noise_folder(rx, "Sources/build/out.o"), "Sources/build/")
        self.assertEqual(si.noise_folder(rx, "build/"), "build/")  # a `git status` folder entry
        self.assertEqual(si.noise_folder(rx, "debug.log"), "(by file name)")
        self.assertIsNone(si.noise_folder(rx, "src/new.swift"))
        self.assertIsNone(si.noise_folder(rx, "src/builder/x.swift"))  # "builder" is not "build"

    def test_left_out_files_are_reported_not_dropped(self):
        kept, left, err = self.repo.git().untracked(self.repo.root)
        self.assertIsNone(err)
        self.assertEqual(kept, ["src/new.swift"])
        self.assertEqual(left[".claude/"], [".claude/commands/new-command.md"])
        self.assertEqual(left["Sources/build/"], ["Sources/build/out.o"])
        self.assertEqual(left["(by file name)"], ["debug.log"])
        # nothing vanishes: every untracked file is either kept or named as left out
        self.assertEqual(len(kept) + sum(map(len, left.values())), 4)

    def test_keep_overrides_the_noise_pattern(self):
        kept, left, _ = self.repo.git().untracked(self.repo.root, keep=[".claude/commands/"])
        self.assertIn(".claude/commands/new-command.md", kept)
        self.assertNotIn(".claude/", left)
        self.assertIn("Sources/build/", left)

    def test_the_configured_noise_pattern_is_used(self):
        repo = Repo({"untracked_noise_regex": r"(^|/)Pods/$"})
        try:
            repo.write("Pods/lib.a")
            repo.write(".claude/commands/new-command.md")
            kept, left, _ = repo.git().untracked(repo.root)
            self.assertEqual(kept, [".claude/commands/new-command.md"])
            self.assertEqual(list(left), ["Pods/"])
        finally:
            repo.close()

    def test_cli_writes_the_list_and_names_what_it_left_out(self):
        out = Path(self.repo.tmp.name) / "list"
        p = self.repo.cli("--untracked-list", str(self.repo.root), "--out", str(out))
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(out.read_bytes(), b"src/new.swift\0")
        self.assertIn("to save: 1 new file(s)", p.stdout)
        self.assertIn("left out as build or tool output: 3 file(s)", p.stdout)
        self.assertIn(".claude/  1  (e.g. .claude/commands/new-command.md)", p.stdout)
        self.assertIn("--keep <folder>", p.stdout)

    def test_cli_list_feeds_tar_with_matching_counts(self):
        # the step 3 recipe: the list count and the tarball count must agree
        out = Path(self.repo.tmp.name) / "list"
        tgz = Path(self.repo.tmp.name) / "u.tgz"
        self.repo.cli("--untracked-list", str(self.repo.root), "--out", str(out), "--keep", ".claude/commands")
        subprocess.run(["tar", "-czf", str(tgz), "--null", "-T", str(out)], cwd=self.repo.root, check=True)
        names = subprocess.run(["tar", "-tzf", str(tgz)], capture_output=True, text=True).stdout.split()
        self.assertEqual(sorted(names), [".claude/commands/new-command.md", "src/new.swift"])
        self.assertEqual(out.read_bytes().count(b"\0"), len(names))

    def test_cli_fails_loudly_when_git_cannot_list(self):
        out = Path(self.repo.tmp.name) / "list"
        p = self.repo.cli("--untracked-list", str(Path(self.repo.tmp.name) / "not-a-repo"), "--out", str(out))
        self.assertEqual(p.returncode, 1)
        self.assertIn("cannot list new files", p.stderr)

    def test_cli_requires_out(self):
        p = self.repo.cli("--untracked-list", str(self.repo.root))
        self.assertEqual(p.returncode, 2)


class ConfigValidationTests(unittest.TestCase):
    """Finding 3: an optional-section mistake is a bad config (exit 2), never a traceback."""

    def problems(self, **extra):
        return si.config_problems(dict({"git_root": "."}, **extra))

    def test_the_example_config_is_valid(self):
        self.assertEqual(si.config_problems(json.loads(EXAMPLE.read_text())), [])

    def test_minimal_config_is_valid(self):
        self.assertEqual(self.problems(), [])

    def test_each_mistake_is_named(self):
        cases = {
            "ledgers.dir is required": dict(ledgers={"verifier": "v.py", "gate": ["L.md"]}),
            "needs a capture group": dict(extra_gate_checks=[{"name": "x", "command": ["echo"], "value_regex": r"v=\d"}]),
            "command must be a non-empty list": dict(extra_gate_checks=[{"name": "x", "command": "echo v=1", "value_regex": r"v=(\d)"}]),
            "value_regex is required": dict(extra_gate_checks=[{"name": "x", "command": ["echo"]}]),
            "untracked_noise_regex is not a valid regex": dict(untracked_noise_regex="(build"),
            "reviews.status_command must be": dict(reviews={"status_command": "tool status"}),
            "processes.execs must be": dict(processes={"execs": "pytest"}),
            "ledgers.gate must be": dict(ledgers={"dir": ".", "gate": "L.md"}),
            "successor_after_takeover_tokens must be": dict(successor_after_takeover_tokens="250k"),
        }
        for expected, extra in cases.items():
            with self.subTest(expected):
                self.assertTrue(any(expected in p for p in self.problems(**extra)), self.problems(**extra))
        for key in ("successor_at_context_tokens", "successor_after_takeover_tokens", "successor_hard_ceiling_tokens",
                    "coordinator_successor_after_takeover_tokens", "coordinator_successor_hard_ceiling_tokens"):
            for bad in (0, -1, 2.5, True, "250000"):
                with self.subTest(key=key, value=bad):
                    self.assertTrue(any(f"{key} must be a whole number" in p for p in self.problems(**{key: bad})))

    def test_the_hard_ceiling_must_be_above_the_after_takeover_figure(self):
        """A ceiling at or below the after-takeover figure would make every handoff a mid-item one."""
        for extra, soft_key in (
                (dict(successor_hard_ceiling_tokens=250_000), "successor_after_takeover_tokens"),
                (dict(successor_after_takeover_tokens=700_000), "successor_after_takeover_tokens"),
                (dict(successor_at_context_tokens=700_000), "successor_at_context_tokens"),  # deprecated key
                (dict(coordinator_successor_hard_ceiling_tokens=500_000), "coordinator_successor_after_takeover_tokens"),
                (dict(coordinator_successor_after_takeover_tokens=900_000),
                 "coordinator_successor_after_takeover_tokens")):
            with self.subTest(**extra):
                self.assertTrue(any(f"must be above {soft_key}" in p for p in self.problems(**extra)),
                                self.problems(**extra))
        self.assertEqual(self.problems(successor_after_takeover_tokens=300_000, successor_hard_ceiling_tokens=500_000), [])
        # The old pair a project may still have (250,000 / 400,000) stays valid.
        self.assertEqual(self.problems(successor_at_context_tokens=250_000, successor_hard_ceiling_tokens=400_000), [])

    def test_missing_git_root(self):
        self.assertIn('config needs "git_root"', si.config_problems({}))

    def test_cli_exits_2_for_the_two_reproduced_crashes(self):
        for extra in (dict(ledgers={"verifier": "v.py", "gate": ["L.md"]}),
                      dict(extra_gate_checks=[{"name": "x", "command": ["echo", "v=1"], "value_regex": r"v=\d"}])):
            repo = Repo(extra)
            try:
                p = repo.cli()
                self.assertEqual(p.returncode, 2, p.stdout + p.stderr)
                self.assertIn("bad config", p.stderr)
                self.assertNotIn("Traceback", p.stderr)
            finally:
                repo.close()

    def test_the_hand_off_limits_are_reported(self):
        """Both roles' hand-off limits in use, the defaults when the config has none."""
        for extra, worker, coordinator in (
                ({}, (250_000, 650_000), (500_000, 850_000)),
                (dict(successor_after_takeover_tokens=180_000, successor_hard_ceiling_tokens=300_000,
                      coordinator_successor_after_takeover_tokens=400_000,
                      coordinator_successor_hard_ceiling_tokens=700_000), (180_000, 300_000), (400_000, 700_000))):
            repo = Repo(extra)
            try:
                p = repo.cli("--json", "--no-gate")
                self.assertEqual(p.returncode, 0, p.stderr)
                lim = json.loads(p.stdout)["handoff"]["limits"]
                for role, (soft, hard) in (("worker", worker), ("coordinator", coordinator)):
                    self.assertEqual((lim[role]["after_takeover"], lim[role]["hard_ceiling"]), (soft, hard))
                h = repo.cli("--no-gate").stdout
                self.assertIn(f"hand off (side or plain session): at an item boundary past baseline + {worker[0]:,} "
                              f"tokens, mid-item past {worker[1]:,} total, whichever comes first", h)
                self.assertIn(f"hand off (coordinator): at an item boundary past baseline + {coordinator[0]:,} "
                              f"tokens, mid-item past {coordinator[1]:,} total", h)
                self.assertIn("baseline not given", h)
            finally:
                repo.close()

    def test_the_deprecated_key_is_read_as_the_after_takeover_figure(self):
        """An existing config keeps its number; the report says how it is now read and how to rename it."""
        repo = Repo(dict(successor_at_context_tokens=200_000, successor_hard_ceiling_tokens=400_000))
        try:
            h = json.loads(repo.cli("--json", "--no-gate").stdout)["handoff"]
            self.assertEqual(h["limits"]["worker"]["after_takeover"], 200_000)
            self.assertEqual(h["limits"]["worker"]["after_takeover_key"], "successor_at_context_tokens")
            self.assertEqual(h["limits"]["coordinator"]["after_takeover"], 500_000)  # never falls back to worker keys
            self.assertTrue(any("is deprecated" in n and "successor_after_takeover_tokens" in n for n in h["notes"]))
            self.assertIn("! successor_at_context_tokens is deprecated", repo.cli("--no-gate").stdout)
        finally:
            repo.close()
        limits, notes = si.handoff_limits(dict(successor_at_context_tokens=200_000, successor_after_takeover_tokens=300_000))
        self.assertEqual(limits["worker"]["after_takeover"], 300_000)  # the new key wins
        self.assertTrue(any("ignored" in n for n in notes))
        self.assertEqual(si.handoff_limits({})[1], [])

    def test_the_hand_off_point_is_whichever_comes_first(self):
        """Rule 4: baseline + after-takeover figure, capped by the absolute hard ceiling."""
        worker = dict(after_takeover=250_000, hard_ceiling=650_000)
        p = si.handoff_point(worker, baseline=185_690)
        self.assertEqual((p["hand_off_at"], p["capped_by_ceiling"]), (435_690, False))
        p = si.handoff_point(worker, baseline=450_000)  # a heavy takeover never pushes past the ceiling
        self.assertEqual((p["hand_off_at"], p["capped_by_ceiling"]), (650_000, True))
        p = si.handoff_point(worker, baseline=185_690, context=300_000)
        self.assertEqual((p["work_since_baseline"], p["past_hand_off_point"], p["past_hard_ceiling"]),
                         (114_310, False, False))
        p = si.handoff_point(worker, baseline=185_690, context=435_690)
        self.assertEqual((p["past_hand_off_point"], p["past_hard_ceiling"]), (True, False))
        p = si.handoff_point(worker, context=660_000)  # no baseline: no point computed, never estimated
        self.assertEqual((p["hand_off_at"], p["past_hand_off_point"], p["past_hard_ceiling"]), (None, None, True))
        coordinator = dict(after_takeover=500_000, hard_ceiling=850_000)
        self.assertEqual(si.handoff_point(coordinator, baseline=208_249)["hand_off_at"], 708_249)
        self.assertEqual(si.handoff_point(coordinator, baseline=400_000)["hand_off_at"], 850_000)

    def test_break_even_is_takeover_over_the_per_reply_saving(self):
        """Advice only: a fresh session pays back its takeover after takeover / (context - takeover)
        replies; the takeover is this session's own baseline, never a guess."""
        b = si.break_even(baseline=173_697, context=334_053)
        self.assertEqual(b["replies_to_pay_back"], 1.1)
        b = si.break_even(baseline=200_000, context=250_000, replies_left=3)
        self.assertEqual((b["replies_to_pay_back"], b["saving_with_replies_left"]), (4.0, -50_000))
        b = si.break_even(baseline=200_000, context=250_000, replies_left=5)
        self.assertEqual(b["saving_with_replies_left"], 50_000)
        for kw in (dict(context=300_000), dict(baseline=200_000), dict(baseline=200_000, context=180_000)):
            self.assertIsNone(si.break_even(**kw)["replies_to_pay_back"], kw)

    def test_the_cli_reports_break_even_as_advice(self):
        repo = Repo()
        try:
            h = repo.cli("--no-gate", "--takeover-baseline", "200000", "--context", "250000",
                         "--replies-left", "3").stdout
            self.assertIn("starting fresh pays back after about 4 replies. Advice only: the hand-off "
                          "points decide", h)
            self.assertIn("cached re-reads may count for less against usage limits (not measured)", h)
            self.assertIn("with about 3 replies left: starting fresh costs about 50,000 more tokens", h)
            h = repo.cli("--no-gate", "--takeover-baseline", "200000", "--context", "190000").stdout
            self.assertIn("break-even: none yet", h)
            h = repo.cli("--no-gate", "--context", "250000").stdout
            self.assertNotIn("break-even", h)  # no baseline: nothing estimated
            r = json.loads(repo.cli("--json", "--no-gate", "--takeover-baseline", "200000", "--context",
                                    "300000").stdout)["handoff"]
            self.assertEqual(r["break_even"]["replies_to_pay_back"], 2.0)
            self.assertEqual(repo.cli("--no-gate", "--replies-left", "-1").returncode, 2)
        finally:
            repo.close()

    def test_the_cli_computes_this_sessions_point(self):
        repo = Repo()
        try:
            h = repo.cli("--no-gate", "--takeover-baseline", "171520", "--context", "200000").stdout
            self.assertIn("this session (worker): baseline 171,520; hand off at an item boundary past 421,520 "
                          "(baseline + 250,000), mid-item past 650,000", h)
            self.assertIn("context now: 200,000 total, 28,480 since baseline; below the hand-off point", h)
            h = repo.cli("--no-gate", "--coordinator", "--takeover-baseline", "400000", "--context", "860000").stdout
            self.assertIn("this session (coordinator): baseline 400,000; hand off mid-item at 850,000", h)
            self.assertIn("PAST THE HARD CEILING", h)
            r = json.loads(repo.cli("--json", "--no-gate", "--takeover-baseline", "100000").stdout)["handoff"]
            self.assertEqual((r["role"], r["this_session"]["hand_off_at"]), ("worker", 350_000))
            bad = repo.cli("--no-gate", "--context", "-5")
            self.assertEqual(bad.returncode, 2)
        finally:
            repo.close()

    def test_a_valid_extra_gate_check_runs(self):
        repo = Repo(dict(extra_gate_checks=[{"name": "v", "command": ["echo", "v=1"], "value_regex": r"v=(\d)",
                                             "pass_value": 1}]))
        try:
            p = repo.cli("--json")
            self.assertEqual(p.returncode, 0, p.stderr)
            check = json.loads(p.stdout)["gate"]["checks"][0]
            self.assertEqual((check["value"], check["passed"]), ("1", True))
        finally:
            repo.close()


class ProcessMatchTests(unittest.TestCase):
    """Finding 4: a test run started through an interpreter or launcher is still a test run."""

    EXECS = set(si.DEFAULT_EXECS)

    def match(self, cmd, scripts=()):
        return si.process_match(cmd, self.EXECS, list(scripts))

    def test_launched_runs_are_found(self):
        cases = {
            "/opt/homebrew/bin/python3 -m pytest tests": "pytest",
            "python3 -m unittest discover -s scripts -p test_*.py": "unittest",
            "/Library/Frameworks/Python.framework/Versions/3.14/Resources/Python.app/Contents/MacOS/Python -m unittest": "unittest",
            "npx jest --watch": "jest",
            "uv run pytest -x": "pytest",
            "poetry run pytest": "pytest",
            "node node_modules/.bin/vitest run": "vitest",
            "env CI=1 pytest": "pytest",
            "python3 /usr/local/bin/pytest -q": "pytest",
            "node /p/node_modules/vitest/vitest.mjs run": "vitest",
            "node /p/node_modules/jest/bin/jest.js --ci": "jest",
            # an option's value before the program (review finding 4, rechecked 11/23/2026)
            "python3 -W ignore -m pytest": "pytest",
            "python3 -X dev -m unittest": "unittest",
            "uv run --with coverage pytest": "pytest",
            "node --require ts-node/register /p/node_modules/jest/bin/jest.js": "jest",
            "npx --yes jest": "jest",
        }
        for cmd, expected in cases.items():
            with self.subTest(cmd):
                self.assertEqual(self.match(cmd), expected)

    def test_direct_runs_still_found(self):
        self.assertEqual(self.match("/Applications/Xcode.app/Contents/Developer/usr/bin/xcodebuild test"), "xcodebuild")
        self.assertEqual(self.match("cargo test"), "cargo")

    def test_arguments_are_not_programs(self):
        for cmd in ("grep pytest notes.md", "vim pytest.ini", "python3 analyze.py --runner pytest",
                    "python3 -c print(1)", "less jest.config.js", "node server.js", "python3 build.py",
                    "npx some-tool jest", "node --inspect server.js", "python3 -u analyze.py pytest"):
            with self.subTest(cmd):
                self.assertIsNone(self.match(cmd))

    def test_configured_scripts_match_by_substring(self):
        self.assertEqual(self.match("python3 tools/run_suite.py --all", scripts=["run_suite.py"]), "run_suite.py")


class BranchTests(unittest.TestCase):
    """Only a measured 0 makes a branch a leftover (they are offered for deletion)."""

    def test_split_branches_never_treats_unknown_as_merged(self):
        bs = [{"branch": "a", "ahead_of_main": 0}, {"branch": "b", "ahead_of_main": 2},
              {"branch": "c", "ahead_of_main": None}]
        open_, left = si.split_branches(bs)
        self.assertEqual([b["branch"] for b in open_], ["b", "c"])
        self.assertEqual([b["branch"] for b in left], ["a"])

    def test_count_of_a_missing_ref_is_unknown_not_zero(self):
        repo = Repo()
        try:
            self.assertIsNone(repo.git().count("main..no-such-branch"))
            self.assertEqual(repo.git().count("main..main"), 0)
        finally:
            repo.close()

    def test_git_section_on_a_real_repo(self):
        repo = Repo({"remote": "nowhere"})
        try:
            sh(repo.root, "branch", "merged")
            sh(repo.root, "checkout", "-q", "-b", "work")
            repo.write("w.txt")
            sh(repo.root, "add", "w.txt")
            sh(repo.root, "commit", "-q", "-m", "work")
            sh(repo.root, "checkout", "-q", "main")
            repo.write("dirty.txt")
            g = si.git_section(repo.git())
            by = {b["branch"]: b for b in g["branches"]}
            self.assertEqual(by["merged"]["ahead_of_main"], 0)
            self.assertEqual(by["work"]["ahead_of_main"], 1)
            self.assertIsNotNone(g["server_error"])  # no such remote: server state is UNKNOWN, not "absent"
            self.assertIsNone(by["work"]["on_server"])
            self.assertEqual([f["path"] for f in g["main_uncommitted"]], ["dirty.txt"])
        finally:
            repo.close()

    def test_porcelain_reports_a_rename_by_its_new_name(self):
        repo = Repo()
        try:
            sh(repo.root, "mv", "README", "README.md")
            files, err = repo.git().porcelain(repo.root)
            self.assertIsNone(err)
            self.assertEqual([f["path"] for f in files], ["README.md"])
        finally:
            repo.close()


class BaselineTests(unittest.TestCase):
    """The ledger diff baseline: the earliest backup made today, else the newest earlier one, said so."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def bak(self, name, days_ago=0, minutes=0):
        p = self.dir / name
        p.write_text("x")
        t = (dt.datetime.combine(si.TODAY, dt.time(9)) - dt.timedelta(days=days_ago) + dt.timedelta(minutes=minutes)).timestamp()
        os.utime(p, (t, t))
        return p

    def test_earliest_of_today(self):
        self.bak("L.md.bak-old", days_ago=3)
        self.bak("L.md.bak-a", minutes=10)
        self.bak("L.md.bak-b", minutes=60)
        base, why = si.baseline_for(self.dir, "L.md", "today")
        self.assertEqual((base.name, why), ("L.md.bak-a", "earliest backup made today"))

    def test_no_backup_today_uses_newest_earlier_and_says_so(self):
        self.bak("L.md.bak-1", days_ago=5)
        self.bak("L.md.bak-2", days_ago=2)
        base, why = si.baseline_for(self.dir, "L.md", "today")
        self.assertEqual(base.name, "L.md.bak-2")
        self.assertIn("no backup today", why)

    def test_a_name_dated_today_counts_even_with_an_old_file_time(self):
        self.bak(f"L.md.bak-{si.TODAY:%Y-%m-%d}-edit", days_ago=4)
        self.bak("L.md.bak-older", days_ago=6)
        base, why = si.baseline_for(self.dir, "L.md", "today")
        self.assertEqual(why, "earliest backup made today")

    def test_newest_mode_and_no_backups(self):
        self.assertEqual(si.baseline_for(self.dir, "L.md", "today"), (None, "no backups exist"))
        self.bak("L.md.bak-a", minutes=10)
        self.bak("L.md.bak-b", minutes=60)
        self.assertEqual(si.baseline_for(self.dir, "L.md", "newest")[0].name, "L.md.bak-b")


class StatusItemTests(unittest.TestCase):
    """Next-owner parsing in a review status file."""

    def test_owner_from_body_and_heading(self):
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "STATUS.md"
            f.write_text("\n".join([
                "# Status", "## Live items",
                "### A1 · fix the thing", "- **Next owner:** Claude, then Sam (11/02/2026)",
                "### A2 · next owner: Sam; review", "- **Next owner:** Claude",
                "### ✅ A3 · done", "- **Next owner:** Claude",
                "## Closed", "### A4", "- **Next owner:** Claude",
            ]))
            cfg = Path(d) / "c.json"
            cfg.write_text(json.dumps({"git_root": d, "agent_name": "Claude", "human_name": "Sam",
                                       "reviews": {"status_file": str(f)}}))
            res = si.status_items(si.Config(cfg))
        by = {i["item"]: i for i in res["items"]}
        self.assertEqual(set(by), {"A1", "A2"})  # closed heading and other sections left out
        self.assertEqual(by["A1"]["owner"], "Claude")
        self.assertEqual(by["A1"]["last_date"], "2026-11-02")
        self.assertEqual(by["A2"]["owner"], "Sam")  # the heading wins
        self.assertTrue(by["A2"]["owners_disagree"])


class ExampleConfigDefaultsTests(unittest.TestCase):
    """Review finding 8 (11/12/2026): copying the example must not turn off the script's defaults."""

    def test_example_lists_match_the_defaults(self):
        ex = json.loads(EXAMPLE.read_text())
        self.assertEqual(ex["processes"]["execs"], si.DEFAULT_EXECS)
        self.assertEqual(ex["area_depth2"], si.DEFAULT_AREA_DEPTH2)
        self.assertEqual(ex["untracked_noise_regex"], si.DEFAULT_NOISE)
        for key, default, *_ in si.HANDOFF_KEYS:
            self.assertEqual(ex[key], default, key)
        self.assertNotIn("successor_at_context_tokens", ex)  # the deprecated key is not shown to new users


class MentionTests(unittest.TestCase):
    """Review finding 9: a coverage hint counts whole-word mentions only."""

    def test_whole_words_only(self):
        self.assertFalse(si.mentions("ui", "Build the guide"))
        self.assertFalse(si.mentions("fix", "see branch fix-login"))
        self.assertFalse(si.mentions("a585-r7", "worktree a585-r7-6l-8b9f53"))
        self.assertTrue(si.mentions("ui", "Rework the UI and ui tests"))
        self.assertTrue(si.mentions("fix", "branch `fix`, then land"))
        self.assertTrue(si.mentions("a585-r7-6l-8b9f53", ".claude/worktrees/a585-r7-6l-8b9f53/"))
        self.assertTrue(si.mentions("claude/feature-x", "pushed claude/feature-x."))


class LedgerRowsTests(unittest.TestCase):
    """Review finding 10: a table's header row is not a ledger row."""

    def rows(self, text):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "L.md"
            p.write_text(text)
            return si.rows(p)

    def test_header_rows_are_skipped(self):
        res = self.rows("| ID | Title |\n|---|---|\n| A1 | one @status:open |\n\n"
                        "| ID | Title |\n|:--|--:|\n| B1 | two |\n")
        self.assertEqual(list(res), ["A1", "B1"])
        self.assertEqual(res["A1"]["status"], "open")

    def test_adding_a_table_does_not_rename_later_rows(self):
        before = self.rows("| ID | T |\n|---|---|\n| A1 | x |\n")
        after = self.rows("| ID | T |\n|---|---|\n| Z9 | new |\n\n| ID | T |\n|---|---|\n| A1 | x |\n")
        self.assertEqual(before["A1"], after["A1"])
        self.assertNotIn("ID", after)

    def test_a_row_without_a_header_still_counts(self):
        self.assertEqual(list(self.rows("| A1 | lone row |\n")), ["A1"])


if __name__ == "__main__":
    unittest.main()
