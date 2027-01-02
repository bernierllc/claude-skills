#!/usr/bin/env python3
"""PostToolUse hook: after `gh pr merge` really merged a PR, hand the model the post-merge todo list.

Always exits 0: the merge has already run, and this hook must never fail it. A zero exit from
`gh pr merge` does not prove a merge (auto-merge, merge queue, `| tail`, `; echo`), and gh prints
nothing on success without a terminal, so GitHub is asked (`gh pr view`) whether the PR merged just now.
"""
import json
import os
import re
import shlex
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

# Neutral default list; override with POST_MERGE_TODOS as a JSON array of strings
# or {"id", "text"} objects. {services_url} is filled from the environment;
# a todo whose value is unset is left out.
SERVICES_URL_ENV = "POST_MERGE_TODO_SERVICES_URL"
TODOS_ENV = "POST_MERGE_TODOS"
TODOS = [
    {"id": "verify-deployment", "text": "Verify the merged change is deployed or released as intended."},
    {"id": "update-tracker", "text": "Update the linked issue or tracker to reflect the merge."},
    {"id": "settle-cleanup", "text": "Clean up the merged worktree and branch with the "
                                     "repo's normal cleanup tooling (no hand-run force deletes)."},
]


def configured_todos():
    raw = os.environ.get(TODOS_ENV, "").strip()
    if not raw:
        todos = list(TODOS)
        if os.environ.get(SERVICES_URL_ENV):
            todos.insert(0, {"id": "services-page",
                             "text": "Update the service's row on the services page: {services_url}"})
        return todos
    try:
        items = json.loads(raw)
    except ValueError:
        warn(f"{TODOS_ENV} is not valid JSON; using the default todo list")
        return list(TODOS)
    todos = []
    for i, item in enumerate(items if isinstance(items, list) else [], 1):
        if isinstance(item, str) and item.strip():
            todos.append({"id": f"custom-{i}", "text": item.strip()})
        elif isinstance(item, dict) and str(item.get("text", "")).strip():
            todos.append({"id": str(item.get("id") or f"custom-{i}"), "text": str(item["text"]).strip()})
    return todos or list(TODOS)
LOG = Path(".otto") / "post-merge-todo.jsonl"
RECENT_SECONDS = 600  # older than this, the merge was not made by the command that just ran
VALUE_FLAGS = {"--body", "--body-file", "--subject", "--author-email", "--match-head-commit"}
HEREDOC = re.compile(r"(?<!<)<<(?!<)-?[ \t]*(['\"]?)(\w+)\1")
# One token at a time, so that nothing inside quotes or after an escape is taken for a comment or a redirect.
SHELL_TOKEN = re.compile(r"""(?P<ansi>\$'(?:\\.|[^'\\])*')|'[^']*'|"(?:\\.|[^"\\])*"|\\.|"""
                         r"""(?P<comment>(?<![^\s;&|()])#[^\n]*)|(?P<dup>\d*>&\d+)|(?P<both>&>>?)""", re.S)
SHLEX_SAFE = {"ansi": "_", "comment": "", "dup": " ", "both": ">"}  # shlex cannot read these as bash does


def warn(message):
    print(f"post-merge-todo: {message}", file=sys.stderr)


def shell_code(command):
    """The command without heredoc bodies and comments: their stray quotes would stop shlex."""
    lines, kept, i = command.split("\n"), [], 0
    while i < len(lines):
        kept.append(lines[i])
        i += 1
        for tag in [m[2] for m in HEREDOC.finditer(kept[-1])]:
            end = next((j for j in range(i, len(lines)) if lines[j].strip() == tag), None)
            i = i if end is None else end + 1
    code = SHELL_TOKEN.sub(lambda m: SHLEX_SAFE[m.lastgroup] if m.lastgroup else m[0], "\n".join(kept))
    return code.replace("\\\n", " ")  # after comments: one ending in a backslash does not join the next line


def merge_calls(command, cwd):
    """[(selector or None, repo or None, directory, GH_REPO env)] for each `gh pr merge` in the command."""
    lexer = shlex.shlex(shell_code(command), posix=True, punctuation_chars=";&|()\n")
    lexer.whitespace, lexer.whitespace_split, lexer.commenters = " \t\r", True, ""
    segments = [[]]
    for token in lexer:
        if token and set(token) <= set(";&|()\n"):  # "" is an argument, not a separator
            segments.append([])
        else:
            segments[-1].append(token)
    calls = []
    for words in segments:
        if len(words) == 2 and words[0] == "cd":
            target = os.path.join(cwd, os.path.expanduser(words[1]))
            cwd = target if os.path.isdir(target) else cwd
        start = next((i for i in range(len(words)) if words[i:i + 3] == ["gh", "pr", "merge"]), None)
        if start is None:
            continue
        # Only GH_REPO: the text is not proof of what ran, so its PATH etc. must not reach our subprocess.
        env = dict(w.split("=", 1) for w in words[:start] if w.startswith("GH_REPO="))
        selector, repo, rest = None, None, iter(words[start + 3:])
        for word in rest:
            short_repo = re.fullmatch(r"-[dmrs]*R=?(.*)", word)  # gh allows -sR a/b and -Ra/b
            if short_repo:
                repo = short_repo[1] or next(rest, None)
            elif word == "--repo":
                repo = next(rest, None)
            elif word.startswith("--repo="):
                repo = word.removeprefix("--repo=")
            elif word in VALUE_FLAGS or re.fullmatch(r"-[dmrs]*[bFtA]", word) or re.fullmatch(r"\d*[<>]+", word):
                next(rest, None)  # the next word is a flag's value or a redirect target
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
    try:
        result = subprocess.run(["git", "-C", start, "rev-parse", "--path-format=absolute", "--git-common-dir"],
                                capture_output=True, text=True, timeout=5)
    except (OSError, subprocess.SubprocessError) as e:
        warn(f"git failed ({type(e).__name__}); logging under {start}")
        return Path(start) / LOG
    common = Path(result.stdout.strip())
    if result.returncode != 0:
        warn(f"git rev-parse exit {result.returncode}; logging under {start}")
    return (common.parent if result.returncode == 0 and common.name == ".git" else Path(start)) / LOG


def logged(path, repo, number):
    try:
        return path.exists() and f'"repo": {json.dumps(repo)}, "pr": {number},' in path.read_text(encoding="utf-8")
    except (OSError, ValueError) as e:
        warn(f"could not read {path} ({type(e).__name__})")
        return False


def record(path, repo, number, todo_ids):
    try:
        if not path.parent.exists():
            path.parent.mkdir(parents=True)
            (path.parent / ".gitignore").write_text("*\n", encoding="utf-8")  # stays untracked in any repo
        line = {"ts": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), "repo": repo, "pr": number,
                "todos": todo_ids}
        with path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(line) + "\n")
    except OSError as e:
        warn(f"could not write {path} ({type(e).__name__})")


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
        try:  # per call: one PR that cannot be checked must not lose the others
            found = just_merged(*call)
        except Exception as e:
            warn(f"{type(e).__name__} while checking a PR; no todo list for it")
            continue
        if found and found not in merged and not logged(path, *found):
            merged.append(found)
    if not merged:
        return
    url = os.environ.get(SERVICES_URL_ENV, "")
    todos = [t for t in configured_todos() if url or "{services_url}" not in t["text"]]
    listed = "\n".join(f"{i}. {t['text'].replace('{services_url}', url)}" for i, t in enumerate(todos, 1))
    names = ", ".join(f"{repo}#{number}" for repo, number in merged)
    context = f"{names} merged. Post-merge todos still open for this merge:\n{listed}"
    # Printed before logging: a log failure must never cost the list.
    print(json.dumps({"hookSpecificOutput": {"hookEventName": "PostToolUse", "additionalContext": context}}),
          flush=True)
    for repo, number in merged:
        record(path, repo, number, [t["id"] for t in todos])


def main():
    try:
        run(json.load(sys.stdin))
    except Exception as e:  # boundary: a hook bug must never surface as a failed merge
        warn(f"{type(e).__name__}; no todo list")  # type only: the message could echo the command
    return 0


if __name__ == "__main__":
    sys.exit(main())
