"""sweep-review-gate.py: gh is faked; git and the installer run for real against a local bare repo."""
from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("sweep_review_gate", HERE / "sweep-review-gate.py")
sweep = importlib.util.module_from_spec(spec)
spec.loader.exec_module(sweep)

REPO = "my-org/my-app"
BRANCH = "chore/review-gate-9.9.9"
REAL_RUN = sweep.run


def git(*args, cwd):
    return subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True).stdout


class Sweep(unittest.TestCase):
    def setUp(self):
        tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, tmp, True)
        env = {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.com", "GIT_COMMITTER_NAME": "t",
               "GIT_COMMITTER_EMAIL": "t@example.com", "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_SYSTEM": os.devnull}
        patcher = mock.patch.dict(os.environ, env)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.origin, seed = tmp / "origin.git", tmp / "seed"
        git("init", "--bare", "-b", "main", str(self.origin), cwd=tmp)
        git("init", "-b", "main", str(seed), cwd=tmp)
        skill = seed / ".claude" / "skills" / "review-gate"
        skill.mkdir(parents=True)
        (skill / "SKILL.md").write_text("---\nversion: 0.0.1\n---\n")
        (skill / "gone-upstream.txt").write_text("old\n")
        (seed / ".gitignore").write_text(".claude/\n")
        git("add", "-A", "-f", cwd=seed)
        git("commit", "-m", "seed", cwd=seed)
        git("push", str(self.origin), "main", cwd=seed)
        self.open, self.files, self.closed, self.refs, self.created = [], [], [], [], []
        self.problems = {"main": ["FAIL behind"]}
        self.gitlink = None
        self.skill = {"SKILL.md": "x"}
        for target, name, value in (
                (sweep, "run", self.fake_run),
                (sweep.vendored, "_tree", lambda *a: [{"path": ".github/workflows/review-gate.yml"}]),
                (sweep.vendored, "head_ids", lambda *a: (self.skill, {}, self.gitlink)),
                (sweep.vendored, "check_head", lambda repo, sha: self.problems.get(sha, []))):
            p = mock.patch.object(target, name, value)
            p.start()
            self.addCleanup(p.stop)
        self.want = sweep.vendored.dir_digest(sweep.SKILL_ROOT)

    def fake_run(self, args, cwd=None):
        if args[0] != "gh":
            return REAL_RUN(args, cwd)
        if args[1:3] == ["repo", "clone"]:
            return REAL_RUN(["git", "clone", *args[6:], self.origin.as_uri(), args[4]])
        path = args[2]
        if path == f"repos/{REPO}":
            return json.dumps({"default_branch": "main"})
        if "state=open" in path:
            items = [{"ref": "feat/x", "title": "feat: x", **pr} for pr in self.open]
        elif "/files" in path:
            items = self.files
        elif "state=closed" in path:
            items = self.closed
        elif "matching-refs" in path:
            items = self.refs
        elif path == f"repos/{REPO}/pulls":
            self.created.append(args)
            return "https://example.com/pull/1\n"
        else:
            raise AssertionError(args)
        return "".join(json.dumps(i) + "\n" for i in items)

    def run_sweep(self, apply=True):
        return sweep.sweep(REPO, "9.9.9", self.want, apply)

    def branches(self):
        return git("branch", "--format=%(refname:short)", cwd=self.origin).split()

    def test_apply_pushes_the_published_skill_and_opens_a_ready_pr(self):
        self.assertEqual(self.run_sweep(), ("opened", "https://example.com/pull/1"))
        tracked = git("ls-tree", "-r", "--name-only", BRANCH, cwd=self.origin).splitlines()
        self.assertIn(".claude/skills/review-gate/scripts/install-workflow.py", tracked)  # ignored, still added
        self.assertNotIn(".claude/skills/review-gate/gone-upstream.txt", tracked)
        self.assertIn(".github/workflows/review-gate.yml", tracked)
        self.assertIn(f"base=main", self.created[0])
        self.assertNotIn("draft=true", self.created[0])

    def test_dry_run_pushes_and_opens_nothing(self):
        self.assertEqual(self.run_sweep(apply=False)[0], "would-open")
        self.assertEqual((self.branches(), self.created), (["main"], []))

    def test_current_repo_is_left_alone(self):
        self.problems = {}
        self.assertEqual(self.run_sweep()[0], "current")
        self.assertEqual(self.created, [])

    def test_open_pr_touching_the_skill_is_not_duplicated(self):
        self.open = [{"number": 7, "head": REPO, "sha": "pr7"}]
        self.files = [".claude/skills/review-gate/SKILL.md"]
        self.assertEqual(self.run_sweep()[0], "open-pr")
        self.problems["pr7"] = ["FAIL old release"]
        self.assertEqual(self.run_sweep()[0], "manual")
        self.assertEqual((self.branches(), self.created), (["main"], []))

    def test_open_vendor_pr_is_matched_by_branch_or_title(self):
        for pr in ({"ref": "chore/review-gate-9-9-9"}, {"title": "chore(review-gate): update vendored skill to 9.9.9"}):
            self.open = [{"number": 7, "head": REPO, "sha": "pr7", **pr}]
            self.assertEqual(self.run_sweep()[0], "open-pr", pr)
        self.assertEqual((self.branches(), self.created), (["main"], []))

    def test_a_pr_opened_or_merged_while_the_sweep_works_stops_the_push(self):
        for now, status in (({"open": [{"number": 7, "head": REPO, "sha": "pr7", "ref": "chore/review-gate-x"}]},
                             "open-pr"), ({"problems": {}}, "current")):
            self.open, self.problems = [], {"main": ["FAIL behind"]}

            def during_install(args, cwd=None):
                if "--print-written" in args:
                    vars(self).update(now)
                return self.fake_run(args, cwd)

            with mock.patch.object(sweep, "run", during_install):
                self.assertEqual(self.run_sweep()[0], status)
            self.assertEqual((self.branches(), self.created), (["main"], []))

    def test_rerun_after_the_owner_merged_their_own_pr_does_nothing(self):
        self.assertEqual(self.run_sweep(apply=False)[0], "would-open")
        self.problems, self.closed = {}, [3]  # merged from the same branch name: closed, and main is current
        self.assertEqual(self.run_sweep()[0], "current")
        self.assertEqual((self.branches(), self.created), (["main"], []))

    def test_fork_pr_and_unrelated_pr_do_not_count(self):
        self.open, self.files = [{"number": 7, "head": "someone/my-app", "sha": "x"}], [".claude/skills/review-gate/SKILL.md"]
        self.assertEqual(self.run_sweep(apply=False)[0], "would-open")
        self.open, self.files = [{"number": 8, "head": REPO, "sha": "y"}], ["README.md"]
        self.assertEqual(self.run_sweep(apply=False)[0], "would-open")

    def test_closed_pr_submodule_and_stale_branch_need_a_person(self):
        self.closed = [3]
        self.assertEqual(self.run_sweep()[0], "manual")
        self.closed, self.refs = [], [{"ref": f"refs/heads/{BRANCH}", "sha": "abc"}]
        self.problems["abc"] = ["FAIL still behind"]
        self.assertEqual(self.run_sweep()[0], "manual")
        self.refs, self.gitlink = [], ".claude/skills@abc"
        self.assertEqual(self.run_sweep()[0], "manual")
        self.assertEqual((self.branches(), self.created), (["main"], []))

    def test_rerun_opens_the_pr_for_an_already_pushed_current_branch(self):
        self.refs = [{"ref": f"refs/heads/{BRANCH}", "sha": "abc"}]
        self.assertEqual(self.run_sweep()[0], "opened")
        self.assertEqual(self.branches(), ["main"])  # nothing pushed again

    def test_existing_remote_branch_is_never_overwritten(self):
        theirs = git("commit-tree", "main^{tree}", "-p", "main", "-m", "someone else's work", cwd=self.origin).strip()
        git("branch", BRANCH, theirs, cwd=self.origin)
        before = git("rev-parse", BRANCH, cwd=self.origin)
        with self.assertRaises(sweep.Failed):
            self.run_sweep()  # the ref listing lags: the push itself must refuse
        self.assertEqual((git("rev-parse", BRANCH, cwd=self.origin), self.created), (before, []))

    def test_no_pr_when_the_result_does_not_match_upstream(self):
        self.want = "sha256:" + "0" * 64
        with self.assertRaises(sweep.Failed):
            self.run_sweep()
        self.assertEqual((self.branches(), self.created), (["main"], []))

    def test_not_vendored_is_reported_not_installed(self):
        self.skill = None
        self.assertEqual(self.run_sweep()[0], "not-vendored")

    def test_main_refuses_a_checkout_that_is_not_published(self):
        with mock.patch.object(sweep.vendored, "read_upstream", lambda: ("9.9.9", "sha256:" + "0" * 64)), \
                contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(sweep.main([REPO, "--apply"]), 2)


if __name__ == "__main__":
    unittest.main()
