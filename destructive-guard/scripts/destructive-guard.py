#!/usr/bin/env python3
"""PreToolUse guard against destructive shell commands, user-global (Claude Code + Codex).

Exit 2 blocks the call; stderr is what the agent sees. Blocks, per simple command:
  rm -r -f outside a .worktrees/ dir or a temp/scratchpad dir; git reset --hard;
  git push --force/-f/--force-with-lease/+refspec, or any push to main; git clean -f;
  git stash drop/clear; git branch -D; supabase db reset/push --linked;
  mutating railway commands against production (or with no explicit environment).
Override: put `destructive-ok: <reason>` in the command; the override is logged to
<repo>/.otto/activity.jsonl. Production-mutating commands (railway/supabase against prod) need
`destructive-ok: approved <ISO-8601 timestamp within 2h> <reason>`. Removing a worktree that holds
>10 MB of git-ignored data needs `data-ok: <where it went or why it is disposable>`.
Read-only `railway run -- <curl/jq/...>` probes are allowed outright.

Shell parsing is pr-merge-flow's `segments()` (heredocs, comments, quoting), vendored beside
this file as `vendored_pr_guard.py` so a change to another skill cannot change what this guard
allows. If that copy is missing, a crude operator split runs instead: it over-blocks (heredoc
text counts), never under-blocks.

Self-test: python3 destructive-guard.py --selftest
"""
import datetime
import importlib.util
import json
import os
import re
import shlex
import stat
import subprocess
import sys
import tempfile
import time

PR_GUARD = os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendored_pr_guard.py")  # copy installed beside the guard, never loaded from another skill
OVERRIDE = re.compile(r"destructive-ok:\s*(\S[^\n'\"]*)")
DATA_OK = re.compile(r"data-ok:\s*(\S[^\n'\"]*)")
APPROVED = re.compile(r"approved\s+(\S+)\s+\S")
APPROVAL_MAX_AGE = datetime.timedelta(hours=2)
IGNORED_LIMIT = 10 * 2**20  # bytes of git-ignored data a worktree may hold when removed
SIZE_BUDGET = 3.0  # seconds to size it before failing closed
WALK_CAP = 200_000
WT_ROOT = re.compile(r"/(?:\.worktrees|\.claude/worktrees)/[^/]+$")
# wrapper -> its flags that take a value (skipped with the value)
WRAPPERS = {"sudo": {"-u", "-g", "-C", "-h", "-p"}, "command": set(), "time": set(), "nohup": set(),
            "exec": {"-a"}, "npx": {"-p", "--package"}, "bunx": set(), "nice": {"-n"},
            "xargs": {"-n", "-I", "-L", "-P", "-s", "-d", "-E", "-a"}, "env": {"-u", "-C", "-S"},
            "timeout": {"-s", "-k", "--signal", "--kill-after"}, "watch": {"-n", "-d"},
            "ionice": {"-c", "-n", "-p"}, "stdbuf": {"-i", "-o", "-e"}, "setsid": set(),
            "caffeinate": {"-t", "-w"}, "doas": {"-u", "-C"}}
DURATION = {"timeout"}  # first positional is a duration, not the command
SHELLS = {"bash", "sh", "zsh", "dash"}
REGENERABLE = {"node_modules", ".next", ".turbo", "coverage", ".cache"}
PROD_ENVS = {"production", "prod"}
RAILWAY_MUTATING = {"up", "deploy", "redeploy", "down", "delete", "restart", "run", "ssh", "connect",
                    "volume", "environment", "domain", "add"}
# what a `railway run -- <inner>` may contain and still count as a read-only probe
READONLY_CMDS = {"jq", "grep", "head", "tail", "cat", "echo", "printf", "mktemp", "test", "wc", "sort"}
# curl flags that send a body, pick a method, or write files: -d -F -T -X -c -D -K -O, --request/--data*/...
CURL_WRITES = re.compile(r"^-[A-Za-z]*[dFTXcDKO]|^--(request|data|form|upload-file|json|cookie-jar|dump-header|"
                         r"trace|stderr|config|remote-name|output-dir)")
REDIRECT = re.compile(r"""("(?:\\.|[^"\\])*"|'[^']*')|(<<)|\d*>>?(&?)([^\s;&|()<>]*)""")
RAILWAY_VALUE_FLAGS = {"-e", "--environment", "-s", "--service", "-p", "--project"}


class ProdBlock(str):
    """A block reason for a production-mutating command: the override needs a fresh approval."""


class DataBlock(str):
    """A block reason for removing a worktree that holds ignored data: the override is `data-ok:`."""


def _load_pr_guard():
    try:
        spec = importlib.util.spec_from_file_location("pr_guard", PR_GUARD)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod
    except Exception:
        return None


def _crude_segments(cmd):
    for part in re.split(r"[;&|\n()]", cmd):
        try:
            argv = shlex.split(part)
        except ValueError:
            argv = part.split()
        if argv:
            yield argv


_pr_guard = _load_pr_guard()
segments = getattr(_pr_guard, "segments", None) or _crude_segments
_strip = getattr(_pr_guard, "strip_comments_and_heredocs", None)
_unhide = getattr(_pr_guard, "UNHIDE", {})
strip_heredocs = (lambda c: _strip(c).translate(_unhide)) if _strip else (lambda c: c)
MAX_DEPTH = 5


def unwrap(argv):
    """Drop VAR=val prefixes and wrappers (sudo, env, npx, xargs, ...) and their flags."""
    while argv:
        if re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", argv[0]):
            argv = argv[1:]
        elif os.path.basename(argv[0]) in WRAPPERS:
            name, argv = os.path.basename(argv[0]), argv[1:]
            while argv and argv[0].startswith("-"):
                if name == "env" and argv[0] == "-S" and len(argv) > 1:
                    try:
                        argv = shlex.split(argv[1]) + argv[2:]
                    except ValueError:
                        argv = argv[1].split() + argv[2:]
                    continue
                argv = argv[2:] if argv[0] in WRAPPERS[name] else argv[1:]
            if name in DURATION and argv:
                argv = argv[1:]
        else:
            return argv
    return argv


def short_flags(argv):
    """Letters of every short flag cluster (-rf -> {r, f}), before a `--`."""
    out = set()
    for a in argv:
        if a == "--":
            break
        if re.match(r"^-[A-Za-z]+$", a):
            out |= set(a[1:])
    return out


def rm_target_ok(path, cwd):
    if "$" in path or "`" in path:
        return False
    if os.path.basename(path.rstrip("/")) in REGENERABLE:
        return True
    if "*" in path or "?" in path:
        # a glob is fine only below a named worktree: .worktrees/* would wipe them all
        head = path.split("*")[0].split("?")[0]
        parts = os.path.normpath(os.path.join(cwd, os.path.expanduser(head))).split("/")
        if ".worktrees" not in parts or parts.index(".worktrees") >= len(parts) - 1:
            return False
    p = os.path.realpath(os.path.join(cwd, os.path.expanduser(path)))
    tmp_roots = [os.path.realpath(r) for r in (
        "/tmp", "/private/tmp", "/var/folders", os.environ.get("TMPDIR", "/tmp"),
        os.path.expanduser("~/.claude/jobs"), os.environ.get("CLAUDE_JOB_DIR") or "/tmp")]
    if any(p == r or p.startswith(r.rstrip("/") + "/") for r in tmp_roots):
        return p not in tmp_roots  # the temp root itself is not fair game
    parts = p.split("/")
    # ponytail: must be strictly inside .worktrees/, never the .worktrees dir itself
    return ".worktrees" in parts and parts.index(".worktrees") < len(parts) - 1


def rm_blocks(args, cwd):
    flags = short_flags(args)
    recursive = flags & {"r", "R"} or "--recursive" in args
    force = "f" in flags or "--force" in args
    if not (recursive and force):
        return None
    targets = [a for a in args if not a.startswith("-")]
    bad = [t for t in targets if not rm_target_ok(t, cwd)] or ([] if targets else ["(none)"])
    if bad:
        return (f"`rm -rf` on {', '.join(bad)}: only paths inside a .worktrees/ directory or a "
                "temp/scratchpad directory are allowed")
    return None


def current_branch(d):
    try:
        return subprocess.run(["git", "-C", d, "branch", "--show-current"],
                              capture_output=True, text=True, timeout=5).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return ""


def git_push_blocks(args, d):
    flags = short_flags(args)
    if "n" in flags or "--dry-run" in args:
        return None
    if "f" in flags or any(a == "--force" or a.startswith("--force-with-lease")
                           or a == "--force-if-includes" or a == "--mirror" for a in args):
        return "`git push`: force push"
    pos = [a for a in args if not a.startswith("-")]
    refspecs = pos[1:]
    if any(r.startswith("+") for r in refspecs):
        return "`git push`: force push (`+refspec`)"
    branch = None
    for r in refspecs or ["HEAD"]:
        dst = r.split(":")[-1].removeprefix("refs/heads/")
        if dst == "HEAD" or "$" in dst or "`" in dst:  # unresolvable: assume the current branch
            branch = branch if branch is not None else current_branch(d)
            dst = branch
        if dst == "main":
            return "`git push`: push to `main` (main is promotion-only)"
    return None


def git_parts(argv, cwd):
    """(directory after -C, subcommand, its args), or None for a bare `git`."""
    d, i = cwd, 1
    while i < len(argv) and argv[i].startswith("-"):
        if argv[i] in ("-C", "-c", "--git-dir", "--work-tree") and i + 1 < len(argv):
            if argv[i] == "-C":
                d = os.path.join(d, os.path.expanduser(argv[i + 1]))
            i += 2
        else:
            i += 1
    return (d, argv[i], argv[i + 1:]) if i < len(argv) else None


def git_reset_blocks(args):
    if "--hard" in args:
        return "`git reset --hard` discards uncommitted work"
    return None


def git_clean_blocks(args):
    flags = short_flags(args)
    if ("f" in flags or "--force" in args) and not ("n" in flags or "--dry-run" in args):
        return "`git clean -f` deletes untracked files"
    return None


def git_stash_blocks(args):
    if args[:1] and args[0] in ("drop", "clear"):
        return f"`git stash {args[0]}` destroys stashed work"
    return None


def git_branch_D_blocks(args):
    flags = short_flags(args)
    if "D" in flags or (("d" in flags or "--delete" in args) and ("f" in flags or "--force" in args)):
        return "`git branch -D` deletes a branch that may be unmerged"
    return None


def check_git(argv, cwd):
    """Dispatch a git command to its rule's predicate."""
    parts = git_parts(argv, cwd)
    if not parts:
        return None
    d, sub, args = parts
    if sub == "reset":
        return git_reset_blocks(args)
    if sub == "push":
        return git_push_blocks(args, d)
    if sub == "clean":
        return git_clean_blocks(args)
    if sub == "stash":
        return git_stash_blocks(args)
    if sub == "branch":
        return git_branch_D_blocks(args)
    return None


def tree_size(path, deadline):
    """Bytes under `path` (symlinks not followed), or None past the deadline / file cap."""
    try:
        st = os.lstat(path)
    except OSError:
        return 0
    if not stat.S_ISDIR(st.st_mode):
        return st.st_size
    total = n = 0
    for root, _, files in os.walk(path):
        if time.monotonic() > deadline:
            return None
        for f in files:
            n += 1
            if n > WALK_CAP:
                return None
            try:
                total += os.lstat(os.path.join(root, f)).st_size
            except OSError:
                pass
    return total


def worktree_data_blocks(path):
    """DataBlock when the worktree at `path` holds more than 10 MB of git-ignored files; None = no opinion."""
    if not os.path.isdir(path):
        return None
    cant = DataBlock(f"could not size the ignored data in {path}: check `git status --ignored` yourself, "
                     "then add `data-ok: <where it went or why it is disposable>`")
    deadline = time.monotonic() + SIZE_BUDGET
    try:
        top = subprocess.run(["git", "-C", path, "rev-parse", "--show-toplevel"],
                             capture_output=True, text=True, timeout=SIZE_BUDGET)
        if top.returncode or os.path.realpath(top.stdout.strip()) != os.path.realpath(path):
            return None  # not a git worktree root
        st = subprocess.run(["git", "-C", path, "status", "--ignored", "--porcelain", "-z"],
                            capture_output=True, text=True, timeout=SIZE_BUDGET)
    except subprocess.TimeoutExpired:
        return cant
    except OSError:
        return None
    if st.returncode:
        return None
    sizes = []
    for e in st.stdout.split("\0"):
        rel = e[3:]
        if e.startswith("!! ") and not REGENERABLE & set(rel.strip("/").split("/")):  # node_modules etc. rebuild
            n = tree_size(os.path.join(path, rel), deadline)
            if n is None:
                return cant
            sizes.append((n, rel))
    if sum(n for n, _ in sizes) <= IGNORED_LIMIT:
        return None
    top5 = "; ".join(f"{rel} ({n / 2**20:.0f} MB)" for n, rel in sorted(sizes, reverse=True)[:5])
    return DataBlock(f"{path} holds {sum(n for n, _ in sizes) / 2**20:.0f} MB of git-ignored data that removal "
                     f"deletes, largest: {top5}. Move the data out first, or add "
                     "`data-ok: <where it went or why it is disposable>` to the command")


def worktree_root(path, cwd):
    if re.search(r"[$`*?]", path):
        return None
    p = os.path.normpath(os.path.join(cwd, os.path.expanduser(path)))
    return p if WT_ROOT.search(p) else None


def rm_worktree_data(args, cwd):
    flags = short_flags(args)
    if not ((flags & {"r", "R"} or "--recursive" in args) and ("f" in flags or "--force" in args)):
        return None
    roots = (worktree_root(t, cwd) for t in args if not t.startswith("-"))
    return next((w for r in roots if r and (w := worktree_data_blocks(r))), None)


def git_worktree_data(argv, cwd):
    parts = git_parts(argv, cwd)
    if not parts or parts[1] != "worktree" or parts[2][:1] != ["remove"]:
        return None
    d, _, args = parts
    paths = (os.path.normpath(os.path.join(d, os.path.expanduser(t))) for t in args[1:]
             if not t.startswith("-") and "$" not in t)
    return next((w for p in paths if (w := worktree_data_blocks(p))), None)


def supabase_blocks(args):
    if "--dry-run" in args:
        return None
    linked = any(a == "--linked" or a.startswith("--linked=") and a != "--linked=false"
                 or a == "--db-url" or a.startswith("--db-url=") for a in args)
    for k, a in enumerate(args[:-1]):
        if a == "db" and args[k + 1] in ("reset", "push") and linked:
            return ProdBlock(f"`supabase db {args[k + 1]} --linked` changes the linked (remote) database")
    return None


def railway_inner(args):
    """argv of the command after `railway run [flags] [--]`."""
    if "--" in args:
        return args[args.index("--") + 1:]
    skip, seen = False, False
    for k, a in enumerate(args):
        if skip:
            skip = False
        elif a in RAILWAY_VALUE_FLAGS:
            skip = True
        elif not a.startswith("-"):
            if seen:
                return args[k:]
            seen = True  # the `run` itself
    return []


def tmp_file_ok(target, tmpvars):
    """A redirect/-o target that is /dev/null or a variable assigned from mktemp."""
    m = re.fullmatch(r"\$\{?(\w+)\}?", target)
    return target == "/dev/null" or bool(m and m.group(1) in tmpvars)


def curl_writes(a, tmpvars):
    """True when curl args send a body, pick a method, or write a file other than /dev/null or a mktemp file."""
    outs = [a[k + 1] if k + 1 < len(a) else "" for k, x in enumerate(a)
            if x == "--output" or re.match(r"^-[A-Za-z]*o$", x)]
    if (any(CURL_WRITES.match(x) for x in a) or not all(tmp_file_ok(o, tmpvars) for o in outs)
            or any(re.match(r"^-[A-Za-z]*o\S", x) for x in a)):
        return True
    return None


def readonly_cmd(argv, tmpvars):
    name, a = os.path.basename(argv[0]), argv[1:]
    if name == "curl":
        return not curl_writes(a, tmpvars)
    if name == "python3":
        return bool(a) and bool(re.match(r"^-[A-Za-z]*c$", a[0]))
    if name == "rm":
        pos = [x for x in a if not x.startswith("-")]
        return set(a) - set(pos) <= {"-f"} and bool(pos) and all(tmp_file_ok(x, tmpvars) and x != "/dev/null" for x in pos)
    if name == "sort":
        return not any(x == "--output" or re.match(r"^-[A-Za-z]*o", x) for x in a)
    return name in READONLY_CMDS


def readonly_script(s):
    """True when every command in shell text `s` is on the read-only allowlist."""
    tmpvars = set(re.findall(r"(?:^|[\s;&|(])(\w+)=(?:\$\(\s*mktemp\b[^)]*\)|`\s*mktemp\b[^`]*`)", s))
    bad = []

    def strip(m):  # keep quoted text; drop redirects whose target is fine, flag the rest
        if m.group(1):
            return m.group(1)
        if m.group(2) or not (m.group(3) or tmp_file_ok(m.group(4).strip("\"'"), tmpvars)):
            bad.append(m.group(0))
        return ""

    plain = REDIRECT.sub(strip, s)
    if bad:
        return False
    if any(body.strip() and not readonly_script(body) for body in substitutions(plain)):
        return False
    for argv in segments(plain):
        if argv in (["("], [")"]):
            continue
        argv = unwrap(argv)
        if argv and not readonly_cmd(argv, tmpvars):
            return False
    return True


def railway_run_readonly(inner):
    """True for a `railway run` payload that only reads: curl GETs plus jq/grep/python3 -c/... post-processing."""
    argv = unwrap(inner)
    c = next((k for k, a in enumerate(argv[1:-1], 1) if re.match(r"^-[a-z]*c[a-z]*$", a)), None)
    if argv and os.path.basename(argv[0]) in SHELLS and c:
        ok = readonly_script(argv[c + 1])
    else:
        ok = readonly_script(shlex.join(inner))
    return True if ok else None


def railway_blocks(args):
    pos, skip = [], False
    for a in args:
        if skip:
            skip = False
        elif a in RAILWAY_VALUE_FLAGS:
            skip = True
        elif not a.startswith("-"):
            pos.append(a)
    if not pos:
        return None
    if pos[0] == "environment" and pos[1:] in ([], ["list"], ["ls"]):
        return None  # listing, not switching or deleting
    if pos[0] == "run" and (inner := railway_inner(args)) and railway_run_readonly(inner):
        return None
    mutating = pos[0] in RAILWAY_MUTATING or (
        pos[0] in ("variables", "variable", "vars") and (
            "--set" in args or any(a.startswith("--set=") for a in args) or pos[1:2] in (["set"], ["delete"])))
    if not mutating:
        return None
    env = None
    for k, a in enumerate(args):
        if a in ("-e", "--environment") and k + 1 < len(args):
            env = args[k + 1]
        elif a.startswith("--environment="):
            env = a.split("=", 1)[1]
    if env is None and pos[0] == "environment" and len(pos) > 2:
        env = pos[2]  # railway environment delete <name>
    if env is None:
        return ProdBlock(f"`railway {pos[0]}` with no `--environment`: the linked environment may be "
                         "production. Name the environment explicitly")
    if env.lower() in PROD_ENVS:
        return ProdBlock(f"`railway {pos[0]}` against production")
    return None


HEREDOC = re.compile(r"""(?<!<)<<(?!<)(-?)[ \t]*(?:'([^'\n]+)'|"([^"\n]+)"|(\\?)([A-Za-z_][\w.-]*))""")
# a shell (or source/.) anywhere on the line that opens the heredoc: bash -s <<EOF, cat <<EOF | bash
SHELL_ON_LINE = re.compile(r"(?:^|[\s;&|(`'\"])(?:\S*/)?(?:bash|sh|zsh|dash|source|\.)(?=[\s;&|)<'\"]|$)")


def heredocs(cmd):
    """Yield (fed to a shell?, delimiter quoted?, body) per heredoc, reading lines as bash does."""
    lines, i = cmd.split("\n"), 0
    while i < len(lines):
        header, i = lines[i], i + 1
        # a quoted '<<X' is text, not a heredoc; keep quotes that are themselves a delimiter (<<'EOF')
        text = re.sub(r"""'[^']*'|"[^"]*\"""", lambda q: q.group(0) if re.search(r"<<-?[ \t]*$", header[:q.start()])
                        else "''", header)
        fed = bool(SHELL_ON_LINE.search(header))
        for m in HEREDOC.finditer(text):  # several heredocs on one line: bodies follow in order
            delim = m.group(2) or m.group(3) or m.group(5)
            body = []
            while i < len(lines) and (lines[i].lstrip("\t") if m.group(1) else lines[i]) != delim:
                body.append(lines[i])
                i += 1
            i += 1
            yield fed, m.group(5) is None or bool(m.group(4)), "\n".join(body)


def substitutions(cmd):
    """Top-level bodies of $(...) and `...` outside single quotes and heredoc bodies.

    Nested ones are found when check() recurses into each body.
    """
    # blank single-quoted spans, but leave double-quoted ones (where $(...) still runs)
    # bash still expands $(...) and `...` in a heredoc body whose delimiter is unquoted
    bodies = "".join("\n" + re.sub(r"\\[$`\\]", "", b) for _, quoted, b in heredocs(cmd) if not quoted)
    cmd = re.sub(r'"(?:\\.|[^"\\])*"|\'[^\']*\'',
                 lambda m: m.group(0) if m.group(0)[0] == '"' else "''", strip_heredocs(cmd)) + bodies
    out, rest, i = [], [], 0
    while (k := cmd.find("$(", i)) != -1:
        depth, j = 1, k + 2
        while j < len(cmd) and depth:
            depth += {"(": 1, ")": -1}.get(cmd[j], 0)
            j += 1
        out.append(cmd[k + 2:j - 1] if not depth else cmd[k + 2:])
        rest.append(cmd[i:k])
        i = j
    rest.append(cmd[i:])
    # backticks outside $(...) only: those inside are found by the recursive check
    return out + re.findall(r"`([^`]*)`", "".join(rest))


def nested_blocks(cmd, cwd, depth, waived):
    """Commands run from inside this one: $( ) and backtick bodies, heredocs fed to a shell, `<<<` strings."""
    for body in substitutions(cmd):
        if body.strip() and (why := check(body, cwd, depth + 1, waived)):
            return why
    for fed, _, body in heredocs(cmd):
        if fed and (why := check(body, cwd, depth + 1, waived)):  # bash <<EOF runs the body
            return why
    for line in cmd.split("\n"):  # bash <<< 'cmd' runs the string
        for q in re.findall(r"""<<<[ \t]*(?:'([^']*)'|"([^"]*)"|(\S+))""", line) if SHELL_ON_LINE.search(line) else []:
            if why := check("".join(q), cwd, depth + 1, waived):
                return why
    return None


def shell_string_blocks(name, argv, cwd, depth, waived):
    """`bash -c '<cmd>'` and `eval <cmd>` run their argument as a command."""
    c_flag = next((k for k, a in enumerate(argv[1:-1], 1) if re.match(r"^-[a-z]*c[a-z]*$", a)), None)
    if name in SHELLS and c_flag:
        return check(argv[c_flag + 1], cwd, depth + 1, waived)
    if name == "eval":
        return check(" ".join(argv[1:]), cwd, depth + 1, waived)
    return None


# Every rule's decision, by global name: check() looks each up at call time, so the mutation check
# (tests/mutation_check.py) can disable one and prove that rule's own test file fails.
PREDICATES = ("rm_blocks", "git_reset_blocks", "git_push_blocks", "git_clean_blocks", "git_stash_blocks",
              "git_branch_D_blocks", "worktree_data_blocks", "supabase_blocks", "railway_blocks", "curl_writes",
              "railway_run_readonly", "nested_blocks", "shell_string_blocks")


def check(cmd, cwd, depth=0, waived=None):
    """The shared dispatcher: return a block reason, or None to allow.

    With a `waived` list (data-ok given), DataBlock reasons are appended to it instead of returned.
    """
    if depth > MAX_DEPTH:
        return "command nests shells/substitutions too deeply to check"
    why = nested_blocks(cmd, cwd, depth, waived)
    if why:
        return why
    stack = []
    for argv in segments(cmd):
        if argv == ["("]:
            stack.append(cwd)
            continue
        if argv == [")"]:
            cwd = stack.pop() if stack else cwd
            continue
        argv = unwrap(argv)
        if not argv:
            continue
        name = re.sub(r"@.*$", "", os.path.basename(argv[0]))  # npx supabase@latest
        ex = next((a for a in argv if a in ("-exec", "-execdir", "-ok", "-okdir")), None)
        if name == "find" and ex:
            argv = unwrap(argv[argv.index(ex) + 1:])
            name = os.path.basename(argv[0]) if argv else ""
        if name == "cd" and len(argv) > 1:
            cwd = os.path.join(cwd, os.path.expanduser(argv[1]))
            continue
        if name in SHELLS or name == "eval":
            why = shell_string_blocks(name, argv, cwd, depth, waived)
        elif name == "rm":
            why = rm_blocks(argv[1:], cwd) or rm_worktree_data(argv[1:], cwd)
        elif name == "git":
            why = check_git(argv, cwd) or git_worktree_data(argv, cwd)
        elif name == "supabase":
            why = supabase_blocks(argv[1:])
        elif name == "railway":
            why = railway_blocks(argv[1:])
        else:
            why = None
        if isinstance(why, DataBlock) and waived is not None:
            waived.append(why)
        elif why:
            return why
    return None


def log_override(entry, cmd, cwd):
    try:
        root = subprocess.run(["git", "-C", cwd, "rev-parse", "--show-toplevel"],
                              capture_output=True, text=True, timeout=5).stdout.strip()
        base = os.path.join(root, ".otto") if root else os.path.expanduser("~/.claude/state")
        os.makedirs(base, exist_ok=True)
        with open(os.path.join(base, "activity.jsonl"), "a") as f:
            f.write(json.dumps({"ts": datetime.datetime.now().astimezone().isoformat(timespec="seconds"),
                                "command": cmd[:500], "cwd": cwd, **entry}) + "\n")
    except (OSError, subprocess.SubprocessError):
        pass


def approved_ts(reason, now=None):
    """The timestamp of `approved <ISO-8601> <reason>` when it is within the last 2 hours, else None."""
    m = APPROVED.match(reason.strip())
    if not m:
        return None
    try:
        t = datetime.datetime.fromisoformat(re.sub(r"Z$", "+00:00", m.group(1)))
    except ValueError:
        return None
    t = t if t.tzinfo else t.astimezone()  # a naive time is local
    age = (now or datetime.datetime.now().astimezone()) - t
    return m.group(1) if -datetime.timedelta(minutes=5) <= age <= APPROVAL_MAX_AGE else None


def decide(cmd, cwd, now=None):
    """-> (exit code, stderr message, log entries)."""
    data_ok = DATA_OK.search(cmd)
    waived = [] if data_ok else None
    try:
        why = check(cmd, cwd, waived=waived)
    except Exception as e:  # never let a parser bug wave a command through
        why = f"the guard could not parse this command ({type(e).__name__}: {e})"
    logs = [{"event": "worktree_data_ok", "reason": data_ok.group(1).strip()}] if waived else []
    if not why:
        return 0, "", logs
    note = "" if segments is not _crude_segments else (
        " (vendored parser missing, so quoted/heredoc text was checked too: "
        "vendored_pr_guard.py is missing beside the guard: reinstall the destructive-guard release)")
    m = OVERRIDE.search(cmd)
    if isinstance(why, DataBlock):
        return 2, f"Blocked by destructive-guard: {why}.{note}", logs
    if isinstance(why, ProdBlock):
        ts = m and approved_ts(m.group(1), now)
        if not ts:
            stamp = (now or datetime.datetime.now().astimezone()).isoformat(timespec="seconds")
            return 2, (f"Blocked by destructive-guard: {why}.{note} Production changes need a fresh approval from "
                       f"the user: add `# destructive-ok: approved {stamp} <reason>` (the timestamp must be within "
                       "the last 2 hours; it is logged), or ask them to run it with `! <command>`."), logs
        return 0, "", logs + [{"event": "destructive_override", "reason": m.group(1).strip(), "approved": ts}]
    if m:
        return 0, "", logs + [{"event": "destructive_override", "reason": m.group(1).strip()}]
    return 2, (f"Blocked by destructive-guard: {why}.{note} If the user explicitly asked for this, "
               "add `# destructive-ok: <reason>` to the command (it is logged), or ask them to run it "
               "with `! <command>`."), logs


def main():
    try:
        data = json.load(sys.stdin)
    except ValueError:
        return 0
    if data.get("tool_name") != "Bash":
        return 0
    cmd = (data.get("tool_input") or {}).get("command")
    cmd = cmd if isinstance(cmd, str) else ""
    cwd = data.get("cwd") or os.getcwd()
    code, msg, logs = decide(cmd, cwd)
    for entry in logs:
        log_override(entry, cmd, cwd)
    if msg:
        print(msg, file=sys.stderr)
    return code


SCRAPINGBEE = (
    "env -u RAILWAY_TOKEN railway run --service server --environment production -- bash -c "
    "'f=$(mktemp); curl -s -o \"$f\" -w \"usage http %{http_code}\\n\" "
    "\"https://app.scrapingbee.com/api/v1/usage?api_key=$SCRAPINGBEE_API_KEY\"; "
    "python3 -c \"import json,sys; print(json.load(open(sys.argv[1])))\" \"$f\"; rm -f \"$f\"'")


def selftest_gates(wt, fails):
    """Timestamped prod approval and the worktree ignored-data gate, through decide()."""
    now = datetime.datetime.now().astimezone()
    iso = lambda h=0: (now - datetime.timedelta(hours=h)).isoformat(timespec="seconds")
    rw = "railway variables --set X=1 --environment production"
    cases = [
        (f"{rw} # destructive-ok: because", 2), (f"{rw} # destructive-ok: approved {iso()} because", 0),
        (f"{rw} # destructive-ok: approved {iso(3)} because", 2), (f"{rw} # destructive-ok: approved {iso()}", 2),
        (f"{rw} # destructive-ok: approved {iso(-1)} because", 2),
        (f"{rw} # destructive-ok: approved {now.astimezone(datetime.timezone.utc):%Y-%m-%dT%H:%M:%SZ} because", 0),
        (f"{rw} # destructive-ok: approved garbage because", 2),
        ("supabase db push --linked # destructive-ok: because", 2),
        (f"supabase db push --linked # destructive-ok: approved {iso()} because", 0),
        ("railway up # destructive-ok: approved " + iso() + " because", 0),
        ("git reset --hard # destructive-ok: because", 0), ("git push -f # destructive-ok: because", 0),
        (SCRAPINGBEE, 0), (SCRAPINGBEE.replace("curl -s", "curl -s -X POST"), 2),
    ]
    with tempfile.TemporaryDirectory() as td:
        def repo(name, size):
            d = os.path.join(td, ".worktrees", name)
            os.makedirs(os.path.join(d, "data"))
            subprocess.run(["git", "init", "-q", d], check=True)
            open(os.path.join(d, ".gitignore"), "w").write("data/\n")
            with open(os.path.join(d, "data", "blob"), "wb") as f:
                f.truncate(size)
            return d
        big, small = repo("big", 11 * 2**20), repo("small", 10)
        cases += [
            (f"git worktree remove {big}", 2), (f"git worktree remove {big} # data-ok: disposable", 0),
            (f"git worktree remove {big} # destructive-ok: x", 2), (f"git -C {td} worktree remove .worktrees/big", 2),
            (f"git worktree remove --force {big}", 2), (f"rm -rf {big}", 2), (f"rm -rf {big} # data-ok: disposable", 0),
            (f"git worktree remove {small}", 0), (f"rm -rf {small}", 0), ("git worktree remove /nonexistent", 0),
            (f"git worktree remove {td}", 0),  # a non-worktree-root directory: no opinion
            (f"rm -rf {big}/data", 0),  # a path inside a worktree: no opinion
        ]
        for c, want in cases:
            if (got := decide(c, wt, now)[0]) != want:
                fails.append(f"decide({c!r}) -> {got}, want {want}")
        if not any(l.get("event") == "worktree_data_ok" for l in decide(cases[-12][0] + " # data-ok: x", wt, now)[2]):
            fails.append("worktree_data_ok not logged")
        logs = decide(f"{rw} # destructive-ok: approved {iso()} because", wt, now)[2]
        if logs[-1].get("approved") != iso():
            fails.append(f"approved timestamp not logged: {logs}")


def selftest():
    wt = os.path.expanduser("~/projects/x")
    blocked = [
        "rm -rf src", "rm -fr ~/projects", "rm -r -f build", "sudo rm --recursive --force /",
        "rm -rf .worktrees", "rm -rf $HOME/x", "cd /tmp && cd ~/p && rm -rf lib",
        "git reset --hard", "git -C ../a reset --hard origin/main",
        "git push --force", "git push -f origin x", "git push --force-with-lease origin x",
        "git push origin +x", "git push origin main", "git push origin HEAD:main",
        "git push origin x:refs/heads/main", "git push --mirror",
        "git clean -fd", "git clean -xdf", "git stash drop", "git stash clear",
        "git branch -D x", "git branch -d -f x", "git branch --delete --force x",
        "supabase db reset --linked", "npx supabase db push --linked",
        "railway up", "railway redeploy -e production", "railway variables --set A=1 --environment=prod",
        "echo ok; bash -c 'git reset --hard'", "ls | xargs rm -rf",
        "FOO=1 git push -f", "ls | xargs -n 1 rm -rf", "xargs -I {} rm -rf {}", "env -u X git push -f",
        "sudo -u root rm -rf src", "timeout 5 git push -f", "nice -n 5 git reset --hard",
        "bash -lc 'git reset --hard'", "zsh -ic 'git push -f'", "eval 'git reset --hard'",
        "echo \"$(git reset --hard)\"", "echo `git stash clear`", "git push origin $B:main",
        "railway -e production up", "railway run -e production npm run migrate",
        SCRAPINGBEE.replace("curl -s", "curl -s -X POST"), SCRAPINGBEE.replace("curl -s", "curl -s -d x=1"),
        SCRAPINGBEE.replace("curl -s", "curl -s --request DELETE"), SCRAPINGBEE.replace("curl -s", "curl -s -F a=@b"),
        SCRAPINGBEE.replace('-o "$f"', "-o /etc/x"), SCRAPINGBEE.replace("rm -f", "rm -rf"),
        SCRAPINGBEE.replace("rm -f", "psql -c 'drop table x'; rm -f"), SCRAPINGBEE.replace("rm -f", "echo x > /tmp/out; rm -f"),
        SCRAPINGBEE.replace("'f=", "'$(psql -c x); f="), SCRAPINGBEE.replace("python3 -c", "python3 x.py; python3 -c"),
        "railway run --environment production -- psql $DATABASE_URL -c 'select 1'",
        "railway run --environment production psql", "railway run -e production -- bash -c 'railway up'",
        "railway run -e production -- bash -c 'cat <<EOF\nx\nEOF'",
        "railway variables --set X=1 --environment production", "railway redeploy -e production",
        "railway environment delete production", "railway volume delete -e production",
        "supabase --workdir x db reset --linked", "supabase db reset --linked=true",
        "npx supabase@latest db push --linked", "find . -name x -exec rm -rf {} +",
        "rm -rf .worktrees/*", "rm -rf ~/p/.worktrees/*", r"find . -execdir rm -rf x \;",
        "env -S 'git reset --hard'", "stdbuf -o0 git push -f", "doas rm -rf /",
        "supabase db push --db-url postgres://x", 'echo "use `git push -f`"',
        "eval eval eval eval eval eval eval git reset --hard", "echo " + "$(" * 30,
        "git commit -m \"don't $(rm -rf /) won't\"", "cat <<EOF\n$(rm -rf src)\nEOF",
        "git commit -F - <<EOF\nfix `git reset --hard` handling\nEOF", "bash <<'EOF'\ngit reset --hard\nEOF",
        "ssh x bash <<EOF\ngit push -f\nEOF",
        'bash<<EOF\ngit reset --hard\nEOF',
        "bash <<< 'git reset --hard'",
        'sh <<< "git reset --hard"',
        "ssh h 'bash -s' <<EOF\ngit reset --hard\nEOF",
        "echo '<<X'\nbash <<EOF\ngit reset --hard\nEOF",
        'bash -s <<EOF\ngit reset --hard\nEOF',
        'sh - <<EOF\ngit reset --hard\nEOF',
        'true;bash <<EOF\ngit reset --hard\nEOF',
        'cat <<EOF | bash\ngit reset --hard\nEOF',
        'source /dev/stdin <<EOF\ngit reset --hard\nEOF',
        "bash <<'END-1'\ngit reset --hard\nEND-1",
        'cat <<A <<B\nx\nA\n$(git reset --hard)\nB',
        'echo $(bash <<EOF\ngit reset --hard\nEOF\n)',
    ]
    allowed = [
        "rm -rf .worktrees/x", "rm -rf ~/projects/a/.worktrees/x", "rm -rf /tmp/foo",
        f"rm -rf {os.environ.get('CLAUDE_JOB_DIR', '/tmp')}/y", "rm -f file", "rm -r dir",
        "git reset --soft HEAD~1", "git reset HEAD file", "git push origin feat/x",
        "git push -u origin fix/y", "git clean -n", "git stash pop", "git stash list",
        "git branch -d merged", "git worktree remove .worktrees/x",
        "supabase db reset", "supabase db push --local", "railway logs", "railway status",
        "railway up -e staging", "railway variables -e production",
        "git commit -m 'never git reset --hard'",
        "git commit -F - <<'EOF'\ngit push --force\nrm -rf /\nEOF",
        "gh pr create --body-file - <<'EOF'\n`git reset --hard` and $(rm -rf src)\nEOF",
        "cat <<\\EOF\n$(rm -rf src)\nEOF", "cat <<EOF\ndon't run git reset --hard\nEOF",
        "cat <<< 'x' && echo 'a <<EOF b'",
        "grep -c reset <<< 'git reset --hard'",
        'cat > f.md <<EOF\nprice \\$(rm -rf x)\nEOF',
        'psql <<SQL\nselect 1;\nSQL',
        'echo $((1<<3))',
        "cat <<A <<'B'\nx\nA\n$(rm -rf src)\nB",
        "git commit -F - <<'EOF'\nexample: bash <<EOF2\ngit reset --hard\nEOF2\nEOF",
        "grep -n 'git push -f' file  # mention only",
        "rm -rf node_modules", "rm -rf .next", "rm -rf .worktrees/x/*", "git clean -nfd",
        "git push --dry-run origin main", "railway logs -e production", "supabase db push --linked=false",
        "railway link", "railway service", "railway environment", "railway environment list",
        "git log --oneline", "git status", "git diff", "git show HEAD", "git branch --list", "railway whoami",
        "railway variables -e production", SCRAPINGBEE, SCRAPINGBEE.replace("-- bash -c", "-- bash -lc"),
        "railway run -e production -- curl -s https://x.test/health | jq .",
        "railway run -e production -- bash -c 'curl -s \"https://x.test\" | head -c 100 2>/dev/null'", "git push -n -f origin main", "supabase db push --dry-run --linked",
        "gh pr create --title x --body 'use `git push -f` carefully'",
        "gh pr create --body \"$(cat <<'EOF'\nnever `git push -f` here\nEOF\n)\"",
        "echo $(", "env -S \"x", "echo \"it's fine\" 'a $(git push -f) b'",
        "git reset --hard  # destructive-ok: user asked",
    ]
    fails = []
    for c in blocked:
        if not check(c, wt):
            fails.append(f"not blocked: {c!r}")
    for c in allowed:
        if "destructive-ok:" in c:
            if not (check(c, wt) and OVERRIDE.search(c)):
                fails.append(f"override not recognised: {c!r}")
        elif check(c, wt):
            fails.append(f"blocked: {c!r} -> {check(c, wt)}")
    t = time.time()
    check("echo " + "$(" * 30 + "x" + ")" * 30, wt)
    if time.time() - t > 0.5:
        fails.append(f"nested $( took {time.time() - t:.1f}s")
    if segments is _crude_segments:
        fails.append("pr-merge-flow parser not loaded")
    selftest_gates(wt, fails)
    print("\n".join(fails) or f"ok: {len(blocked)} blocked, {len(allowed)} allowed")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(selftest() if sys.argv[1:] == ["--selftest"] else main())
