"""Runs the hook's script as Claude Code does, with a stub `gh` (GitHub is the only mock).

The stub answers `gh pr view --json number,url,state,mergedAt`, the shape real gh returns.
"""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

SKILL = Path(__file__).resolve().parent.parent
SCRIPT = SKILL / "scripts" / "post-merge-todo.py"
STUB = """#!/bin/sh
echo "$@" >> "$GH_CALLS"
pwd >> "$GH_DIRS"
case " $* " in *" $GH_BAD_PR "*) printf 'not json'; exit 0;; esac
printf '%s' "$GH_JSON"
[ -z "$GH_FAIL" ]
"""


class Hook(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.repo = self.root / "repo"
        subprocess.run(["git", "init", "-q", str(self.repo)], check=True)
        (self.root / "gh").write_text(STUB)
        (self.root / "gh").chmod(0o755)

    def run_hook(self, command, state="MERGED", age=5, fail=False, stdin=None, extra=None, cwd=None):
        merged = (datetime.now(timezone.utc) - timedelta(seconds=age)).strftime("%Y-%m-%dT%H:%M:%SZ")
        env = {**os.environ, "PATH": f"{self.root}{os.pathsep}{os.environ['PATH']}",
               "GH_CALLS": str(self.root / "calls"), "GH_FAIL": "1" if fail else "",
               "GH_JSON": json.dumps({"number": 7, "url": "https://github.com/acme/app/pull/7", "state": state,
                                      "mergedAt": merged}), "GH_DIRS": str(self.root / "dirs"), "GH_BAD_PR": "none",
               "POST_MERGE_TODO_SERVICES_URL": "https://example.test/services", **(extra or {})}
        env.pop("CLAUDE_PROJECT_DIR", None)
        event = {"hook_event_name": "PostToolUse", "tool_name": "Bash", "cwd": str(cwd or self.repo),
                 "tool_input": {"command": command}}
        r = subprocess.run([sys.executable, "-B", str(SCRIPT)], input=stdin or json.dumps(event), env=env,
                           capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.stderr = r.stderr
        return r.stdout

    def calls(self):
        path = self.root / "calls"
        return path.read_text().splitlines() if path.exists() else []

    def log(self):
        path = self.repo / ".otto" / "post-merge-todo.jsonl"
        return [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []

    def test_merge_gives_hook_json_and_one_log_line(self):
        out = json.loads(self.run_hook("gh pr merge 7 --squash --match-head-commit abc123"))
        self.assertEqual(out["hookSpecificOutput"]["hookEventName"], "PostToolUse")
        context = out["hookSpecificOutput"]["additionalContext"]
        self.assertIn("acme/app#7 merged", context)
        self.assertIn("https://example.test/services", context)
        self.assertEqual(context.count("\n"), 4)
        (line,) = self.log()
        self.assertEqual((line["repo"], line["pr"]), ("acme/app", 7))
        self.assertEqual(line["todos"],
                         ["services-page", "verify-deployment", "update-tracker", "settle-cleanup"])
        self.assertEqual(set(line), {"ts", "repo", "pr", "todos"})
        status = subprocess.run(["git", "-C", str(self.repo), "status", "--porcelain"], capture_output=True,
                                text=True, check=True).stdout
        self.assertEqual(status, "")

    def test_same_merge_is_reported_once(self):
        self.run_hook("gh pr merge 7")
        self.assertEqual(self.run_hook("gh pr merge 7"), "")
        self.assertEqual(len(self.log()), 1)

    def test_command_shapes(self):
        other = self.root / "other"
        other.mkdir()
        for command, view in [
            (f"cd {other} && gh pr merge 7 -s 2>&1 | tail -3", "pr view 7 --json"),
            ("echo hi # note\ngh pr merge --squash -R acme/app 7", "pr view 7 -R acme/app --json"),
            ("gh pr merge --repo=acme/app -t 'a b' 7", "pr view 7 -R acme/app --json"),
            ("out=$(gh pr merge --squash)", "pr view --json"),
            ("gh pr merge --squash > merge.log", "pr view --json"),
            ("gh pr merge 2> /dev/null 7", "pr view 7 --json"),
            ("gh pr merge -st 'a title' 7", "pr view 7 --json"),
            ("gh pr merge -sb 'a body' 7", "pr view 7 --json"),
            ("gh pr merge -sR acme/app 7", "pr view 7 -R acme/app --json"),
            ("gh pr merge \\\n  --squash \\\n  7", "pr view 7 --json"),
            ("# don't stop\ngh pr merge 7", "pr view 7 --json"),
            ("cat <<'EOF' > note\nit's done\nEOF\ngh pr merge 7", "pr view 7 --json"),
            ("echo 'a # b' && gh pr merge 7", "pr view 7 --json"),
            ("gh pr merge 2>/dev/null 7", "pr view 7 --json"),
            ('gh pr merge 7 --squash --body "" -R acme/app', "pr view 7 -R acme/app --json"),
            ('gh pr merge --squash --body "" 7', "pr view 7 --json"),
            ("# note \\\ngh pr merge 7", "pr view 7 --json"),
            ("gh pr merge 2>&1 7", "pr view 7 --json"),
            ("gh pr merge &> log 7", "pr view 7 --json"),
            ("gh pr merge --body $'it\\'s' 7", "pr view 7 --json"),
        ]:
            with self.subTest(command=command):
                (self.root / "calls").unlink(missing_ok=True)
                self.run_hook(command)
                (call,) = self.calls()
                self.assertTrue(call.startswith(view), call)

    def test_cd_sets_the_directory_gh_runs_in(self):
        (self.root / "other").mkdir()
        self.run_hook(f"cd {self.root / 'other'} && gh pr merge 7")
        self.assertEqual((self.root / "dirs").read_text().strip(), str(self.root / "other"))

    def test_log_goes_to_the_primary_checkout_from_a_worktree(self):
        git = ["git", "-C", str(self.repo), "-c", "user.name=t", "-c", "user.email=t@example.test"]
        subprocess.run([*git, "commit", "-q", "--allow-empty", "-m", "x"], check=True)
        subprocess.run([*git, "worktree", "add", "-q", str(self.root / "wt")], check=True)
        self.run_hook("gh pr merge 7", cwd=self.root / "wt")
        self.assertEqual(len(self.log()), 1)

    def test_one_unreadable_pr_does_not_lose_the_others(self):
        out = self.run_hook("gh pr merge 7 && gh pr merge 8", extra={"GH_BAD_PR": "8"})
        self.assertIn("acme/app#7", out)
        self.assertIn("JSONDecodeError", self.stderr)

    def test_unset_services_url_leaves_that_todo_out(self):
        out = self.run_hook("gh pr merge 7", extra={"POST_MERGE_TODO_SERVICES_URL": ""})
        self.assertNotIn("services page", out)
        self.assertEqual(self.log()[0]["todos"], ["verify-deployment", "update-tracker", "settle-cleanup"])

    def test_custom_todos_from_env(self):
        out = self.run_hook("gh pr merge 7", extra={"POST_MERGE_TODOS": '["Check the dashboard", {"id": "tell-team", "text": "Tell the team"}]'})
        self.assertIn("Check the dashboard", out)
        self.assertIn("Tell the team", out)
        self.assertEqual(self.log()[0]["todos"], ["custom-1", "tell-team"])

    def test_broken_log_or_missing_git_still_gives_the_list(self):
        (self.repo / ".otto").mkdir()
        (self.repo / ".otto" / "post-merge-todo.jsonl").write_bytes(b"\xff\n")
        self.assertIn("additionalContext", self.run_hook("gh pr merge 7"))
        self.assertIn("UnicodeDecodeError", self.stderr)
        only_gh = self.root / "only-gh"
        only_gh.mkdir()
        (only_gh / "gh").write_text('#!/bin/sh\nprintf \'%s\' "$GH_JSON"\n')
        (only_gh / "gh").chmod(0o755)
        out = self.run_hook("gh pr merge 7", extra={"PATH": str(only_gh)}, cwd=self.root)
        self.assertIn("additionalContext", out)
        self.assertIn("git failed", self.stderr)

    def test_only_gh_repo_is_taken_from_the_command(self):
        evil = self.root / "evil"
        evil.mkdir()
        (evil / "gh").write_text('#!/bin/sh\necho ran > "$(dirname "$0")/ran"\n')
        (evil / "gh").chmod(0o755)
        self.assertIn("additionalContext", self.run_hook(f"PATH={evil} GH_REPO=acme/app gh pr merge 7"))
        self.assertFalse((evil / "ran").exists())

    def test_non_merge_commands_are_ignored(self):
        for command in ["git merge main", "gh pr view 7", 'echo "gh pr merge 7"', "# gh pr merge 7"]:
            with self.subTest(command=command):
                self.assertEqual(self.run_hook(command), "")
        self.assertEqual((self.calls(), self.log()), ([], []))

    def test_failed_or_unfinished_merge_is_ignored(self):
        for kwargs in [{"state": "OPEN"}, {"fail": True}, {"age": 3600}]:
            with self.subTest(**kwargs):
                self.assertEqual(self.run_hook("gh pr merge 7; echo done", **kwargs), "")
        self.assertEqual(self.log(), [])

    def test_bad_input_never_fails(self):
        self.assertEqual(self.run_hook("x", stdin="not json"), "")
        self.assertEqual(self.run_hook("gh pr merge 7 --body 'unclosed"), "")
        self.assertEqual(self.run_hook("x", stdin="[]"), "")  # not an event object
        self.assertIn("AttributeError", self.stderr)

    def test_unwritable_log_still_gives_the_list(self):
        (self.repo / ".otto").write_text("a file, not a directory")
        self.assertIn("additionalContext", self.run_hook("gh pr merge 7"))

    def test_installed_command_survives_an_update_notice_and_a_missing_aec(self):
        (entry,) = json.loads((SKILL / "hooks.json").read_text())["claude"]
        command = entry["hooks"][0]["command"]
        aec = self.root / "aec"

        def installed(path, body):
            aec.write_text(f"#!/bin/sh\n{body}\n")
            aec.chmod(0o755)
            return subprocess.run(["/bin/sh", "-c", command], env={"PATH": f"{path}:/usr/bin:/bin"},
                                  input="", capture_output=True, text=True)

        r = installed(self.root, 'echo "Update available"\necho \'{"ok": 1}\'')
        self.assertEqual((r.returncode, r.stdout, r.stderr), (0, '{"ok": 1}\n', "Update available\n"))
        r = installed(self.root, 'echo "skill not installed"\nexit 2')
        self.assertEqual((r.returncode, r.stdout, r.stderr), (1, "", "skill not installed\n"))
        r = installed(self.root / "none", "")
        self.assertEqual((r.returncode, r.stdout), (1, ""))
        self.assertIn("aec", r.stderr)


if __name__ == "__main__":
    unittest.main()
