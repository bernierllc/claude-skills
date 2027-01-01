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
REAL_CHECK_HEAD, REAL_HEAD_IDS = sweep.vendored.check_head, sweep.vendored.head_ids


def git(*args, cwd):
    return subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True).stdout


class Sweep(unittest.TestCase):
    def setUp(self):
        tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, tmp, True)
        env = {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.com", "GIT_COMMITTER_NAME": "t",
               "GIT_COMMITTER_EMAIL": "t@example.com", "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_SYSTEM": os.devnull, "GITHUB_ACTIONS": ""}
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
        self.problems = {"main": ["FAIL behind"], "staging": ["FAIL behind"]}
        self.private, self.staging, self.repos = True, False, []
        self.gitlink, self.pr_fails = None, False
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
        """gh answers in the API's own shape, filtered by the script's real --jq expression."""
        if args[0] != "gh":
            return REAL_RUN(args, cwd)
        if args[1:3] == ["repo", "clone"]:
            return REAL_RUN(["git", "clone", *args[6:], self.origin.as_uri(), args[4]])
        path = args[2]
        if path.lower() == f"repos/{REPO}":
            return json.dumps({"full_name": REPO, "default_branch": "main", "private": self.private})
        if path.startswith("orgs/"):
            data = self.repos
        elif "state=open" in path:
            data = [{"number": p["number"], "title": p.get("title", "feat: x"),
                     "base": {"ref": p.get("base", "main")},
                     "head": {"ref": p.get("ref", "feat/x"), "sha": p["sha"], "repo": {"full_name": p["head"]}}}
                    for p in self.open]
        elif "/files" in path:
            data = [{"filename": f} for f in self.files]
        elif "state=closed" in path:
            data = [{"number": n} for n in self.closed]
        elif path.endswith("matching-refs/heads/staging"):
            data = [{"ref": "refs/heads/staging"}] if self.staging else []
        elif "/compare/" in path:
            data = {"ahead_by": int(git("rev-list", "--count", path.split("/compare/")[1].replace("...", ".."),
                                        cwd=self.origin))}
        elif "matching-refs" in path:
            data = [{"ref": r} for r in self.refs]
        elif path == f"repos/{REPO}/pulls":
            if self.pr_fails:
                raise sweep.Failed("gh api: API rate limit exceeded")
            self.created.append(args)
            data = {"html_url": "https://example.com/pull/1"}
        else:
            raise AssertionError(args)
        return subprocess.run(["jq", "-rc", args[args.index("--jq") + 1]], input=json.dumps(data), check=True,
                              capture_output=True, text=True).stdout

    def run_sweep(self, apply=True, repo=REPO):
        return sweep.sweep(repo, "9.9.9", self.want, apply, set())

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
        self.closed, self.gitlink = [], ".claude/skills@abc"
        self.assertEqual(self.run_sweep()[0], "manual")
        self.assertEqual((self.branches(), self.created), (["main"], []))

    def test_a_rerun_opens_the_pr_for_the_branch_it_already_pushed(self):
        self.pr_fails = True
        with self.assertRaises(sweep.Failed):
            self.run_sweep()
        tip = git("rev-parse", BRANCH, cwd=self.origin)
        self.pr_fails, self.refs = False, [f"refs/heads/{BRANCH}"]
        self.assertEqual(self.run_sweep(apply=False)[0], "would-open")
        self.assertEqual(self.created, [])
        self.assertEqual(self.run_sweep()[0], "opened")
        self.assertEqual((git("rev-parse", BRANCH, cwd=self.origin), len(self.created)), (tip, 1))

    def test_a_release_branch_with_other_content_gets_no_pr(self):
        self.refs = [f"refs/heads/{BRANCH}"]
        theirs = git("commit-tree", "main^{tree}", "-p", "main", "-m", "someone else's work", cwd=self.origin).strip()
        git("branch", BRANCH, theirs, cwd=self.origin)
        self.assertEqual(self.run_sweep()[0], "manual")  # one commit, wrong content
        more = git("commit-tree", "main^{tree}", "-p", theirs, "-m", "more", cwd=self.origin).strip()
        git("branch", "-f", BRANCH, more, cwd=self.origin)
        self.assertEqual(self.run_sweep()[0], "manual")  # two commits
        git("branch", "-D", BRANCH, cwd=self.origin)
        self.refs, self.pr_fails = [], True
        with self.assertRaises(sweep.Failed):
            self.run_sweep()  # leaves a faithful re-vendor of the old main on the branch
        old = git("rev-parse", "main", cwd=self.origin).strip()
        blob = git("rev-parse", "main:.gitignore", cwd=self.origin).strip()
        tree = subprocess.run(["git", "mktree"], cwd=self.origin, check=True, capture_output=True, text=True,
                              input=git("ls-tree", "main", cwd=self.origin) + f"100644 blob {blob}\tbase-work.txt\n")
        new = git("commit-tree", tree.stdout.strip(), "-p", old, "-m", "base work", cwd=self.origin).strip()
        git("branch", "-f", "main", new, cwd=self.origin)
        merge = git("commit-tree", f"{BRANCH}^{{tree}}", "-p", old, "-p", new, "-m", "merge", cwd=self.origin).strip()
        git("branch", "-f", BRANCH, merge, cwd=self.origin)
        self.refs, self.pr_fails = [f"refs/heads/{BRANCH}"], False
        self.assertEqual(self.run_sweep()[0], "manual")  # a merge tip whose diff would delete base-work.txt
        self.assertEqual(self.created, [])

    def test_a_vendor_pr_into_another_branch_does_not_cover_staging(self):
        git("branch", "staging", "main", cwd=self.origin)
        self.staging = True
        self.open = [{"number": 7, "head": REPO, "sha": "pr7", "ref": "chore/review-gate-x", "base": "main"}]
        self.assertEqual(self.run_sweep()[0], "opened")
        self.assertIn("base=staging", self.created[0])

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


    def test_staging_is_checked_and_targeted_and_its_promotion_pr_is_ignored(self):
        git("branch", "staging", "main", cwd=self.origin)
        self.staging, self.files = True, [".claude/skills/review-gate/SKILL.md"]
        self.open = [{"number": 5, "head": REPO, "sha": "staging", "ref": "staging"}]
        self.assertEqual(self.run_sweep()[0], "opened")
        self.assertIn("base=staging", self.created[0])

    def test_repo_name_case_does_not_hide_an_open_pr(self):
        self.open = [{"number": 7, "head": REPO, "sha": "pr7", "ref": "chore/review-gate-x"}]
        self.assertEqual(self.run_sweep(repo=REPO.upper())[0], "open-pr")

    def test_discover_skips_archived_and_forks(self):
        self.repos = [{"full_name": f"my-org/{n}", "archived": n == "old", "fork": n == "copy"}
                      for n in ("b", "old", "copy", "a")]
        self.assertEqual(sweep.discover("my-org"), ["my-org/a", "my-org/b"])

    def test_unreadable_head_or_upstream_is_unverified(self):
        def rate_limited(*a, **k):
            raise sweep.vendored.Unverified("API rate limit exceeded")

        with mock.patch.object(sweep.vendored, "check_head", REAL_CHECK_HEAD), \
                mock.patch.object(sweep.vendored, "head_ids", REAL_HEAD_IDS), \
                mock.patch.object(sweep.vendored, "_gh_get", rate_limited):
            with mock.patch.object(sweep.vendored, "read_upstream", lambda: ("9.9.9", self.want)):
                self.assertEqual(sweep.handled(REPO, "main")[0], "unverified")
            with mock.patch.object(sweep.vendored, "read_upstream", rate_limited):
                self.assertEqual(sweep.handled(REPO, "main")[0], "unverified")
        self.open = [{"number": 7, "head": REPO, "sha": "pr7", "ref": "chore/review-gate-x"}]
        self.problems["pr7"] = ["UNVERIFIED head: API rate limit exceeded"]
        self.assertEqual(self.run_sweep()[0], "unverified")
        self.assertEqual((self.branches(), self.created), (["main"], []))

    def main_over(self, outcomes, **env):
        """main() over repos whose sweep() returns, or raises, the given outcome."""
        def fake_sweep(repo, version, want, apply, public):
            outcome, is_public = outcomes[repo]
            if is_public:
                public.add(repo)
            if isinstance(outcome, Exception):
                raise outcome
            return outcome

        out = io.StringIO()
        with mock.patch.object(sweep, "sweep", fake_sweep), mock.patch.dict(os.environ, env), \
                mock.patch.object(sweep.vendored, "read_upstream", lambda: ("9.9.9", self.want)), \
                contextlib.redirect_stdout(out):
            return sweep.main(list(outcomes)), out.getvalue()

    def test_main_reports_every_repo_and_exits_nonzero(self):
        fine = (("current", ""), False)
        self.assertEqual(self.main_over({"o/a": fine, "o/b": (None, False)})[0], 0)
        for bad in (("manual", "x"), ("unverified", "x"), KeyError("k"), OSError("o"),
                    json.JSONDecodeError("j", "", 0), subprocess.CalledProcessError(1, "git"),
                    sweep.vendored.Unverified("u")):
            code, out = self.main_over({"o/a": (bad, False), "o/z": fine})
            self.assertEqual(code, 1, bad)
            self.assertIn("o/z", out)

    def test_undecodable_or_mistyped_data_in_one_repo_reports_the_type_and_goes_on(self):
        for bad in (UnicodeDecodeError("utf-8", b"\xff", 0, 1, "private-bytes"), TypeError("private-value")):
            code, out = self.main_over({"o/a": (bad, False), "o/z": (("current", ""), False)})
            self.assertEqual(code, 1)
            self.assertIn(f"o/a {type(bad).__name__}\n", out)
            self.assertNotIn("private", out)
            self.assertIn("o/z", out)

    def test_actions_log_names_only_confirmed_public_repos(self):
        code, out = self.main_over({"o/secret": (("opened", "https://x/secret/pull/1"), False),
                                    "o/hidden": (OSError("o/hidden broke"), False),
                                    "o/open": (("current", ""), True)}, GITHUB_ACTIONS="true")
        self.assertEqual(code, 1)
        self.assertNotIn("secret", out)
        self.assertNotIn("hidden", out)
        self.assertIn("o/open", out)
        self.assertIn("1 current, 1 error, 1 opened", out)


if __name__ == "__main__":
    unittest.main()
