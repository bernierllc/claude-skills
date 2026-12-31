#!/usr/bin/env python3
"""PostToolUse hook: after `gh pr merge` really merged a PR, hand the model the post-merge todo list.

Always exits 0: the merge has already run, and this hook must never fail it. A zero exit from
`gh pr merge` does not prove a merge (auto-merge, merge queue, `| tail`, `; echo`), and gh prints
nothing on success without a terminal, so GitHub is asked (`gh pr view`) whether the PR merged just now.
"""
import json
import os
import shlex
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

# The one list. Later it can come from an API with the same [{"id", "text"}] shape.
TODOS = [
    {"id": "services-page", "text": "Update the service's row on the Notion services page: "
                                    "https://app.notion.com/p/Nevar-services-status-4474efecc95a8149bb5bc2a402200125"},
    {"id": "tracker-activity-log", "text": "Set the Tracker row to Done and add an Activity Log row."},
    {"id": "post-deploy-tester", "text": "Tell the post-deploy tester about the merge."},
    {"id": "settle-cleanup", "text": "Settle the thread and clean up the merged worktree and branch with the "
                                     "repo's normal cleanup tooling (no hand-run force deletes)."},
]
LOG = Path(".otto") / "post-merge-todo.jsonl"
RECENT_SECONDS = 600  # older than this, the merge was not made by the command that just ran
VALUE_FLAGS = {"-b", "--body", "-F", "--body-file", "-t", "--subject", "-A", "--author-email",
               "--match-head-commit"}


def warn(message):
    print(f"post-merge-todo: {message}", file=sys.stderr)


def merge_calls(command, cwd):
    """[(selector or None, repo or None, directory, GH_REPO env)] for each `gh pr merge` in the command."""
    lexer = shlex.shlex(command.replace("\\\n", " "), posix=True, punctuation_chars=";&|()\n")
    lexer.whitespace, lexer.whitespace_split, lexer.commenters = " \t\r", True, ""
    segments = [[]]
    for token in lexer:
        if set(token) <= set(";&|()\n"):
            segments.append([])
        else:
            segments[-1].append(token)
    calls = []
    for words in segments:
        comment = next((i for i, w in enumerate(words) if w.startswith("#")), len(words))
        words = words[:comment]
        if len(words) == 2 and words[0] == "cd":
            target = os.path.join(cwd, os.path.expanduser(words[1]))
            cwd = target if os.path.isdir(target) else cwd
        start = next((i for i in range(len(words)) if words[i:i + 3] == ["gh", "pr", "merge"]), None)
        if start is None:
            continue
        # Only GH_REPO: the text may be a heredoc that never ran, so its PATH etc. must not reach our subprocess.
        env = dict(w.split("=", 1) for w in words[:start] if w.startswith("GH_REPO="))
        selector, repo, rest = None, None, iter(words[start + 3:])
        for word in rest:
            if word in ("-R", "--repo"):
                repo = next(rest, None)
            elif word.startswith(("--repo=", "-R")):
                repo = word.removeprefix("--repo=").removeprefix("-R").removeprefix("=")
            elif word in VALUE_FLAGS:
                next(rest, None)
            elif selector is None and not word.startswith("-") and not set(word) & set("<>"):
                selector = word
        calls.append((selector, repo, cwd, env))
    return calls


def just_merged(selector, repo, cwd, env):
    """(owner/name, number) when GitHub says this PR merged within RECENT_SECONDS, else None."""
    args = ["gh", "pr", "view", *([selector] if selector else []), *(["-R", repo] if repo else []),
            "--json", "number,url,state,mergedAt"]
    result = subprocess.run(args, cwd=cwd, env={**os.environ, **env}, capture_output=True, text=True, timeout=10)
    if result.returncode != 0:
        warn(f"could not check the PR (gh pr view exit {result.returncode}); no todo list")
        return None
    pr = json.loads(result.stdout)
    if pr["state"] != "MERGED":
        return None
    merged = datetime.fromisoformat(pr["mergedAt"].replace("Z", "+00:00"))
    if (datetime.now(timezone.utc) - merged).total_seconds() > RECENT_SECONDS:
        return None
    return "/".join(pr["url"].split("/")[-4:-2]), pr["number"]


def log_path(start):
    """In the primary checkout, so removing a merged worktree does not remove the log."""
    result = subprocess.run(["git", "-C", start, "rev-parse", "--path-format=absolute", "--git-common-dir"],
                            capture_output=True, text=True, timeout=5)
    common = Path(result.stdout.strip())
    return (common.parent if result.returncode == 0 and common.name == ".git" else Path(start)) / LOG


def record(path, repo, number):
    """Append one line. False when this merge is already logged."""
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            if f'"repo": {json.dumps(repo)}, "pr": {number},' in line:
                return False
    if not path.parent.exists():
        path.parent.mkdir(parents=True)
        (path.parent / ".gitignore").write_text("*\n", encoding="utf-8")  # stays untracked in any repo
    line = {"ts": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), "repo": repo, "pr": number,
            "todos": [t["id"] for t in TODOS]}
    with path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(line) + "\n")
    return True


def run(event):
    if event.get("hook_event_name") != "PostToolUse" or event.get("tool_name") != "Bash":
        return
    command = event.get("tool_input", {}).get("command", "")
    if "merge" not in command:
        return
    cwd = event.get("cwd") or os.getcwd()
    path = log_path(os.environ.get("CLAUDE_PROJECT_DIR") or cwd)
    merged = []
    for call in merge_calls(command, cwd):
        found = just_merged(*call)
        if not found:
            continue
        try:
            if not record(path, *found):
                continue
        except OSError as e:  # the todo list matters more than the log line
            warn(f"could not write {path}: {e.strerror}")
        merged.append(f"{found[0]}#{found[1]}")
    if merged:
        todos = "\n".join(f"{i}. {t['text']}" for i, t in enumerate(TODOS, 1))
        context = f"{', '.join(merged)} merged. Post-merge todos still open for this merge:\n{todos}"
        print(json.dumps({"hookSpecificOutput": {"hookEventName": "PostToolUse", "additionalContext": context}}))


def main():
    try:
        run(json.load(sys.stdin))
    except Exception as e:  # boundary: a hook bug must never surface as a failed merge
        warn(f"{type(e).__name__}; no todo list")  # type only: the message could echo the command
    return 0


if __name__ == "__main__":
    sys.exit(main())
