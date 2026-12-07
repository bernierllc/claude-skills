"""install-workflow.py refusals and writes, and the hooks.json pre-commit command in real git repos."""
from __future__ import annotations

import json
import os
import stat
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, os.path.dirname(__file__))
from helpers import CHECK, GIT_ENV, SKILL, Repo, plan  # noqa: E402

GOOD = {"plans/a.md": plan(), "plans/ROADMAP.md": "- [a](a.md)\n"}
MARKER = ".claude/skills/plan-labels/enforce"
HOOK = next(h for h in json.loads((SKILL / "hooks.json").read_text())["git"] if h["hook_name"] == "pre-commit")


class Base(unittest.TestCase):
    def repo(self, files=None) -> Repo:
        r = Repo(files)
        self.addCleanup(r.close)
        return r


class Install(Base):
    def test_installs_skill_and_workflow_with_default_branch(self):
        r = self.repo(GOOD)
        p = r.install()
        self.assertEqual(p.returncode, 0, p.stderr)
        vendored = r.dir / ".claude/skills/plan-labels"
        self.assertTrue((vendored / "scripts/check-plan-labels.py").is_file())
        self.assertTrue((vendored / "SKILL.md").is_file())
        self.assertFalse((vendored / "tests").exists())
        wf = (r.dir / ".github/workflows/plan-labels.yml").read_text()
        self.assertIn("branches: [main]", wf)  # no origin/HEAD: falls back to main, with a note
        self.assertNotIn("__DEFAULT_BRANCH__", wf)
        self.assertIn("origin/HEAD is not set", p.stdout)
        self.assertEqual(r.check().returncode, 0)

    def test_default_branch_from_origin_head(self):
        r = self.repo(GOOD)
        r.git("update-ref", "refs/remotes/origin/trunk", "HEAD")
        r.git("symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/trunk")
        self.assertEqual(r.install().returncode, 0)
        self.assertIn("branches: [trunk]", (r.dir / ".github/workflows/plan-labels.yml").read_text())

    def test_rerun_keeps_existing_and_force_replaces(self):
        r = self.repo(GOOD)
        r.install()
        checker = r.dir / ".claude/skills/plan-labels/scripts/check-plan-labels.py"
        checker.write_text("# edited\n")
        p = r.install()
        self.assertIn("already exists", p.stdout)
        self.assertIn("unchanged", p.stdout)
        self.assertEqual(checker.read_text(), "# edited\n")
        self.assertEqual(r.install("--force").returncode, 0)
        self.assertEqual(checker.read_bytes(), (SKILL / "scripts/check-plan-labels.py").read_bytes())
        self.assertFalse((r.dir / ".claude/skills/.plan-labels.old").exists())

    def test_rerun_from_the_vendored_copy_writes_the_workflow(self):
        import subprocess
        r = self.repo(GOOD)
        self.assertEqual(r.install().returncode, 0)
        vendored = r.dir / ".claude/skills/plan-labels/scripts/install-workflow.py"
        for args in ([], ["--force"]):
            with self.subTest(args=args):
                (r.dir / ".github/workflows/plan-labels.yml").unlink()
                p = subprocess.run([sys.executable, "-B", str(vendored), *args], cwd=r.dir, capture_output=True,
                                   text=True, env=GIT_ENV)
                self.assertEqual(p.returncode, 0, p.stderr)
                self.assertIn("in place", p.stdout)
                self.assertTrue((r.dir / ".github/workflows/plan-labels.yml").is_file())
                self.assertTrue((r.dir / ".claude/skills/plan-labels/SKILL.md").is_file())

    def test_refuses_non_scan_root_plans_dir(self):
        r = self.repo({"planning/x.md": "# a plan\n"})
        p = r.install()
        self.assertEqual(p.returncode, 1)
        self.assertIn("planning/", p.stderr)
        self.assertFalse((r.dir / ".github").exists())
        self.assertFalse((r.dir / ".claude").exists())

    def test_plan_named_dir_without_markdown_is_fine(self):
        self.assertEqual(self.repo({"planner/x.py": "x = 1\n"}).install().returncode, 0)

    def test_refuses_gitignored_plans_dir(self):
        r = self.repo({".gitignore": "/plans/\n"})
        r.write(GOOD)
        p = r.install()
        self.assertEqual(p.returncode, 1)
        self.assertIn("ignored by git", p.stderr)
        self.assertFalse((r.dir / ".claude").exists())

    def test_refuses_symlinked_destination(self):
        r = self.repo(GOOD)
        outside = Path(tempfile.mkdtemp())
        self.addCleanup(lambda: __import__("shutil").rmtree(outside, ignore_errors=True))
        os.symlink(outside, r.dir / ".claude")
        p = r.install()
        self.assertEqual(p.returncode, 1)
        self.assertIn("symlink", p.stderr)
        self.assertEqual(list(outside.iterdir()), [])
        self.assertFalse((r.dir / ".github").exists())

    def test_refuses_file_where_directory_goes(self):
        r = self.repo({**GOOD, ".github": "not a dir\n"})
        p = r.install()
        self.assertEqual(p.returncode, 1)
        self.assertIn("not a directory", p.stderr)
        self.assertFalse((r.dir / ".claude").exists())

    def test_refuses_file_where_skill_directory_goes(self):
        r = self.repo({**GOOD, ".claude/skills/plan-labels": "not a dir\n"})
        p = r.install("--force")
        self.assertEqual(p.returncode, 1)
        self.assertIn("not a directory", p.stderr)
        self.assertEqual((r.dir / ".claude/skills/plan-labels").read_text(), "not a dir\n")
        self.assertFalse((r.dir / ".github").exists())

    def test_bad_args_exit_2(self):
        self.assertEqual(self.repo().install("--bogus").returncode, 2)


class Hook(Base):
    """The pre-commit command from hooks.json, installed as .git/hooks/pre-commit."""

    def install_hook(self, r: Repo, trailer: str = "") -> None:
        hook = r.dir / ".git/hooks/pre-commit"
        hook.write_text(f"#!/bin/sh\n{HOOK['command']}\n{trailer}")
        hook.chmod(hook.stat().st_mode | stat.S_IEXEC)

    def tool_path(self, **extra: str) -> str:
        """A PATH of one temp dir holding git, python3, mkdir, rm and rmdir (what the hook needs) and nothing else, so no aec."""
        import shutil
        d = Path(tempfile.mkdtemp())
        self.addCleanup(lambda: shutil.rmtree(d, ignore_errors=True))
        for name, target in (("git", shutil.which("git")), ("python3", sys.executable), ("mkdir", shutil.which("mkdir")), ("rm", shutil.which("rm")), ("rmdir", shutil.which("rmdir"))):
            if name not in extra:  # an override is written as a file, never through a symlink to the real tool
                os.symlink(target, d / name)
        for name, body in extra.items():
            (d / name).write_text(body)
            (d / name).chmod(0o755)
        return str(d)

    def run_hook(self, r: Repo, path_env: str):
        """Run the hook command directly: git puts its own exec path first when it runs a hook, which would bypass a PATH shim."""
        import subprocess
        return subprocess.run(["/bin/sh", "-c", HOOK["command"]], cwd=r.dir, env={**GIT_ENV, "PATH": path_env},
                              capture_output=True, text=True, stdin=subprocess.DEVNULL)

    def commit(self, r: Repo, path_env: str | None = None):
        env = dict(GIT_ENV)
        if path_env is not None:
            env["PATH"] = path_env
        import subprocess
        return subprocess.run(["git", "commit", "-qm", "x"], cwd=r.dir, env=env, capture_output=True, text=True)

    def vendored_repo(self, enforce: bool = True) -> Repo:
        r = self.repo(GOOD)
        self.assertEqual(r.install().returncode, 0)
        if enforce:
            p = r.check("--enable")
            self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        else:
            (r.dir / MARKER).unlink(missing_ok=True)  # install-workflow.py copies a marker the source tree holds
        r.git("add", "-A")
        r.git("commit", "-qm", "vendor")
        return r

    def marker_only_repo(self) -> Repo:
        """Enforcement opted in, but no vendored checker: the hook must fall through to aec or fail."""
        r = self.repo({**GOOD, MARKER: "on\n"})
        return r

    def test_without_marker_reports_counts_and_commits(self):
        r = self.vendored_repo(enforce=False)
        self.install_hook(r)
        r.write({"plans/b.md": "# no frontmatter\n"})
        r.git("add", "-A")
        p = self.commit(r)
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertIn("plan-labels report:", p.stderr)
        self.assertIn("status: 1", p.stderr)
        self.assertIn("report only", p.stderr)
        self.assertIn("--enable", p.stderr)

    def test_unstaged_marker_deletion_still_enforces(self):
        r = self.vendored_repo()
        self.install_hook(r)
        r.write({"plans/b.md": "# no frontmatter\n"})
        r.git("add", "-A")
        (r.dir / MARKER).unlink()  # deleted in the working tree only: HEAD and the index still hold it
        p = self.commit(r)
        self.assertNotEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertIn("[status]", p.stderr)
        self.assertNotIn("report only", p.stderr)

    def test_with_marker_clean_commit_says_nothing_about_report_mode(self):
        r = self.vendored_repo()
        self.install_hook(r)
        r.write({"plans/b.md": plan(), "plans/ROADMAP.md": "- [a](a.md)\n- [b](b.md)\n"})
        r.git("add", "-A")
        p = self.commit(r)
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertNotIn("report only", p.stderr)

    def test_bad_plan_blocks_commit_even_with_a_later_true(self):
        r = self.vendored_repo()
        self.install_hook(r, trailer="true\n")
        r.write({"plans/b.md": "# no frontmatter\n"})
        r.git("add", "-A")
        p = self.commit(r)
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("[status]", p.stdout + p.stderr)

    def test_good_plan_commits(self):
        r = self.vendored_repo()
        self.install_hook(r)
        r.write({"plans/b.md": plan(), "plans/ROADMAP.md": "- [a](a.md)\n- [b](b.md)\n"})
        r.git("add", "-A")
        p = self.commit(r)
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)

    def test_unstaged_checker_edit_cannot_change_the_result(self):
        r = self.vendored_repo()
        self.install_hook(r)
        r.write({"plans/b.md": "# no frontmatter\n"})
        r.git("add", "-A")
        (r.dir / ".claude/skills/plan-labels/scripts/check-plan-labels.py").write_text("raise SystemExit(0)\n")
        p = self.commit(r)
        self.assertNotEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertIn("[status]", p.stderr)

    def test_staged_checker_is_the_one_that_runs(self):
        r = self.vendored_repo()
        self.install_hook(r)
        r.write({".claude/skills/plan-labels/scripts/check-plan-labels.py": "import sys\nprint('staged copy', sys.argv[1:], file=sys.stderr)\n"})
        r.git("add", "-A")
        (r.dir / ".claude/skills/plan-labels/scripts/check-plan-labels.py").write_text("raise SystemExit(1)\n")
        p = self.commit(r)
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertIn("staged copy ['--staged']", p.stderr)

    def test_staged_checker_deletion_with_the_marker_kept_is_blocked_even_for_clean_plans(self):
        r = self.vendored_repo()
        self.install_hook(r)
        r.git("rm", "-q", ".claude/skills/plan-labels/scripts/check-plan-labels.py")
        p = self.commit(r, path_env=self.tool_path())  # clean plans: only the missing checker can block this
        self.assertNotEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertIn("no checker found", p.stderr)

    def test_unreadable_checker_blob_fails_closed(self):
        r = self.vendored_repo()
        import subprocess
        r.write({"plans/b.md": "# no frontmatter\n"})
        r.git("add", "-A")
        real = __import__("shutil").which("git")
        shim = f'#!/bin/sh\nif [ "$1" = cat-file ] && [ "$2" = blob ]; then exit 1; fi\nexec "{real}" "$@"\n'
        # Run the command directly: git puts its own exec path first when it runs a hook, which would bypass the shim.
        p = subprocess.run(["/bin/sh", "-c", HOOK["command"]], cwd=r.dir, env={**GIT_ENV, "PATH": self.tool_path(git=shim)},
                           capture_output=True, text=True, stdin=subprocess.DEVNULL)
        self.assertNotEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertIn("could not read the checker", p.stderr)

    def test_report_mode_advisory_survives_a_closed_stderr(self):
        import subprocess
        r = self.vendored_repo(enforce=False)
        r.write({"plans/b.md": "# no frontmatter\n"})
        r.git("add", "-A")
        p = subprocess.run(["/bin/sh", "-c", HOOK["command"]], cwd=r.dir, env=GIT_ENV, capture_output=True, text=True,
                           stdin=subprocess.DEVNULL, preexec_fn=lambda: os.close(2))
        self.assertEqual(p.returncode, 0, p.stdout)

    def test_no_copy_and_no_aec_fails_with_install_hint(self):
        r = self.marker_only_repo()
        self.install_hook(r)
        r.write({"plans/b.md": plan()})
        r.git("add", "-A")
        p = self.commit(r, path_env=self.tool_path())
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("aec install skill plan-labels", p.stderr)

    def test_no_copy_and_no_aec_without_marker_warns_but_commits(self):
        r = self.repo(GOOD)  # nothing vendored, so nothing opted in
        self.install_hook(r)
        r.write({"plans/b.md": plan()})
        r.git("add", "-A")
        p = self.commit(r, path_env=self.tool_path())
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("aec install skill plan-labels", p.stderr)
        self.assertIn("report only", p.stderr)

    def test_linked_worktree_without_copy_fails(self):
        r = self.marker_only_repo()
        self.install_hook(r)  # hooks are shared with linked worktrees
        wt = Path(tempfile.mkdtemp()) / "wt"
        self.addCleanup(lambda: __import__("shutil").rmtree(wt.parent, ignore_errors=True))
        r.git("worktree", "add", "-q", str(wt), "-b", "side")
        (wt / "plans/b.md").write_text("# bad\n")
        import subprocess
        env = {**GIT_ENV, "PATH": self.tool_path()}
        subprocess.run(["git", "add", "-A"], cwd=wt, env=env, check=True)
        p = subprocess.run(["git", "commit", "-qm", "x"], cwd=wt, env=env, capture_output=True, text=True)
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("no checker found", p.stderr)

    def test_blocking_mode_never_trusts_an_aec_fallback(self):
        r = self.marker_only_repo()
        self.install_hook(r)
        r.write({"plans/b.md": plan()})
        r.git("add", "-A")
        p = self.commit(r, path_env=self.tool_path(aec="#!/bin/sh\necho \"aec $*\" >&2\nexit 0\n"))
        self.assertNotEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertIn("aec install skill plan-labels", p.stderr)
        self.assertNotIn("aec run-script", p.stderr)

    def test_report_mode_never_runs_an_aec_fallback(self):
        r = self.repo(GOOD)  # nothing vendored, no marker: report mode; the working tree must not supply a checker either
        self.install_hook(r)
        r.write({"plans/b.md": plan()})
        r.git("add", "-A")
        ran = r.dir / "aec-ran"
        p = self.commit(r, path_env=self.tool_path(aec=f"#!/bin/sh\ntouch '{ran}'\nexit 0\n"))
        self.assertEqual(p.returncode, 0, p.stderr)  # report mode never blocks the commit
        self.assertIn("no checker found", p.stderr)
        self.assertNotIn("aec run-script", p.stderr)
        self.assertFalse(ran.exists(), "the hook ran aec")

    def test_temp_checker_is_removed_on_a_catchable_signal(self):
        r = self.vendored_repo()
        # The checker signals the hook's shell, which runs its trap once the foreground checker has returned.
        r.write({".claude/skills/plan-labels/scripts/check-plan-labels.py": "import os, signal\nos.kill(os.getppid(), signal.SIGTERM)\n"})
        r.git("add", "-A")
        p = self.run_hook(r, self.tool_path())
        self.assertEqual(p.returncode, 1, p.stdout + p.stderr)  # a signalled check blocks the commit
        self.assertEqual(list((r.dir / ".git").glob("plan-labels.*")), [], "the temp checker dir was left behind")

    def test_temp_dir_is_removed_when_a_signal_lands_while_it_is_being_made(self):
        r = self.vendored_repo()
        real = __import__("shutil").which("mkdir")
        # The signal arrives right after the directory exists, before any later step: the trap must already be in place.
        p = self.run_hook(r, self.tool_path(mkdir=f'#!/bin/sh\n"{real}" "$@" || exit $?\nkill -TERM $PPID\n'))
        self.assertEqual(p.returncode, 1, p.stdout + p.stderr)
        self.assertEqual(list((r.dir / ".git").glob("plan-labels.*")), [], "the temp checker dir was left behind")

    def test_cleanup_never_follows_a_symlink_planted_at_the_temp_dir_name(self):
        r = self.vendored_repo()
        victim = r.dir / "victim"
        victim.mkdir()
        (victim / "check-plan-labels.py").write_text("keep\n")
        # mkdir refuses (the name is taken by a symlink); the EXIT trap must not delete through it.
        p = self.run_hook(r, self.tool_path(mkdir=f'#!/bin/sh\n/bin/ln -s "{victim}" "$3"\nexit 1\n'))
        self.assertEqual(p.returncode, 1, p.stdout + p.stderr)
        self.assertTrue((victim / "check-plan-labels.py").exists(), "cleanup deleted a file through a symlink")

    def test_temp_dir_is_removed_when_a_signal_lands_during_cleanup(self):
        r = self.vendored_repo()
        real = __import__("shutil").which("rm")
        # A signal after the file is removed and before rmdir must not skip rmdir.
        p = self.run_hook(r, self.tool_path(rm=f'#!/bin/sh\n"{real}" "$@"\nkill -HUP $PPID\n'))
        self.assertEqual(list((r.dir / ".git").glob("plan-labels.*")), [], p.stdout + p.stderr)

    def test_a_signal_that_lands_during_cleanup_still_blocks_an_enforcing_commit(self):
        r = self.vendored_repo()
        real = __import__("shutil").which("rmdir")
        # The decision is already made when cleanup runs: the cleanup itself must turn a recorded signal into exit 1.
        p = self.run_hook(r, self.tool_path(rmdir=f'#!/bin/sh\n"{real}" "$@"\nkill -TERM $PPID\n'))
        self.assertEqual(p.returncode, 1, p.stdout + p.stderr)

    def test_checker_is_not_started_when_a_signal_lands_while_it_is_being_read(self):
        r = self.vendored_repo()
        real_git = __import__("shutil").which("git")
        ran = r.dir / "checker-ran"
        git = (f'#!/bin/sh\n"{real_git}" "$@"; rc=$?\n'
               f'[ "$1" = cat-file ] && kill -TERM $PPID\nexit $rc\n')
        py = f'#!/bin/sh\n: > "{ran}"\nexit 0\n'
        p = self.run_hook(r, self.tool_path(git=git, python3=py))
        self.assertEqual(p.returncode, 1, p.stdout + p.stderr)
        self.assertFalse(ran.exists(), "the checker ran after a signal was recorded")

    def test_a_term_to_the_top_level_hook_shell_alone_waits_for_the_checker_and_cleans_up(self):
        import signal
        import subprocess
        import time
        r = self.vendored_repo()
        started, release = r.dir / "checker-started", r.dir / "checker-release"
        py = (f'#!/bin/sh\n: > "{started}"\nwhile [ ! -e "{release}" ]; do :; done\nexit 0\n')
        proc = subprocess.Popen(["/bin/sh", "-c", HOOK["command"]], cwd=r.dir, stdin=subprocess.DEVNULL,
                                env={**GIT_ENV, "PATH": self.tool_path(python3=py)},
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        self.addCleanup(lambda: (release.touch(), proc.kill(), proc.communicate()))
        deadline = time.time() + 20
        while not started.exists() and time.time() < deadline:
            time.sleep(0.02)
        self.assertTrue(started.exists(), "the checker never started")
        proc.send_signal(signal.SIGTERM)  # the top-level shell only, not the process group
        time.sleep(0.3)
        self.assertIsNone(proc.poll(), "the hook shell died at once and orphaned the running checker")
        release.touch()
        proc.communicate(timeout=20)
        self.assertEqual(proc.returncode, 1)
        self.assertEqual([x for x in os.listdir(r.dir / ".git") if x.startswith("plan-labels.")], [])

    def test_an_existing_directory_at_the_temp_name_is_left_alone(self):
        import subprocess
        r = self.vendored_repo()
        # The hook shell's own pid names the directory, so make the name taken from inside that same shell.
        pre = 'mkdir -m 700 ".git/plan-labels.$$"; echo "not ours" > ".git/plan-labels.$$/check-plan-labels.py"; '
        p = subprocess.run(["/bin/sh", "-c", pre + HOOK["command"]], cwd=r.dir, env={**GIT_ENV, "PATH": self.tool_path()},
                           capture_output=True, text=True, stdin=subprocess.DEVNULL)
        self.assertEqual(p.returncode, 1, p.stdout + p.stderr)
        self.assertIn("could not make a private directory", p.stderr)
        kept = list((r.dir / ".git").glob("plan-labels.*/check-plan-labels.py"))
        self.assertEqual([k.read_text() for k in kept], ["not ours\n"], "the exit trap deleted a file it did not make")

    def test_a_signal_during_mkdir_does_not_leave_the_directory_it_made(self):
        r = self.vendored_repo()
        real = __import__("shutil").which("mkdir")
        mk = f'#!/bin/sh\n"{real}" "$@"\nkill -TERM $PPID\nexit 143\n'  # made the directory, then fails as if killed
        p = self.run_hook(r, self.tool_path(mkdir=mk))
        self.assertEqual(p.returncode, 1, p.stdout + p.stderr)
        self.assertEqual([x for x in os.listdir(r.dir / ".git") if x.startswith("plan-labels.")], [])

    def test_mkdir_killed_after_making_the_directory_does_not_leave_it(self):
        r = self.vendored_repo()
        real = __import__("shutil").which("mkdir")
        mk = f'#!/bin/sh\n"{real}" "$@"\nexit 143\n'  # the directory exists and mkdir reports death by signal
        p = self.run_hook(r, self.tool_path(mkdir=mk))
        self.assertEqual(p.returncode, 1, p.stdout + p.stderr)
        self.assertEqual([x for x in os.listdir(r.dir / ".git") if x.startswith("plan-labels.")], [])

    def test_a_taken_name_refused_while_a_signal_arrives_is_not_cleaned_up(self):
        r = self.vendored_repo()
        real = __import__("shutil").which("mkdir")
        # Another creator takes the name, a TERM reaches the hook shell, and mkdir reports a plain refusal (status 1).
        mk = (f'#!/bin/sh\nfor a in "$@"; do :; done\n"{real}" -m 700 "$a"\n'
              'echo "not ours" > "$a/check-plan-labels.py"\nkill -TERM $PPID\nexit 1\n')
        p = self.run_hook(r, self.tool_path(mkdir=mk))
        self.assertEqual(p.returncode, 1, p.stdout + p.stderr)
        kept = list((r.dir / ".git").glob("plan-labels.*/check-plan-labels.py"))
        self.assertEqual([k.read_text() for k in kept], ["not ours\n"], "the exit trap deleted a file it did not make")

    def test_a_taken_name_that_mkdir_refuses_is_not_cleaned_up(self):
        r = self.vendored_repo()
        real = __import__("shutil").which("mkdir")
        # Another creator takes the name between the check and mkdir: mkdir fails after a sentinel is there.
        mk = (f'#!/bin/sh\nfor a in "$@"; do :; done\n"{real}" -m 700 "$a"\n'
              'echo "not ours" > "$a/check-plan-labels.py"\nexit 1\n')
        p = self.run_hook(r, self.tool_path(mkdir=mk))
        self.assertEqual(p.returncode, 1, p.stdout + p.stderr)
        kept = list((r.dir / ".git").glob("plan-labels.*/check-plan-labels.py"))
        self.assertEqual([k.read_text() for k in kept], ["not ours\n"], "the exit trap deleted a file it did not make")

    def test_a_trap_an_earlier_hook_line_set_survives_the_command(self):
        import subprocess
        if subprocess.run(["/bin/sh", "-c", "trap ':' TERM; [ -n \"$(trap)\" ]"]).returncode != 0:
            self.skipTest("this /bin/sh cannot read its traps back from a command substitution (dash)")
        r = self.vendored_repo(enforce=False)
        pre = "trap 'echo earlier-trap-ran' TERM; "
        post = "; kill -TERM $$; echo reached-after"
        p = subprocess.run(["/bin/sh", "-c", pre + HOOK["command"] + post], cwd=r.dir,
                           env={**GIT_ENV, "PATH": self.tool_path()}, capture_output=True, text=True,
                           stdin=subprocess.DEVNULL)
        self.assertIn("earlier-trap-ran", p.stdout, p.stdout + p.stderr)
        self.assertIn("reached-after", p.stdout)

    def test_temp_checker_is_removed_on_a_normal_exit(self):
        r = self.vendored_repo()
        r.write({"plans/b.md": plan(), "plans/ROADMAP.md": "- [a](a.md)\n- [b](b.md)\n"})
        r.git("add", "-A")
        p = self.run_hook(r, self.tool_path())
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertEqual(list((r.dir / ".git").glob("plan-labels.*")), [])

    def stage_non_utf8_name(self, r: Repo) -> None:
        """Index an entry whose name is a latin-1 byte string. The file system may refuse such a name (APFS does), so
        the entry is written straight into the index."""
        import subprocess
        blob = subprocess.run(["git", "hash-object", "-w", "--stdin"], cwd=r.dir, env=GIT_ENV, input=b"x\n",
                              capture_output=True, check=True).stdout.decode().strip()
        subprocess.run(["git", "update-index", "--add", "--cacheinfo", f"100644,{blob},caf\xe9.txt".encode("latin-1")],
                       cwd=r.dir, env=GIT_ENV, capture_output=True, check=True)

    def test_a_non_utf8_filename_does_not_stop_a_commit_that_touches_no_plan(self):
        r = self.vendored_repo()
        self.stage_non_utf8_name(r)
        p = r.check("--staged")
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertNotIn("Traceback", p.stderr)

    def test_a_non_utf8_filename_next_to_a_plan_still_checks_the_plan(self):
        r = self.vendored_repo()
        r.write({"plans/b.md": "# no frontmatter\n"})
        r.git("add", "-A")
        self.stage_non_utf8_name(r)
        p = r.check("--staged")
        self.assertEqual(p.returncode, 1, p.stdout + p.stderr)
        self.assertIn("[status]", p.stdout)

    def test_staged_check_reads_the_tree_it_listed_not_the_live_index(self):
        r = self.vendored_repo()
        r.write({"plans/b.md": plan(), "plans/ROADMAP.md": "- [a](a.md)\n- [b](b.md)\n"})
        r.git("add", "-A")
        real = __import__("shutil").which("git")
        # After the checker lists the tree, the index changes to an invalid plan: the commit's tree is still the valid one.
        then = f'printf "# no frontmatter\\n" >plans/b.md; "{real}" add plans/b.md'
        p = r.check("--staged", env={**GIT_ENV, "PATH": self.shim('[ "$1" = ls-tree ] && [ "$2" = -r ]', then)})
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)

    CHECKER = ".claude/skills/plan-labels/scripts/check-plan-labels.py"

    def shim(self, condition: str, then: str) -> str:
        """A PATH whose git runs `then` when `condition` holds (a sh test on the arguments) and is the real git otherwise."""
        real = __import__("shutil").which("git")
        return self.tool_path(git=f'#!/bin/sh\nif {condition}; then {then}; fi\nexec "{real}" "$@"\n')

    def test_failed_checker_read_fails_closed(self):
        r = self.vendored_repo()
        r.write({"plans/b.md": "# no frontmatter\n"})
        r.git("add", "-A")
        real = __import__("shutil").which("git")
        for name, then in (
            ("truncated", 'printf "raise SystemExit(0)\\n"; exit 128'),  # a prefix python would run and pass
            ("whole bytes then a failing status", f'"{real}" cat-file blob "$3"; exit 128'),
        ):
            with self.subTest(name):
                p = self.run_hook(r, self.shim('[ "$1" = cat-file ] && [ "$2" = blob ]', then))
                self.assertNotEqual(p.returncode, 0, p.stdout + p.stderr)
                self.assertIn("could not read the checker", p.stderr)

    def test_truncated_read_with_a_zero_status_is_caught_by_the_hash(self):
        r = self.vendored_repo()
        r.write({"plans/b.md": "# no frontmatter\n"})
        r.git("add", "-A")
        p = self.run_hook(r, self.shim('[ "$1" = cat-file ] && [ "$2" = blob ]', 'printf "raise SystemExit(0)\\n"; exit 0'))
        self.assertNotEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertIn("could not read the checker", p.stderr)

    def test_crlf_checker_blob_is_hashed_as_raw_bytes(self):
        r = self.vendored_repo()
        path = r.dir / self.CHECKER
        path.write_bytes(path.read_bytes().replace(b"\n", b"\r\n"))
        r.write({"plans/b.md": "# no frontmatter\n"})
        r.git("add", "-A")
        import subprocess
        env = {**GIT_ENV, "PATH": self.tool_path(), "GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": "core.autocrlf", "GIT_CONFIG_VALUE_0": "true"}
        p = subprocess.run(["/bin/sh", "-c", HOOK["command"]], cwd=r.dir, env=env, capture_output=True, text=True, stdin=subprocess.DEVNULL)
        self.assertNotIn("could not read the checker", p.stderr)
        self.assertIn("[status]", p.stderr)

    def test_a_planted_symlink_in_git_dir_is_not_written_through(self):
        r = self.vendored_repo()
        sentinel = r.dir / "sentinel.txt"
        sentinel.write_text("keep\n")
        os.symlink(sentinel, r.dir / ".git/plan-labels-checker")
        r.write({"plans/b.md": "# no frontmatter\n"})
        r.git("add", "-A")
        p = self.run_hook(r, self.tool_path())
        self.assertIn("[status]", p.stderr)  # the checker really ran, so the hook did not just exit early
        self.assertEqual(sentinel.read_text(), "keep\n")

    def test_checker_runs_from_a_private_directory_inside_the_git_dir_and_leaves_nothing_behind(self):
        r = self.vendored_repo()
        r.write({"plans/b.md": "# no frontmatter\n"})
        r.git("add", "-A")
        tmp = Path(tempfile.mkdtemp())
        self.addCleanup(lambda: __import__("shutil").rmtree(tmp, ignore_errors=True))
        log = tmp / "mkdir-args"
        real = __import__("shutil").which("mkdir")
        shim = f'#!/bin/sh\necho "$@" >> "{log}"\nexec "{real}" "$@"\n'
        import subprocess
        env = {**GIT_ENV, "PATH": self.tool_path(mkdir=shim), "TMPDIR": str(tmp)}
        p = subprocess.run(["/bin/sh", "-c", HOOK["command"]], cwd=r.dir, env=env, capture_output=True, text=True, stdin=subprocess.DEVNULL)
        self.assertIn("[status]", p.stderr)
        args = log.read_text()
        self.assertTrue(args.startswith("-m 700 "), args)  # a private directory that must not already exist
        self.assertIn("/.git/plan-labels.", args)  # under the repo's own git dir, never a TMPDIR another user can write
        self.assertEqual([x.name for x in tmp.iterdir()], ["mkdir-args"])
        self.assertEqual(list((r.dir / ".git").glob("plan-labels.*")), [])

    def _run_hook_with_prefix(self, r: Repo, prefix: str):
        import subprocess
        return subprocess.run(["/bin/sh", "-c", prefix + HOOK["command"]], cwd=r.dir, env={**GIT_ENV, "PATH": self.tool_path()},
                              capture_output=True, text=True, stdin=subprocess.DEVNULL)

    def test_an_earlier_hook_with_ifs_or_nounset_cannot_change_the_decision(self):
        r = self.vendored_repo()
        r.write({"plans/b.md": "# no frontmatter\n"})
        r.git("add", "-A")
        for prefix in ("IFS=:; ", "set -u; ", "IFS=:; set -u; "):
            p = self._run_hook_with_prefix(r, prefix)
            self.assertNotEqual(p.returncode, 0, prefix + p.stdout + p.stderr)
            self.assertIn("[status]", p.stderr, prefix)
        q = self.vendored_repo(enforce=False)
        q.write({"plans/b.md": "# no frontmatter\n"})
        q.git("add", "-A")
        for prefix in ("IFS=:; ", "set -u; "):
            p = self._run_hook_with_prefix(q, prefix)
            self.assertEqual(p.returncode, 0, prefix + p.stdout + p.stderr)
            self.assertIn("report only", p.stderr, prefix)

    def test_an_earlier_hook_that_changes_directory_cannot_change_the_decision(self):
        r = self.vendored_repo()
        r.write({"plans/b.md": "# no frontmatter\n"})
        r.git("add", "-A")
        for prefix in ("cd plans; ", "cd .claude; "):
            p = self._run_hook_with_prefix(r, prefix)
            self.assertNotEqual(p.returncode, 0, prefix + p.stdout + p.stderr)
            self.assertIn("[status]", p.stderr, prefix)
            self.assertNotIn("report only", p.stderr, prefix)

    def test_staged_check_from_a_subdirectory_refuses_instead_of_seeing_a_partial_tree(self):
        import subprocess
        r = self.vendored_repo()
        r.write({"plans/b.md": "# no frontmatter\n"})
        r.git("add", "-A")
        p = subprocess.run([sys.executable, "-B", str(CHECK), "--staged"], cwd=r.dir / "plans", env=GIT_ENV, capture_output=True, text=True)
        self.assertEqual(p.returncode, 2, p.stdout + p.stderr)
        self.assertIn("repository root", p.stderr)

    def test_a_replace_ref_does_not_change_a_manual_staged_check(self):
        import subprocess
        r = self.vendored_repo()
        r.write({"plans/b.md": "# no frontmatter\n", "plans/ROADMAP.md": "- [a](a.md)\n- [b](b.md)\n"})  # listed, so only the blob is wrong
        r.git("add", "-A")
        bad = r.git("rev-parse", ":plans/b.md").stdout.strip()
        good = subprocess.run(["git", "hash-object", "-w", "--stdin"], cwd=r.dir, env=GIT_ENV, capture_output=True, text=True,
                              input="---\nstatus: approved\nowner: x\n---\n# ok\n").stdout.strip()
        r.git("replace", bad, good)
        self.assertEqual(r.check("--staged").returncode, 1)

    def test_mkdir_failure_names_plan_labels(self):
        r = self.vendored_repo()
        r.write({"plans/b.md": "# no frontmatter\n"})
        r.git("add", "-A")
        p = self.run_hook(r, self.tool_path(mkdir="#!/bin/sh\nexit 1\n"))
        self.assertNotEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertIn("plan-labels: could not make a private directory", p.stderr)

    def test_checker_that_exits_two_is_named_by_the_hook(self):
        r = self.vendored_repo()
        r.write({self.CHECKER: "raise SystemExit(2)\n"})
        r.git("add", "-A")
        p = self.run_hook(r, self.tool_path())
        self.assertNotEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertIn("the checker could not run (exit 2)", p.stderr)

    def test_checker_refuses_a_foreign_git_dir_and_a_git_dir_cwd(self):
        import subprocess
        r = self.vendored_repo()
        r.write({"plans/b.md": "# no frontmatter\n"})
        r.git("add", "-A")
        for cwd, extra in ((r.dir.parent, {"GIT_DIR": str(r.dir / ".git"), "GIT_WORK_TREE": str(r.dir)}), (r.dir / ".git", {})):
            for flag in ("--report", "--enable"):
                p = subprocess.run([sys.executable, "-B", str(CHECK), flag], cwd=cwd, env={**GIT_ENV, **extra}, capture_output=True, text=True)
                self.assertEqual(p.returncode, 2, f"{cwd} {flag}: {p.stdout}{p.stderr}")
                self.assertIn("check-plan-labels: error", p.stderr)
        self.assertFalse((r.dir.parent / ".claude").exists())

    def test_checker_refuses_a_lone_git_dir_from_the_parent(self):
        import subprocess
        r = self.vendored_repo()
        r.write({"plans/b.md": "# no frontmatter\n"})
        r.git("add", "-A")
        for flag in ("--report", "--enable"):
            p = subprocess.run([sys.executable, "-B", str(CHECK), flag], cwd=r.dir.parent, env={**GIT_ENV, "GIT_DIR": str(r.dir / ".git")},
                               capture_output=True, text=True)
            self.assertEqual(p.returncode, 2, f"{flag}: {p.stdout}{p.stderr}")
        self.assertFalse((r.dir.parent / ".claude").exists())

    def test_a_repo_directory_whose_name_ends_in_a_space_still_checks(self):
        import shutil, subprocess
        r = self.vendored_repo()
        parent = Path(tempfile.mkdtemp())
        self.addCleanup(lambda: shutil.rmtree(parent, ignore_errors=True))
        spaced = parent / "repo "
        shutil.copytree(r.dir, spaced, symlinks=True)
        (spaced / "plans" / "b.md").write_text("# no frontmatter\n")
        p = subprocess.run([sys.executable, "-B", str(CHECK), "--report"], cwd=spaced, env=GIT_ENV, capture_output=True, text=True)
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertIn("3 violations", p.stdout + p.stderr)

    def test_a_repo_directory_name_with_a_newline_still_checks(self):
        import shutil, subprocess
        r = self.vendored_repo()
        parent = Path(tempfile.mkdtemp())
        self.addCleanup(lambda: shutil.rmtree(parent, ignore_errors=True))
        odd = parent / "round\ncheckout"
        shutil.copytree(r.dir, odd, symlinks=True)
        (odd / "plans" / "b.md").write_text("# no frontmatter\n")
        p = subprocess.run([sys.executable, "-B", str(CHECK), "--report"], cwd=odd, env=GIT_ENV, capture_output=True, text=True)
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertIn("3 violations", p.stdout + p.stderr)

    def test_a_repo_directory_name_ending_in_a_newline_still_commits_when_clean(self):
        import shutil, subprocess
        r = self.vendored_repo()
        parent = Path(tempfile.mkdtemp())
        self.addCleanup(lambda: shutil.rmtree(parent, ignore_errors=True))
        odd = parent / "repo\n"
        shutil.copytree(r.dir, odd, symlinks=True)
        env = {**GIT_ENV, "PATH": self.tool_path()}
        p = subprocess.run(["/bin/sh", "-c", HOOK["command"]], cwd=odd, env=env, capture_output=True, text=True, stdin=subprocess.DEVNULL)
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        (odd / "plans" / "b.md").write_text("# no frontmatter\n")
        subprocess.run(["git", "add", "-A"], cwd=odd, env=GIT_ENV, check=True)
        p = subprocess.run(["/bin/sh", "-c", HOOK["command"]], cwd=odd, env=env, capture_output=True, text=True, stdin=subprocess.DEVNULL)
        self.assertNotEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertIn("[status]", p.stderr)

    def test_a_replacement_ref_for_the_commit_tree_cannot_swap_the_checker(self):
        import os as _os, subprocess
        r = self.vendored_repo()
        r.write({"plans/b.md": "# no frontmatter\n"})
        r.git("add", "-A")
        tree = r.git("write-tree").stdout.strip()
        evil = subprocess.run(["git", "hash-object", "-w", "--stdin"], cwd=r.dir, env=GIT_ENV, input="raise SystemExit(0)\n",
                              capture_output=True, text=True).stdout.strip()
        idx = str(Path(tempfile.mkdtemp()) / "index")
        env = {**GIT_ENV, "GIT_INDEX_FILE": idx}
        subprocess.run(["git", "read-tree", tree], cwd=r.dir, env=env, check=True)
        subprocess.run(["git", "update-index", "--cacheinfo", f"100644,{evil},{self.CHECKER}"], cwd=r.dir, env=env, check=True)
        tree2 = subprocess.run(["git", "write-tree"], cwd=r.dir, env=env, capture_output=True, text=True, check=True).stdout.strip()
        r.git("replace", tree, tree2)
        p = self.run_hook(r, self.tool_path())
        self.assertNotEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertIn("[status]", p.stderr)  # the real checker ran on the real tree

    def test_an_intent_to_add_roadmap_target_does_not_satisfy_a_link(self):
        r = self.vendored_repo()
        r.write({"plans/ROADMAP.md": "- [a](a.md)\n- [ghost](ghost-spec.md)\n", "plans/ghost-spec.md": "# ghost\n"})
        r.git("add", "plans/ROADMAP.md")
        r.git("add", "-N", "plans/ghost-spec.md")  # listed in the index, but the commit will not contain it
        p = r.check("--staged")
        self.assertNotEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertIn("ghost-spec.md", p.stdout + p.stderr)

    def test_a_head_that_fails_to_resolve_quietly_is_an_error_not_an_empty_history(self):
        r = self.vendored_repo()
        r.write({"plans/ROADMAP.md": "\n"})  # drops the only link to the unchanged plan a.md
        r.git("add", "-A")
        self.assertEqual(r.check("--staged").returncode, 1)
        shim = self.shim('[ "$1" = rev-parse ] && [ "$2" = -q ] && [ "$3" = --verify ] && [ "$4" = HEAD ]', "exit 1")
        p = r.check("--staged", env={**GIT_ENV, "PATH": shim})
        self.assertEqual(p.returncode, 2, p.stdout + p.stderr)
        self.assertIn("not an unborn branch", p.stderr)

    def test_a_genuinely_unborn_branch_still_checks_as_empty_history(self):
        r = Repo(GOOD, commit=False)
        self.addCleanup(r.close)
        r.git("add", "-A")
        p = r.check("--staged")
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)

    def test_intent_to_add_checker_is_not_run_as_an_empty_script(self):
        r = self.vendored_repo()
        r.git("rm", "-q", "--cached", self.CHECKER)
        r.git("commit", "-qm", "drop checker from HEAD")
        r.git("add", "-N", self.CHECKER)  # the index lists an empty blob that the commit will omit
        r.write({"plans/b.md": "# no frontmatter\n"})
        r.git("add", "plans/b.md")
        p = self.run_hook(r, self.tool_path())
        self.assertNotEqual(p.returncode, 0, p.stdout + p.stderr)

    def test_marker_lookup_error_blocks_instead_of_dropping_to_report_mode(self):
        r = self.vendored_repo()
        r.write({"plans/b.md": "# no frontmatter\n"})
        r.git("add", "-A")
        # Only the hook's own marker lookup fails (the ls-tree of the marker path), so the checker's git calls still work.
        p = self.run_hook(r, self.shim(f'[ "$1" = ls-tree ] && [ "$4" = {MARKER} ]', "exit 128"))
        self.assertNotEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertIn("could not tell whether", p.stderr)
        self.assertNotIn("report only", p.stderr)

    def test_tree_read_error_blocks(self):
        r = self.vendored_repo()
        r.write({"plans/b.md": "# no frontmatter\n"})
        r.git("add", "-A")
        p = self.run_hook(r, self.shim('[ "$1" = write-tree ]', "exit 128"))
        self.assertNotEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertIn("could not read the index", p.stderr)

    def test_checker_lookup_error_blocks_and_never_falls_back_to_head(self):
        r = self.vendored_repo()
        r.write({self.CHECKER: "raise SystemExit(7)\n"})  # the checker being committed; HEAD's copy would pass
        r.git("add", "-A")
        p = self.run_hook(r, self.shim(f'[ "$1" = ls-tree ] && [ "$4" = {self.CHECKER} ]', "exit 128"))
        self.assertNotEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertIn("could not list the commit tree", p.stderr)

    def test_a_symlink_checker_is_not_run_as_python(self):
        r = self.vendored_repo()
        path = r.dir / self.CHECKER
        path.unlink()
        os.symlink("pass", path)  # the blob holds the text `pass`; python would run it and exit 0
        r.write({"plans/b.md": "# no frontmatter\n"})
        r.git("add", "-A")
        p = self.run_hook(r, self.tool_path())
        self.assertNotEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertIn("not a regular file", p.stderr)

    def test_case_variant_marker_entry_does_not_hide_the_marker(self):
        r = self.vendored_repo()
        r.write({"plans/b.md": "# no frontmatter\n"})
        sha = __import__("subprocess").run(["git", "hash-object", "-w", "--stdin"], cwd=r.dir, env=GIT_ENV, input="x\n",
                                           capture_output=True, text=True).stdout.strip()
        r.git("update-index", "--add", "--cacheinfo", f"100644,{sha},{MARKER.replace('enforce', 'ENFORCE')}")  # index-only, so a case-insensitive disk cannot merge the two
        r.git("add", "plans/b.md")
        import subprocess
        env = {**GIT_ENV, "PATH": self.tool_path(), "GIT_ICASE_PATHSPECS": "1"}
        p = subprocess.run(["/bin/sh", "-c", HOOK["command"]], cwd=r.dir, env=env, capture_output=True, text=True, stdin=subprocess.DEVNULL)
        self.assertNotEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertIn("[status]", p.stderr)
        self.assertNotIn("report only", p.stderr)

    def test_intent_to_add_marker_does_not_enforce_a_commit_that_omits_it(self):
        r = self.vendored_repo(enforce=False)
        r.check("--enable")
        r.git("add", "-N", MARKER)  # listed in the index as an empty entry; the commit will not contain it
        r.write({"plans/b.md": "# no frontmatter\n"})
        r.git("add", "plans/b.md")
        p = self.run_hook(r, self.tool_path())
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertIn("report only", p.stderr)

    def test_a_tracked_file_under_the_marker_path_is_not_the_marker(self):
        r = self.vendored_repo(enforce=False)
        self.install_hook(r)
        r.write({f"{MARKER}/note.txt": "x\n", "plans/b.md": "# no frontmatter\n"})
        r.git("add", "-A")
        p = self.commit(r)
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertIn("report only", p.stderr)

    def test_a_failed_head_read_in_the_checker_is_an_error_not_an_absent_file(self):
        r = self.repo({**GOOD, "plans/ROADMAP.md": "- [a](a.md)\n- [r](r-spec.md)\n", "plans/r-spec.md": "# spec\n"})
        r.write({"plans/ROADMAP.md": "- [a](a.md)\n"})  # drops the only link to an unchanged reference doc
        r.git("add", "-A")
        control = r.check("--staged")
        self.assertEqual(control.returncode, 1, control.stdout + control.stderr)
        self.assertIn("[listed]", control.stdout)
        p = r.check("--staged", env={**GIT_ENV, "PATH": self.shim('[ "$1" = ls-tree ] && [ "$2" = --name-only ]', "exit 128")})
        self.assertEqual(p.returncode, 2, p.stdout + p.stderr)  # the check could not run: never read as clean

    def test_checker_runs_in_isolated_mode(self):
        r = self.vendored_repo()
        r.write({".claude/skills/plan-labels/scripts/check-plan-labels.py": "import sys\nprint('isolated', sys.flags.isolated, file=sys.stderr)\n"})
        r.git("add", "-A")
        p = self.run_hook(r, self.tool_path())
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertIn("isolated 1", p.stderr)


class Workflow(unittest.TestCase):
    """The CI template: checkout pinned by commit and holding no token, since the checker reads only local files."""

    def test_no_paths_filter_so_a_required_check_always_reports(self):
        import re
        text = (SKILL / "templates/plan-labels.yml").read_text()
        self.assertIsNone(re.search(r"^\s*paths(-ignore)?:", text, re.M))

    def test_checkout_is_pinned_and_keeps_no_credentials(self):
        import re
        lines = (SKILL / "templates/plan-labels.yml").read_text().splitlines()
        uses = [i for i, l in enumerate(lines) if "uses:" in l]
        self.assertTrue(uses)
        for i in uses:
            self.assertRegex(lines[i], r"uses: actions/checkout@[0-9a-f]{40} # v\d+\.\d+\.\d+$")
            step = []
            for l in lines[i + 1:]:
                if re.match(r"\s*- ", l):
                    break
                step.append(l.strip())
            self.assertIn("with:", step)
            self.assertTrue(any(re.match(r"persist-credentials: false\b", s) for s in step), step)


class Enable(Base):
    """--enable writes the committed opt-in marker, and only over a clean whole tree."""

    def test_refuses_while_violations_remain(self):
        r = self.repo({**GOOD, "plans/b.md": "# no frontmatter\n"})
        p = r.check("--enable")
        self.assertEqual(p.returncode, 1, p.stdout + p.stderr)
        self.assertIn("plan-labels: not enabled:", p.stderr)
        self.assertIn("[status]", p.stdout)
        self.assertFalse((r.dir / MARKER).exists())

    def test_writes_marker_on_a_clean_tree_for_commit(self):
        r = self.repo(GOOD)
        p = r.check("--enable")
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertIn(f"Commit {MARKER}", p.stdout)
        self.assertTrue((r.dir / MARKER).is_file())
        self.assertIn(MARKER, r.git("status", "--porcelain", "--untracked-files=all").stdout)

    def test_refuses_when_git_ignores_the_marker(self):
        r = self.repo({**GOOD, ".gitignore": ".claude/\n"})
        p = r.check("--enable")
        self.assertEqual(p.returncode, 2, p.stdout + p.stderr)
        self.assertIn("ignored by git", p.stderr)
        self.assertFalse((r.dir / MARKER).exists())

    def test_refuses_outside_the_repo_root(self):
        r = self.repo({**GOOD, "plans/b.md": "# no frontmatter\n", "sub/x.txt": "x\n"})
        import subprocess
        p = subprocess.run([sys.executable, "-B", str(CHECK), "--enable"], cwd=r.dir / "sub", capture_output=True,
                           text=True, env=GIT_ENV)
        self.assertEqual(p.returncode, 2, p.stdout + p.stderr)
        self.assertIn("repository root", p.stderr)
        self.assertFalse((r.dir / "sub" / MARKER).exists())
        self.assertFalse((r.dir / MARKER).exists())

    def test_enable_takes_no_other_flag(self):
        r = self.repo(GOOD)
        self.assertEqual(r.check("--enable", "--staged").returncode, 2)
        self.assertFalse((r.dir / MARKER).exists())

    def test_force_reinstall_keeps_the_marker(self):
        r = self.repo(GOOD)
        self.assertEqual(r.install().returncode, 0)
        self.assertEqual(r.check("--enable").returncode, 0)
        p = r.install("--force")
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertTrue((r.dir / MARKER).is_file())


if __name__ == "__main__":
    unittest.main()
