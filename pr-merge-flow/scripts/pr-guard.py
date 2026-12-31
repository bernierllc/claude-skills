#!/usr/bin/env python3
"""PreToolUse guard for PR discipline. Exit 2 blocks the tool call; the stderr
text is what the agent sees.

1. No base sync into a mergeable PR. `git merge|pull|rebase <base>` on a branch
   whose open PR GitHub already reports as mergeable restarts CI and review for
   nothing. Allowed when the PR is DIRTY (a real conflict) or BEHIND (the base
   requires up-to-date branches), and whenever there is no open PR or GitHub
   can't be asked. Override when a specific base commit is genuinely needed:
   add a `# sync-base: <reason>` comment to the command.
2. PRs open ready for review, never as drafts (`gh pr create --draft`,
   `gh pr ready --undo`), unless aec's `pr_open_mode` setting is `draft`
   (`~/.agents-environment-config/preferences.json`). Unset, unreadable or any
   other value means ready.
3. In a fork with no `gh repo set-default`, `gh pr create` without `-R/--repo`
   targets the UPSTREAM repo (a claude-skills PR landed on anthropics/skills
   this way, 2026-09-28). Blocked until the target is explicit.

4. No ungated merge. `gh pr merge --admin` and `--auto` are always blocked, except the temporary, window-gated
   `--admin` of a ci/ubicloud-runners PR (1.10.0, widened 1.11.0, ask#463; SKILL.md) (Review Gate does not
   re-run on late review/thread events, so auto-merge can land a PR a late P2 should have
   stopped). Every merge pins the reviewed head with `--match-head-commit <sha>` and needs every
   check SUCCESS/SKIPPED/NEUTRAL (PR #325 merged on a CANCELLED check). Fails closed.
   A merge commit into main (`--merge`, a promotion) also needs the pinned head to be the head of no other
   open PR, and check-guard-freshness.py must exit 0 for it on every such merge, whether or not the checks App
   has published on the head (stale_guard). 1.7.0. Sole exception: the INTERIM one-time waiver for
   github.com bernierllc/nevar-api PR 184 (BOOTSTRAP_WAIVER, 1.11.7, expires 2027-01-02, removed after use).
5. No polling: `sleep` plus a `gh pr checks|view|status` / `gh run view|watch|list` query in
   one command. Use `gh pr checks <n> --watch --fail-fast` in the background instead.
6. No Codex mention in a posted comment (`gh pr comment`, `gh issue comment`, `gh pr review`,
   `gh api` fields or `--input`): it spends Matt's Codex quota. Later heads get a fallback review and attestation.
   Override only on Matt's explicit ask: a `# codex-review-ok: <reason>` comment.

Every tool call passes through here, so non-Bash input exits at once.
"""
import base64
import datetime
import json
import os
import re
import shlex
import signal
import subprocess
import sys
import time
from pathlib import Path
from urllib.parse import quote

SYNC_SUBCOMMANDS = {"merge", "pull", "rebase"}
# Anything else, including UNKNOWN, fails open.
MERGEABLE = {"CLEAN", "UNSTABLE", "BLOCKED", "HAS_HOOKS"}
CONTROL_FLAGS = {"--abort", "--continue", "--skip", "--quit", "--edit-todo"}
FLAGS_WITH_VALUE = {"-m", "-F", "-X", "-s", "--message", "--file", "--strategy",
                    "--strategy-option", "--exec", "-x", "--cleanup"}


KEYWORDS = {"do", "then", "else", "elif", "if", "while", "until", "!", "{", "}"}
OPERATORS = set(";&|\n()")
ASSIGN = re.compile(r"[A-Za-z_]\w*=")  # NAME=value prefix
# Words that run a later word as a command. Their options aren't parsed (an env option parser regressed four
# review rounds running): every later word is tried as the command, and it runs in an unknown directory and root.
WRAPPERS = {"env", "sudo", "nice", "timeout", "xargs", "nohup", "time", "exec"}
WRAPPED = "$WRAPPER"  # the cd target segments() gives a command behind a wrapper: dir and root unknown
# Scope markers segments() yields: compared by identity (`is`), never by value, so an argument that splits to
# `)` or `cd $WRAPPER` (`env printf ' )'`) is an ordinary command and can't close or open a real scope.
OPEN, CLOSE, CD_WRAPPED = ["("], [")"], ["cd", WRAPPED]
# Quoted/escaped operator chars are swapped for private-use stand-ins before shlex,
# which drops quoting, so `printf '('` stays an argument; swapped back after.
HIDE = {ord(c): 0xE000 + k for k, c in enumerate(";&|()\n")}
# Raw words (segments(raw=True)) also carry these markers, which UNHIDE drops: a word the hook can't be
# sure it reads as bash does never passes literal().
ANSI = "\uE0FF"  # a $'...' word, which this parser decodes only approximately
UNHIDE = {**{v: k for k, v in HIDE.items()}, ord(ANSI): None}
# The only body-file paths and cd targets the hook resolves: plain characters, no quoting needed, nothing
# the shell rewrites (no ~, $, glob, brace, backslash, newline, zsh `=cmd` / `=(...)`, `<(...)`).
PLAIN = re.compile(r"[A-Za-z0-9_./+,:@%-][A-Za-z0-9_./+,:@%=-]*")


ESCAPED_NEWLINE = "\\" + chr(0xE000 + 5)  # a backslash-newline as strip_comments_and_heredocs emits it (see HIDE)


def word_start(out):
    """True when a `#` after `out` begins a word. The shell deletes backslash-newline before it reads words,
    so one before the `#` is skipped: `echo hi \\<nl># c` has a comment, `echo hi\\<nl>#c` does not."""
    k = len(out)
    while k and out[k - 1] == ESCAPED_NEWLINE:
        k -= 1
    return not k or out[k - 1][-1] in " \t\r\n;&|()"


def strip_comments_and_heredocs(cmd, comments=None):
    """Drop `#` comments and heredoc bodies, keeping the newlines that end them.

    shlex gets both wrong: its comments swallow the newline (and start mid-word),
    and it parses heredoc bodies as shell, so one stray quote hides every later
    command. Bash rules: `#` starts a comment only at the start of an unquoted word.
    Dropped comments are appended to `comments` when given (see shell_comments).

    ponytail: `$(...)`/backtick nesting isn't tracked; a `#` or `<<` inside one is
    treated as top-level. Worst case is a missed or extra block, never a crash.
    """
    out, i, n, quote, pending = [], 0, len(cmd), None, []
    while i < n:
        c = cmd[i]
        if quote:
            out.append(c.translate(HIDE))
            if c == "\\" and quote == '"' and i + 1 < n:
                out.append(cmd[i + 1])
                i += 1
            elif c == quote:
                quote = None
            i += 1
        elif c == "\\" and i + 1 < n:
            out.append("\\" + cmd[i + 1].translate(HIDE))
            i += 2
        elif cmd.startswith("$'", i):
            # ANSI-C quoting, where \' doesn't end the string; shlex has no such mode,
            # so re-emit it double-quoted. ponytail: escapes like \n become the letter.
            m = re.match(r"\$'((?:\\.|[^'\\])*)'", cmd[i:], re.S)
            if not m:
                out.append(c)
                i += 1
                continue
            body = re.sub(r"\\(.)", r"\1", m.group(1), flags=re.S)
            out.append(ANSI + '"' + body.replace("\\", "\\\\").replace('"', '\\"').translate(HIDE) + '"')
            i += m.end()
        elif c in "'\"":
            quote = c
            out.append(c)
            i += 1
        elif c == "#" and word_start(out):
            start = i
            while i < n and cmd[i] != "\n":
                i += 1
            if comments is not None:
                comments.append(cmd[start:i])
        elif cmd.startswith("<<", i) and not cmd.startswith("<<<", i):
            m = re.match(r"""<<(-?)[ \t]*((?:\\.|'[^']*'|"[^"]*"|[^\s;&|()<>'"\\])+)""", cmd[i:])
            if m:
                try:  # the delimiter is the word after quote removal: <<'E'OF and <<E\OF end at EOF
                    delim = "".join(shlex.split(re.sub(r"\$(?=['\"])", "", m.group(2))))
                except ValueError:
                    delim = m.group(2)
                pending.append((delim, bool(m.group(1))))
                out.append(m.group(0))
                i += m.end()
            else:
                out.append(c)
                i += 1
        elif c == "\n" and pending:
            out.append(c)
            lines, j = cmd[i + 1:].split("\n"), i + 1
            for delim, dash in pending:
                for k, line in enumerate(lines):
                    if (line.lstrip("\t") if dash else line) == delim:
                        j += sum(len(x) + 1 for x in lines[:k + 1])
                        lines = lines[k + 1:]
                        break
                else:  # no terminator: keep the rest, so nothing after it goes unchecked
                    break
            pending = []
            i = min(j, n)
        else:
            out.append(c)
            i += 1
    # An unclosed quote hid everything after it; un-hide so the fallback checks it all.
    return "".join(out).translate(UNHIDE) if quote else "".join(out)


def shell_comments(cmd):
    """The command's real shell comments: not quoted text, not heredoc bodies."""
    comments = []
    strip_comments_and_heredocs(cmd, comments)
    return comments


def has_override(cmd, marker):
    """True when a real shell comment carries `# <marker>: <reason>`; the marker inside a quoted
    body or a heredoc is text the command sends, not an override."""
    return any(re.match(rf"#\s*{marker}(?::\s*|\s+)\S", c) for c in shell_comments(cmd))


def shell_tokens(cmd):
    """Shell words and control-operator runs (`&&`, `|&`, `;`, …) in order, or None when shlex can't parse it."""
    lex = shlex.shlex(cmd, posix=True, punctuation_chars=";&|\n()")
    lex.whitespace = " \t\r"
    lex.whitespace_split = True
    lex.commenters = ""
    try:
        return list(lex)
    except ValueError:
        return None


def runs_async(cmd):
    """True when a command joins segments with `&`, `|` or `|&` (a background job or pipeline stage).

    Uses the same tokens as segments(), so quoted text never counts, and `>&`/`&>` redirections
    (`2>&1`, `&>log`) are not operators. Unparseable input counts as async, so callers fail closed.
    """
    toks = shell_tokens(strip_comments_and_heredocs(cmd))
    if toks is None:
        return True
    for i, t in enumerate(toks):
        redirect = t == "&" and ((i and toks[i - 1].endswith(">")) or toks[i + 1:i + 2] and toks[i + 1].startswith(">"))
        if t in ("|", "|&") or (t == "&" and not redirect):
            return True
    return False


def wrapped_words(w):
    """The words a wrapper argument may run: a split string (`env -S 'gh pr merge'`) is split as the shell
    would, and an attached option value (`-Sgh`, `--split-string=gh pr merge`) loses its flag. `\\_` is a separator
    to env -S (`'gh\\_pr\\_merge'`), so it splits too. A real env -S is blocked outright (env_split_string)."""
    w = w.replace("\\_", " ")
    try:
        sp = shlex.split(w)
    except ValueError:
        sp = w.split()
    m = re.fullmatch(r"--[\w-]+=(.+)|-[A-Za-z](.+)", sp[0]) if sp else None
    return [m.group(1) or m.group(2)] + sp[1:] if m else sp


def based(seg):
    """seg with its command word cut to the executable's basename, so `/usr/bin/env` is `env` and
    `/opt/homebrew/bin/gh` is `gh`. Markers (no `/`) come back as the same object."""
    return [seg[0].rsplit("/", 1)[-1] or seg[0]] + seg[1:] if seg and "/" in seg[0] else seg


# A redirection word: an optional fd (or `&`), the operator, and the target when it is attached (`>/dev/null`,
# `2>&1`); group 1 is empty when the target is the next word (`> /dev/null`, `<<< "x"`).
REDIRECT = re.compile(r"(?:\d*|&)(?:>>?|<<<?|<>|>\||[<>]&|<)(.*)", re.S)
FD_DUP = re.compile(r"\d+-?|-")


def join_fd_dups(tokens):
    """shlex splits `2>&1` into `2>`, `&`, `1` (`&` is an operator character): join them back into one word so the
    `&` doesn't end the command and the `1` doesn't start a new one."""
    out = []
    i = 0
    while i < len(tokens):
        t = tokens[i]
        if (re.fullmatch(r"\d*[<>]", t) and i + 2 < len(tokens) and tokens[i + 1] == "&"
                and FD_DUP.fullmatch(tokens[i + 2])):
            out.append(t + "&" + tokens[i + 2])
            i += 3
            continue
        out.append(t)
        i += 1
    return out


def drop_leading_prefixes(argv):
    """argv without the words that come before a command word and don't change it: shell keywords, NAME=value
    assignments and redirections (`>/dev/null gh pr merge …` runs `gh`; so does `2>&1 gh …`)."""
    argv = list(argv)
    while argv:
        m = REDIRECT.fullmatch(argv[0])
        if argv[0] in KEYWORDS or ASSIGN.match(argv[0]):
            argv.pop(0)
        elif m:
            del argv[:1 if m.group(1) else 2]
        else:
            break
    return argv


def segments(cmd, raw=False):
    """Split a shell command into argv lists, one per simple command.

    Tokenizes first, so operators inside quotes stay in their argument and
    backslash-newline continues the command, as in Bash. With raw, words keep their hidden
    characters and markers (see literal).
    """
    cmd = strip_comments_and_heredocs(cmd)
    tokens = shell_tokens(cmd)
    if tokens is None:
        # shlex can't parse it (unbalanced or $'..' quotes): split on every operator
        # character, quoted or not. Over-splitting only means more gets checked.
        tokens = [t for part in re.split(r"([;&|()\n])", cmd)
                  for t in ([part] if part in OPERATORS else part.split())]
    argv = []
    for t in join_fd_dups(tokens) + [";"]:
        if t and set(t) <= OPERATORS:
            # Keywords, NAME=value prefixes and redirections don't change the command; neither does
            # `env [-i] [-u NAME] [NAME=value]`.
            argv = drop_leading_prefixes(argv)
            argv = based(argv)
            # `command [-p] [--] cmd …` runs cmd; `command -v/-V cmd` only looks it up. Only a plain `command`
            # keeps the dir and root known (an option such as -p is outside the allowlist below).
            opted = False
            while argv and argv[0] == "command":
                argv.pop(0)
                while argv and argv[0].startswith("-"):
                    opt, opted = argv.pop(0), True
                    if opt == "--":
                        break
                    if "v" in opt or "V" in opt:
                        argv = []
                argv = based(argv)
            if argv and (argv[0] in WRAPPERS or opted):
                # Every later word may be the command (a false block from trying an argument is the accepted
                # cost). Its dir and root are known only behind `env NAME=value…`; `env -C DIR`/`--chdir[=]DIR`
                # then NAME=value… knows the root, not the dir. Anything else is unknown (WRAPPED): a wrapper
                # name, any option (env -S/-i/-u, sudo -D/-R), a split string with a space in it. i == 0 yields the
                # wrapper itself, so env_split_string sees a top-level `env -S`.
                for i in range(len(argv)):
                    pre = argv[1:i] if argv[0] == "env" and not opted else None
                    d = WRAPPED
                    if pre is not None:
                        m = re.fullmatch(r"-C(.+)|--chdir=(.+)", pre[0]) if pre else None
                        k = 2 if pre[:1] in (["-C"], ["--chdir"]) and len(pre) > 1 else 1 if m else 0
                        if all(ASSIGN.match(a) for a in pre[k:]):
                            d = None if not k else pre[1] if k == 2 else m.group(1) or m.group(2)
                    yield from ([OPEN, ["cd", d] if d != WRAPPED else CD_WRAPPED, based(argv[i:]), CLOSE] if d
                                else [based(argv[i:])])
                    sp = wrapped_words(argv[i])
                    for j in range(len(sp) if sp != argv[i:i + 1] else 0):
                        yield from [OPEN, CD_WRAPPED, based(sp[j:] + argv[i + 1:]), CLOSE]
            elif argv:
                yield argv
            argv = []
            # Subshell bounds go through as their own segments so callers can scope `cd`.
            yield from (OPEN if c == "(" else CLOSE for c in t if c in "()")
        else:
            argv.append(t if raw else t.translate(UNHIDE))


# Any word that may change directory, anywhere in the raw command (over-matching is fine: it only fails closed).
CHDIR = re.compile(r"(?<![\w.-])(?:cd|pushd|popd|chdir)(?![\w.-])")


def literal(word):
    """True when a raw word (segments(raw=True)) is a plain path the shell passes through unchanged."""
    return bool(PLAIN.fullmatch(word))


def walk(cmd, cwd):
    """Yield (dir, argv) for each non-cd segment, tracking `cd DIR` and subshell bounds.

    A dir containing `$` or a backtick can't be resolved statically; it is yielded
    as-is so the caller can refuse or skip it.
    """
    stack = []
    for argv in segments(cmd):
        if argv is OPEN:
            stack.append(cwd)
        elif argv is CLOSE:
            cwd = stack.pop() if stack else cwd
        elif argv[0] in ("cd", "pushd", "popd"):
            # cd [-L|-P [-e]] [-@] [--] dir: the operand is the first non-option word. A bare `cd` ($HOME),
            # `cd -` ($OLDPWD) and pushd/popd (the dir stack) go where the guard can't see: left unresolved.
            d = next((a for a in argv[1:] if not a.startswith("-")), None)
            if argv[0] != "cd":
                d = "$DIRSTACK"
            elif "-" in argv[1:]:
                d = "$OLDPWD"
            elif d is None:
                d = "$HOME"
            cwd = d if "$" in d else os.path.join(cwd, os.path.expanduser(d))
        else:
            yield cwd, argv


def sync_calls(cmd, cwd):
    """Yield (dir, subcommand, refs) for each git merge/pull/rebase that names a ref.

    Tracks `cd DIR` (via walk) and `git -C DIR`.
    """
    for cwd, argv in walk(cmd, cwd):
        if argv[0] != "git":
            continue
        d, i = cwd, 1
        while i < len(argv) and argv[i].startswith("-"):
            if argv[i] == "-C" and i + 1 < len(argv):
                # Behind a wrapper the root is unknown too (`sudo -R /jail git -C /repo`): keep the marker.
                d = (argv[i + 1] if "$" in argv[i + 1] else d + "/" + argv[i + 1] if d.startswith(WRAPPED)
                     else os.path.join(d, os.path.expanduser(argv[i + 1])))
                i += 2
            elif argv[i] == "-c":
                i += 2
            else:
                i += 1
        if i >= len(argv) or argv[i] not in SYNC_SUBCOMMANDS:
            continue
        sub, rest, refs, skip = argv[i], argv[i + 1:], [], False
        if CONTROL_FLAGS & set(rest):
            continue
        for a in rest:
            if skip:
                skip = False
            elif a in FLAGS_WITH_VALUE:
                skip = True
            elif not a.startswith("-"):
                refs.append(a)
        if refs:
            yield d, sub, refs


def names_base(refs, base):
    """True when a ref spells the PR base: bare, refs/heads/, <remote>/ or refs/remotes/<remote>/.

    ponytail: string match, not commit resolution; a local branch named `x/<base>`
    also matches (the block is overridable). Resolve with rev-parse if that bites.
    """
    for r in refs:
        r = r.removeprefix("refs/heads/")
        if r.startswith("refs/remotes/"):
            r = r.removeprefix("refs/remotes/")
        if r == base or (r.endswith("/" + base) and "/" not in r[:-len(base) - 1]):
            return True
    return False


def pr_state(d):
    """Return (baseRefName, mergeStateStatus) for the open PR of d's branch, or None."""
    try:
        branch = subprocess.run(["git", "-C", d, "rev-parse", "--abbrev-ref", "HEAD"],
                                capture_output=True, text=True, timeout=_hook_timeout(5)).stdout.strip()
        if not branch or branch == "HEAD":
            return None
        for attempt in range(2):
            out = subprocess.run(
                ["gh", "pr", "view", branch, "--json", "state,baseRefName,mergeStateStatus"],
                cwd=d, capture_output=True, text=True, timeout=_hook_timeout(8))
            if out.returncode != 0:
                return None
            pr = json.loads(out.stdout)
            if pr.get("state") != "OPEN":
                return None
            # GitHub computes mergeability lazily; the first read is often UNKNOWN.
            if pr.get("mergeStateStatus") != "UNKNOWN" or attempt:
                return pr["baseRefName"], pr["mergeStateStatus"]
            time.sleep(2)
    except (OSError, subprocess.SubprocessError, ValueError, KeyError):
        return None


GH_ALIASES = {"new": "create"}


def gh_words(argv):
    """Return (positional words, has_repo_flag) for a `gh` call, else None.

    `-R/--repo` is inherited, so it may come before the command group.
    """
    if argv[0].lower() != "gh":  # case-insensitive APFS runs `GH` as gh
        return None
    pos, has_repo, skip = [], False, False
    for a in argv[1:]:
        if skip:
            skip = False
        elif a in ("-R", "--repo"):
            has_repo = skip = True
        elif a.startswith("--repo=") or (a.startswith("-R") and len(a) > 2):
            has_repo = True
        elif not a.startswith("-"):
            pos.append(a)
    return pos, has_repo


def gh_pr(argv):
    """Return (subcommand, has_repo_flag) for a `gh pr <sub>` call, else None. `new` is an alias of `create`."""
    words = gh_words(argv)
    if not words or len(words[0]) < 2 or words[0][0] != "pr":
        return None
    return GH_ALIASES.get(words[0][1], words[0][1]), words[1]


# Any at-mention of the Codex bot starts a Codex task on Matt's quota (Program Cop, 2026-11-19).
CODEX_MENTION = re.compile(r"(?<![\w.+-])@codex(?![\w-])", re.I)  # not an email like bob@codex.io
# Commands that post a comment body: (words, flags whose value is a file holding the body).
COMMENT_POSTS = {("pr", "comment"): ("-F", "--body-file"), ("issue", "comment"): ("-F", "--body-file"),
                 ("pr", "review"): ("-F", "--body-file")}
API_FIELD_FLAGS = ("-f", "--raw-field", "-F", "--field")
MAX_BODY_FILE = 1 << 20


def unresolvable(d, path):
    """True when the hook can't tell which file the raw word `path` names: it isn't literal(), or it is
    relative and the command may change directory (d is None)."""
    return not literal(path) or (d is None and not path.startswith("/"))


def _body_file(d, path):
    """Text of a body file, or None when it can't be read (stdin, an unresolvable path, missing, binary)."""
    if path == "-" or unresolvable(d, path):
        return None
    try:
        with open(os.path.join(d or "/", path), "rb") as f:
            return f.read(MAX_BODY_FILE).decode("utf-8", "replace")
    except OSError:
        return None  # unreadable: the raw-command search in codex_mention_post still applies


# gh flags of these commands that take a separate value; the value is never read as a flag.
GH_VALUE_FLAGS = {"-b", "--body", "-F", "--body-file", "-R", "--repo", "-X", "--method", "-f", "--raw-field",
                  "--field", "-H", "--header", "--input", "-q", "--jq", "-t", "--template", "-p", "--preview",
                  "--hostname", "--cache"}


def comment_posts(cmd, cwd):
    """Yield (dir, texts, files) for each comment post (gh pr/issue comment, gh pr review, any gh api call
    with a body): the body text passed inline, and the raw words naming body files.

    There is no cd tracking: when the command may change directory anywhere (CHDIR, or `env -C`), the dir is
    unknown (None), so only an absolute body path resolves.
    """
    segs = list(segments(cmd, raw=True))
    d = None if CHDIR.search(cmd) or any(a[0] == "cd" and a is not CD_WRAPPED for a in segs) else cwd
    stack, wrapped = [], False  # wrapped: behind a wrapper (see WRAPPERS), so no body path resolves
    for raw in segs:
        if raw is OPEN or raw is CLOSE:
            wrapped = stack.pop() if raw is CLOSE and stack else wrapped
            if raw is OPEN:
                stack.append(wrapped)
            continue
        if raw is CD_WRAPPED:
            wrapped = True
            continue
        argv = [a.translate(UNHIDE) for a in raw]
        words = gh_words(argv)
        if not words:
            continue
        pos = words[0]
        if tuple(pos[:2]) in COMMENT_POSTS:
            file_flags = COMMENT_POSTS[tuple(pos[:2])]
        elif pos[:1] == ["api"]:
            file_flags = ("--input",)
        else:
            continue
        api = pos[0] == "api"
        # gh api: only the request body (fields and --input) posts; a --jq filter or path does not
        texts, files, i, method = ([] if api else list(argv)), [], 0, None
        while i < len(argv):
            a, odd, i = argv[i], raw[i] != argv[i], i + 1
            nxt = (argv[i], raw[i] != argv[i]) if i < len(argv) else ("", False)
            if a.startswith("--"):
                name, eq, value = a.partition("=")
                if not eq:
                    if name not in GH_VALUE_FLAGS:
                        continue
                    (value, odd), i = nxt, i + 1
            elif re.match(r"-[A-Za-z]", a):
                # pflag shorthand: bool letters run together up to one that takes a value, whose value is the
                # rest of the word (after an optional =) or else the next word: -F x, -Fx, -F=x, -iF x, -iXPOST
                j = next((k for k in range(1, len(a)) if "-" + a[k] in GH_VALUE_FLAGS or a[k] == "="), len(a))
                if j == len(a) or a[j] == "=":
                    continue
                name, value = "-" + a[j], a[j + 1:].removeprefix("=")
                if not value:
                    (value, odd), i = nxt, i + 1
            else:
                continue
            mark = ANSI if odd or wrapped else ""  # a $'...' in the word, or a wrapper: never literal()
            if name in ("-X", "--method"):
                method = None if odd else value  # pflag: the last one wins
            if name in file_flags:
                files.append(mark + value)
            elif not api or name in API_FIELD_FLAGS:  # an attached value (-b@x) is scanned on its own
                texts.append(value)
                if name in ("-F", "--field") and "=@" in value:  # -F body=@file reads the field from a file
                    files.append(mark + value.split("=@", 1)[1])
        if api and method == "GET":
            files = []  # a read: gh sends fields as query parameters and posts no comment
        yield d, texts, files


def body_file_block(cmd, cwd):
    """A block message for the first body file the hook can't scan whole before the shell runs, else None:
    one it can't resolve, or one over MAX_BODY_FILE. Its contents are unknown, so the Codex check fails closed."""
    for d, _, files in comment_posts(cmd, cwd):
        for path in (p for p in files if p != "-"):
            if unresolvable(d, path):
                return (f"Blocked: can't read the comment body file `{path.translate(UNHIDE)}` before the shell runs, "
                        "so the hook can't check it for a Codex bot mention. Write the body to a plain path (letters, "
                        "digits, `_ . / + , : @ % = -`, no `~`, quotes or expansions; e.g. `/tmp/pr-<n>-comment.md`) "
                        "and pass that path to --body-file / -F / --input. In a command that changes directory "
                        "(cd, pushd, env -C), use an absolute path. Behind a wrapper (sudo, timeout, nice, "
                        "env -i/-S, command -p…) no path is read: run gh directly.")
            try:
                big = os.path.getsize(os.path.join(d or "/", path)) > MAX_BODY_FILE
            except OSError:
                big = False  # missing or unreadable: nothing will be posted from it
            if big:
                return (f"Blocked: the comment body file `{path}` is too large to scan (over {MAX_BODY_FILE} bytes) "
                        "for a Codex bot mention. Post a smaller body.")
    return None


def codex_mention_post(cmd, cwd):
    """True when the command posts a comment whose body mentions the Codex bot: in an argument, in a
    readable body file, or on stdin when the raw command holds the mention (a heredoc fed to
    `--body-file -`, which strip_comments_and_heredocs drops)."""
    for d, texts, files in comment_posts(cmd, cwd):
        # A body file may be written earlier in this same command (`cat > b.md <<EOF … && gh … -F b.md`) or be
        # stdin (`-`, /dev/stdin, /dev/fd/0), so the hook can't read what will be posted: any mention anywhere
        # in the command blocks. Otherwise the file as it stands now is scanned.
        if files and CODEX_MENTION.search(cmd):
            return True
        texts += [_body_file(d, path) or "" for path in files]
        if any(CODEX_MENTION.search(t) for t in texts):
            return True
    return False


def flag_on(argv, names):
    """A gh (pflag) bool flag is on when bare (`--draft`, `-d`) or given a true value (`--draft=true`, `-d=1`).

    pflag is last-wins: `--disable-auto --disable-auto=false` leaves it off, so the last occurrence decides.
    """
    on = False
    for a in argv:
        name, eq, value = a.partition("=")
        if name in names:
            on = not eq or value.lower() in ("true", "t", "1")
    return on


def merge_alone(cmd):
    """True when the command is one `gh` call and nothing else: no other command, operator, `cd`, NAME=value
    prefix or wrapper. The merge checks read the PR's repo, base, state and head in the hook's own directory
    and environment before the command runs. Any other command in the same call can change those first (a
    retarget, a push onto the head, a remote or default-repo switch, a `cd` or `GIT_DIR=`), and three review
    rounds showed that telling a harmless command from a harmful one means re-reading git and gh's own
    parsing (aliases, `--template`, selectors). A merge that runs alone has nothing to check.

    No `$`, backtick, `<` or `>` anywhere (round 7): a `$(…)` or backtick in an argument runs a command first,
    and a redirection can hide a flag or a second command (`> --squash`, `&>log -R o/other`).
    No unquoted brace, glob or tilde (round 8): Bash expands `--{repo=o/x,delete-branch}` into flags the guard
    never read. No backslash or carriage return outside single quotes: Bash reads an escaped space or a carriage
    return differently from shlex, and with no backslash in double quotes the quote scan below is exact.
    Rounds 13-14: those characters count only where the shell acts on them. A comment is ignored; single quotes
    make everything literal (`--body 'C:\\docs'`); double quotes still expand `$` and backticks and take escapes.
    No `$'...'` or `$"..."` word at all (round 14): the `$` outside quotes refuses it.
    shortcut: only a merge the parser recognises reaches this check. A `gh` or `merge` spelled with `$'...'` or
    `$"..."` quoting (`$'\\x67h' pr merge`), or built at run time (`g[h]`, `g?`, `$G`, eval), is not recognised,
    so none of the merge checks run on it, the same as main 1.6.6. The fix is the shared tokenizer:
    plans/2026-12-06-pr-guard-quoting-scanner.md (aec cop ruling, ops#218 comment 7469958977)."""
    code = strip_comments_and_heredocs(cmd)
    if ANSI in code:
        return False
    if any(q.startswith('"') and re.search(r"[$`\\]", q) for q in re.findall(r"'[^']*'|\"[^\"]*\"", code)):
        return False
    if re.search(r"[$`<>{}*?\[\]~\\\r'\"]", re.sub(r"'[^']*'|\"[^\"]*\"", "", code)):
        return False
    toks = shell_tokens(code.strip())
    return bool(toks) and os.path.basename(toks[0]).lower() == "gh" and not any(t and set(t) <= OPERATORS for t in toks)


RUN_ALONE = ("Blocked: run the merge on its own, as one `gh pr merge …` call with no other command, `cd`, "
             "`NAME=value` prefix, pipe, redirection, `$`/backtick expansion, `$'…'` or `$\"…\"` quoting, "
             "backslash outside single quotes or unquoted `{}*?[]~` (single-quote a subject or body instead): the guard checks the PR as it is "
             "before the command runs, and anything else in the call could change the PR, its repo or the "
             "directory first, or hide a flag.")


def draft_violation(cmd):
    for argv in segments(cmd):
        pr = gh_pr(argv)
        if not pr:
            continue
        if pr[0] == "create" and flag_on(argv, ("--draft", "-d")):
            return True
        if pr[0] == "ready" and flag_on(argv, ("--undo",)):
            return True
    return False


def draft_mode(prefs=None):
    """True when aec's settings.pr_open_mode is "draft"; anything else means ready."""
    prefs = prefs or Path.home() / ".agents-environment-config" / "preferences.json"
    try:
        return json.loads(prefs.read_text())["settings"]["pr_open_mode"] == "draft"
    except (OSError, ValueError, KeyError, TypeError):
        return False


def pr_create_dirs(cmd, cwd):
    """Yield the effective dir of each `gh pr create` that has no -R/--repo."""
    for d, argv in walk(cmd, cwd):
        if gh_pr(argv) == ("create", False):
            yield d


def unpinned_fork(cwd):
    """Return 'owner/repo (fork of parent)' when cwd is a fork with no gh default repo."""
    try:
        if subprocess.run(["gh", "repo", "set-default", "--view"], cwd=cwd,
                          capture_output=True, text=True, timeout=_hook_timeout(8)).stdout.strip():
            return None
        out = subprocess.run(["gh", "repo", "view", "--json", "nameWithOwner,isFork,parent"],
                             cwd=cwd, capture_output=True, text=True, timeout=_hook_timeout(8))
        r = json.loads(out.stdout) if out.returncode == 0 else {}
        if r.get("isFork") and r.get("parent"):
            p = r["parent"]
            return f"{r['nameWithOwner']} (fork of {p['owner']['login']}/{p['name']})"
    except (OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError):
        return None
    return None


GREEN = {"SUCCESS", "SKIPPED", "NEUTRAL"}
MERGE_FLAGS_WITH_VALUE = {"-t", "-b", "-F", "-A", "-R", "--subject", "--body", "--body-file",
                          "--author-email", "--match-head-commit", "--repo"}
STATUS_READS = {("pr", "checks"), ("pr", "view"), ("pr", "status"), ("run", "view"), ("run", "watch"), ("run", "list")}


def merge_args(argv):
    """Tokenize a `gh ... pr merge` call once, the way gh does: (ref, flag tokens, repo).

    Every reader of a merge call goes through here, so a value is never read as a flag. Value flags
    (MERGE_FLAGS_WITH_VALUE) consume the next token whatever it looks like (`--body --repo=x` is a body).
    Flag tokens keep their `=value` so callers can test them with flag_on(). repo is the last
    `-R/--repo` value (as in gh), '' when none, None when unsure: only `-R x`, `--repo x`, `--repo=x`
    and `-Rowner/repo` are trusted; any other multi-letter short-flag token (`-dR x`, `-st 5 6`, `-Rd`)
    or a trailing `-R` returns None so the caller fails closed (pflag clusters are open-ended).
    """
    ref, toks, repo, past_merge, value_of = "", [], "", False, None
    for a in argv[1:]:
        if value_of:
            if value_of in ("-R", "--repo"):
                repo = a
            elif value_of == "--match-head-commit":
                toks[-1] = f"--match-head-commit={a}"
            value_of = None
        elif a in MERGE_FLAGS_WITH_VALUE:
            toks.append(a)
            value_of = a
        elif a.startswith("--repo="):
            toks.append("--repo")
            repo = a[len("--repo="):]
        elif re.fullmatch(r"-R=?[^-/=\s][^/\s]*/[^/\s]+", a):
            toks.append("-R")
            repo = a[2:].lstrip("=")
        elif re.match(r"-[^-]", a) and len(a) > 2:
            repo = None
            break
        elif a.startswith("-"):
            toks.append(a)
        elif not past_merge:
            past_merge = a == "merge"
        elif not ref:
            ref = a
    if value_of in ("-R", "--repo"):
        repo = None
    return ref, toks, repo


def merge_calls(cmd, cwd):
    """Yield (dir, ref, flag tokens, repo) for each `gh pr merge`, dir after any `cd`/`env -C`; see merge_args()."""
    # A `cd` in a background job or pipeline stage (`cd x & gh …`, `cd x |& gh …`) doesn't reach the
    # merge, but walk() can't see operators: once the dir has moved, any of them makes it unresolved.
    async_op = runs_async(cmd)
    for d, argv in walk(cmd, cwd):
        pr = gh_pr(argv)
        if pr and pr[0] == "merge":
            yield ("$UNRESOLVED" if async_op and d != cwd else d, *merge_args(argv))

RUN_ID = re.compile(r"/actions/runs/(\d+)/job/(\d+)")
# All gh calls of one merge check share this budget (and the hook-wide one below):
# a per-run jobs lookup that would overrun it is skipped, and that run supersedes nothing (fail closed).
GH_BUDGET_S = 15
PER_RUN_EXTRA_S, RUN_EXTRA_MAX_S = 1, 5  # not_green adds this per run that needs a jobs lookup, so a long rollup is sized, not starved
# Every gh call and the freshness script in one hook run end by this, under hooks.json's 45 s timeout_ms:
# a hook that times out lets the tool call through, so the budgets of several merges in one command may
# never add up past it. check() sets HOOK_END; a spent budget fails closed (_left returns None).
HOOK_BUDGET_S = 40
HOOK_END = float("inf")


def _left(deadline, cap):
    """Seconds a gh call may take: at most cap, never past the shared deadline; None when spent."""
    left = min(cap, deadline - time.monotonic())
    return left if left >= 1 else None


OUT_OF_TIME = "the guard ran out of time checking this command; run each merge, PR create or base sync on its own"


class OutOfTime(Exception):
    """The hook's budget is spent. Not a SubprocessError, so the fork and base-sync lookups, which allow on their
    own errors, let it through to check(), which refuses (a timed-out hook would allow instead)."""


def _hook_timeout(cap):
    """_left against the hook's deadline, for the lookups outside a merge check; raises OutOfTime when spent."""
    t = _left(HOOK_END, cap)
    if t is None:
        raise OutOfTime
    return t


def green(e):
    # Check runs carry `conclusion` (empty while running); status contexts carry `state`.
    return (e.get("conclusion") or e.get("state") or "").upper() in GREEN


PR_URL = re.compile(r"https?://([^/]+)/([^/]+/[^/]+)/pull/\d+")
GATE_TITLE = re.compile(r"Review Gate - PR #(\d+)")  # review-gate 3.2.6+ run-name


# Every lookup a time limit cut short (the shared budget spent, or the call's own timeout), reset per merge check.
# Callers drop _api's reason (_api_lines, run_jobs), so a cut-short lookup cannot be told from "nothing found" there;
# not_green refuses on any entry (never the all-green rule), whichever lookup it was.
CUT_SHORT = []


def _api(pr, path, jq, cwd, deadline):
    """`gh api --paginate` against the selected PR's own host and repo, parsed from its URL, so a URL
    selector or an Enterprise -R never falls back to the cwd's repo (#90 Codex P2). One JSON value per
    line, never @tsv, whose escapes would not match the rollup's names (#90 Codex P2).

    Returns (rows, None), or (None, why): why is "<status> <message>" from GitHub's error body (gh prints
    it on stdout, e.g. "404 Branch not protected"), else gh's stderr, so callers can tell a documented
    404 from a failure."""
    m = PR_URL.fullmatch(pr.get("url") or "")
    timeout = _left(deadline, 15)
    if not m:
        return None, "no PR URL"
    if timeout is None:
        CUT_SHORT.append(path)
        return None, "gh time budget spent"
    try:
        out = subprocess.run(["gh", "api", "--hostname", m.group(1), "--paginate", f"repos/{m.group(2)}/{path}",
                              "--jq", f"{jq} | tojson"], cwd=cwd, capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.SubprocessError) as e:
        if isinstance(e, subprocess.TimeoutExpired):
            CUT_SHORT.append(path)
        return None, f"gh failed: {e}"
    if out.returncode != 0:
        try:
            body = json.loads(out.stdout)
            return None, f"{body['status']} {body['message']}"
        except (ValueError, TypeError, KeyError):
            return None, (out.stderr or "").strip() or f"gh exited {out.returncode}"
    try:
        return [json.loads(line) for line in out.stdout.splitlines()], None
    except ValueError:
        return None, "malformed JSON"


def _api_lines(pr, path, jq, cwd, deadline):
    """_api's rows; None = unknown."""
    return _api(pr, path, jq, cwd, deadline)[0]


def run_workflows(pr, cwd, deadline):
    """Map each Actions run id on the head that belongs to THIS PR to (workflow file path, event);
    {} when unknown (fail closed: unresolved runs supersede nothing, so every entry must be green).

    Two PRs can share a head sha (one branch into staging and main), and every run on that sha is in
    the rollup. A run belongs to this PR only when its pull_requests list is exactly this PR, its head
    branch and repo are this PR's, and a review-gate run-name names no other PR. A run listing several
    PRs, or none (forks), is ambiguous and supersedes nothing (nevar-fund#27 Codex P1 r4582757746)."""
    sha, number = pr.get("headRefOid") or "", pr.get("number")
    if not re.fullmatch(r"[0-9a-f]{40}", sha):
        return {}
    rows = _api_lines(pr, f"actions/runs?head_sha={sha}&per_page=100",
                      '.workflow_runs[] | [.id, .path, .event, [.pull_requests[].number], .display_title, .head_branch,'
                      ' (.head_repository.full_name // "")]', cwd, deadline)
    head = [pr.get("headRefName"), (pr.get("headRepository") or {}).get("nameWithOwner")]
    mine = {}
    for run_id, path, event, prs, title, branch, repo in (r for r in rows or [] if len(r) == 7):
        gate = GATE_TITLE.fullmatch(title or "")
        if path and prs == [number] and [branch, repo] == head and not (gate and int(gate.group(1)) != number):
            mine[str(run_id)] = (path, event)
    return mine


def run_jobs(run_id, pr, cwd, deadline):
    """Map each real job of an Actions run (all attempts) to (name, conclusion); {} when unknown.

    detailsUrl is writable by anyone with Checks write access, so a custom check can point at a
    legitimate run. Only an entry whose job id is a real job of that run, with the same name and
    conclusion, is that job (claude-skills#90 Codex P1 r4582487271). Out of budget (#90 Codex P2
    r4582534724) or a failed call resolves nothing."""
    rows = _api_lines(pr, f"actions/runs/{run_id}/jobs?filter=all&per_page=100",
                      '.jobs[] | [.id, .name, (.conclusion // "")]', cwd, deadline)
    return {str(r[0]): (r[1], (r[2] or "").upper()) for r in rows or [] if len(r) == 3}


GH_ACTIONS_APP = 15368  # the GitHub Actions app: every Actions job's check run is published by it
# Drift and consistency reports that may be red without blocking a merge: (job name, workflow path, event),
# matched through provenance and check-run identity, never by name. Adding one is a claude-skills PR
# labelled review:high (SKILL.md "What blocks a merge"); a deny-list test keeps tests, builds, security
# scans and Review Gate off it. Values from review-gate/templates/review-gate-doctor.yml.
ADVISORY_CHECKS = (("doctor", ".github/workflows/review-gate-doctor.yml", "pull_request"),)
POLICY_FILE = ".github/required-checks.json"


def check_label(e):
    return e.get("name") or e.get("context")


def check_state(e):
    return (e.get("conclusion") or e.get("state") or "PENDING").upper()


def required_ok(e):
    """A required check must have run and passed: unlike green(), SKIPPED and NEUTRAL do not count."""
    return (e.get("conclusion") or e.get("state") or "").upper() == "SUCCESS"


class Head:
    """Lookups about one PR head, sharing the merge check's gh budget. `failed` collects (source, why)
    for every lookup that did not resolve, which turns the advisory exemption off."""

    def __init__(self, view, cwd, deadline):
        self.view, self.cwd, self.deadline = view, cwd, deadline
        self.sha = view.get("headRefOid") or ""
        self.failed, self.jobs, self._runs = [], {}, None
        self.workflows = run_workflows(view, cwd, deadline)

    def lookup(self, source, path, jq, ok_404=None):
        """_api rows, or None after recording the failure. A 404 whose message is ok_404 is an empty answer."""
        rows, why = _api(self.view, path, jq, self.cwd, self.deadline)
        if why == f"404 {ok_404}":
            return []
        if why:
            self.failed.append((source, why))
        return rows

    def check_runs(self):
        """[id, app id, name, details_url] of every check run on the head. filter=all: the default
        (latest) drops superseded runs, whose job URLs a forged check run could then claim unopposed."""
        if self._runs is None:
            if re.fullmatch(r"[0-9a-f]{40}", self.sha):
                rows = self.lookup("check-runs", f"commits/{self.sha}/check-runs?filter=all&per_page=100",
                                   '.check_runs[] | [.id, .app.id, .name, (.details_url // "")]')
            else:
                rows = self.failed.append(("check-runs", "no head sha"))
            self._runs = [r for r in rows or [] if len(r) == 4]
        return self._runs

    def ident(self, e):
        """True when e is the Actions job its detailsUrl names: exactly one check run on the head claims
        that job id, its own id is that job id, and GitHub Actions published it. detailsUrl, name and
        conclusion are writable by anyone with Checks write, a check run's id and app are not, so a check
        run copying a real job's URL makes the job claimed twice and authenticates neither."""
        m = RUN_ID.search(e.get("detailsUrl") or "")
        if not m:
            return False
        claims = [r for r in self.check_runs() if (c := RUN_ID.search(r[3] or "")) and c.group(2) == m.group(2)]
        return len(claims) == 1 and str(claims[0][0]) == m.group(2) and claims[0][1] == GH_ACTIONS_APP

    def prov(self, e):
        """(workflow path, event) of THIS PR's Actions run when e is an authenticated job of it, else None:
        the run is this PR's (run_workflows), the jobs API lists the job id with e's name and conclusion
        (run_jobs), and the check run is that job's own (ident)."""
        m = RUN_ID.search(e.get("detailsUrl") or "")
        if not m or m.group(1) not in self.workflows:
            return None
        if m.group(1) not in self.jobs:
            self.jobs[m.group(1)] = run_jobs(m.group(1), self.view, self.cwd, self.deadline)
        if self.jobs[m.group(1)].get(m.group(2)) != (e.get("name"), (e.get("conclusion") or "").upper()):
            return None
        return self.workflows[m.group(1)] if self.ident(e) else None

    def app_of(self, e):
        """App id of check run e, or None when unknown. An Actions job's comes from ident() alone; any other
        check run's when every REST check run with its name and details URL has the same app. Status
        contexts have no app (schema 1 cannot pin them)."""
        if not e.get("name"):
            return None
        if RUN_ID.search(e.get("detailsUrl") or ""):
            return GH_ACTIONS_APP if self.ident(e) else None
        apps = {r[1] for r in self.check_runs() if r[2] == e["name"] and (r[3] or "") == (e.get("detailsUrl") or "")}
        return apps.pop() if len(apps) == 1 else None

    def satisfies(self, e, pin):
        if pin is None:
            return True
        if pin[0] == "app":
            return self.app_of(e) == pin[1]
        return self.prov(e) == pin[1:]


def parse_policy(doc):
    """Schema 1 of .github/required-checks.json -> {(name, pin)}, pin ("workflow", path, event) or ("app", id).
    The file can only add requirements: it has no way to exempt a check. ValueError names the problem."""
    if not isinstance(doc, dict):
        raise ValueError("not a JSON object")
    if set(doc) - {"schema", "required"}:
        raise ValueError(f"unknown key {sorted(set(doc) - {'schema', 'required'})[0]!r}")
    if type(doc.get("schema")) is not int or doc["schema"] != 1:
        raise ValueError(f"unknown schema {doc.get('schema')!r}")
    if not isinstance(doc.get("required"), list):
        raise ValueError("required is not a list")
    pins = {}
    for e in doc["required"]:
        name = e.get("name") if isinstance(e, dict) else None
        if not isinstance(name, str) or not name:
            raise ValueError("an entry has no name")
        keys = set(e) - {"name"}
        if keys - {"workflow", "event", "app_id"}:
            raise ValueError(f"entry {name!r} has unknown key {sorted(keys - {'workflow', 'event', 'app_id'})[0]!r}")
        if keys == {"workflow", "event"} and all(isinstance(e[k], str) and e[k] for k in keys):
            pin = ("workflow", e["workflow"], e["event"])
        elif keys == {"app_id"} and type(e["app_id"]) is int and e["app_id"] > 0:
            pin = ("app", e["app_id"])
        else:
            raise ValueError(f"entry {name!r} needs exactly one pin: workflow + event, or app_id")
        if pins.setdefault(name, pin) != pin:
            raise ValueError(f"entry {name!r} is listed with conflicting pins")
    return set(pins.items())


def read_policy(h):
    """(required, None) from the policy file on the repo's DEFAULT branch: the contents call carries no ref,
    so neither a PR's head nor a base branch its author created can choose the policy. (None, None) when
    the repo has not opted in (404), (None, why) when the file is unreadable or malformed."""
    rows, why = _api(h.view, f"contents/{POLICY_FILE}", "[.type, .encoding, .content]", h.cwd, h.deadline)
    if why == "404 Not Found":
        return None, None
    if why:
        return None, why
    try:
        (kind, encoding, content), = rows
        if (kind, encoding) != ("file", "base64"):
            raise ValueError(f"not a base64 file ({kind}, {encoding})")
        return parse_policy(json.loads(base64.b64decode(content))), None
    except (ValueError, TypeError, RecursionError) as e:  # deep nesting overflows json before 3.14: a crash exits 1, an allow
        return None, f"malformed: {e}"


def branch_required(h, base):
    """Required (context, pin) from the base branch's rulesets and classic protection; failures go to h.failed."""
    path, req = quote(base, safe=""), set()
    rules = h.lookup("rules", f"rules/branches/{path}?per_page=100",
                     ".[] | [.type, (.parameters.required_status_checks // null)]")
    for kind, checks in (r for r in rules or [] if len(r) == 2):
        if kind != "required_status_checks":
            continue
        if not isinstance(checks, list) or not checks:
            h.failed.append(("rules", "a required_status_checks rule lists no checks"))
            continue
        for c in checks:
            if not isinstance(c, dict) or not isinstance(c.get("context"), str) or not c["context"]:
                h.failed.append(("rules", "a required status check has no context"))
                continue
            iid = c.get("integration_id")
            req.add((c["context"], ("app", iid) if type(iid) is int else None))
    classic = h.lookup("classic protection", f"branches/{path}/protection/required_status_checks",
                       "[.checks, .contexts]", ok_404="Branch not protected")
    try:
        for checks, contexts in classic or []:
            if not isinstance(checks, list) or not isinstance(contexts, list):
                raise ValueError("missing checks or contexts")
            pinned = {(c["context"], ("app", c["app_id"]) if type(c.get("app_id")) is int and c["app_id"] > 0 else None)
                      for c in checks}
            # GitHub also lists every checks[] context in legacy contexts[]; re-adding it unpinned would
            # let a same-named check from another app block a merge the pin allows.
            req |= pinned | {(c, None) for c in contexts if c not in {n for n, _ in pinned}}
    except (TypeError, KeyError, ValueError):
        h.failed.append(("classic protection", "malformed response"))
    return req


def advisory_path(h, e, required_names):
    """The pinned workflow path when red entry e is on ADVISORY_CHECKS, authenticated, and required by no source."""
    if e.get("name") in required_names:
        return None
    return next((p for n, p, ev in ADVISORY_CHECKS if e.get("name") == n and h.prov(e) == (p, ev)), None)


# Temporary, narrow waiver for checks that GitHub never started because the account's billing failed (nevar-platform-ops
# ask#463). Matt approved it for the ci/ubicloud-runners PR of each repo (comment 8013193245, decision 8016600761
# "A is my decision."; widened by comment 8019777559, "You have my approval to do the needful to get this working, then
# to get it secure. Do what you need to do.", read by Platform Ops and the Program Cop as the same scoped procedure for
# the remaining repos' ci/ubicloud-runners PRs into staging). 1.11.0 replaces the per-PR table with a pattern: a PR
# qualifies when its head is NOT_GREEN_BRANCH (or, on a staging base only, one of NOT_GREEN_STAGING_BRANCHES) in a repo of
# NOT_GREEN_ORG, or is one of NOT_GREEN_EXTRA_PRS (nevar-plan
# #178 uses -v2). Retire it: delete this block, waiver_sha, waiver_applies, billing_failure and the `waive` argument of
# not_green once those PRs have merged.
NOT_GREEN_REASON = "ask#463 8013193245 8016600761"  # unchanged in 1.11.0, so a cop's existing marker still works
NOT_GREEN_BASE = "staging"
NOT_GREEN_ORG = "bernierllc"
NOT_GREEN_BRANCH = "ci/ubicloud-runners"
NOT_GREEN_EXTRA_PRS = frozenset({("bernierllc/nevar-plan", 178, "ci/ubicloud-runners-v2")})  # (repo, PR number, head branch)
# 1.11.5: head branches covered on a NOT_GREEN_BASE (staging) base only, never main. Basis: the Program Cop's ruling
# work:hub-runner-revendor at nevar-platform-ops issue 479 comment 8059504641 item 2, which reads Matt's "You are approved
# to do what you need to do to get the repos working on ubicloud" and "roll this out to all the repos" as covering the
# hub-runner re-vendor PRs; the ruling logs that reading as owed to Matt, so it is not his naming of this branch.
NOT_GREEN_STAGING_BRANCHES = frozenset({"ci/hub-runner-revendor"})
NOT_GREEN_UNTIL = datetime.date(2026, 12, 31)  # last UTC day the waiver and the --admin exception work; the AEC cop retires or extends it
# 1.11.2: PRs whose base is main, each named at one head sha, and only those. A main-based PR is outside the staging
# pattern above, so it is covered only when (repo, PR number) is a key here and its live head equals the value.
# 1.11.3: the one entry is nevar-platform-ops #466 (ci/ubicloud-runners into main, which carries the review-gate 5.4.1
# re-vendor that main needs before any agent merge there passes review-gate's vendored-skill check). Basis: the Program
# Cop's ruling at nevar-platform-ops issue 384 comment 8050713584, quoting Matt on #478: "For #478, the nevar service
# template - we are a go on moving that forward. Do the needful to keep that moving forward." (her reading: the prerequisite
# is the needful). #478 itself is no longer named: after #466 lands it syncs main and merges on green checks, no marker.
# 1.11.4: the 14 held main-based ci/ubicloud-runners PRs, each at its head as of 2026-12-25 03:48Z. Basis: the Program Cop's
# ruling work:ubicloud-rollout-finish at nevar-platform-ops issue 479 comment 8055038977, quoting Matt: "Let's get the
# rest of the runners wrapped up, moved over to ubicloud please." Every other main-based PR stays out until a ruling names
# it. A head that moves needs a new entry, so a push can never ride an old one.
NOT_GREEN_MAIN_PRS = {  # (repo, PR number) -> full 40-hex head sha
    ("bernierllc/nevar-platform-ops", 466): "96f76f49e34a4fcc893654ce198a7b08344842f0",
    ("bernierllc/tools", 459): "8bb246f6907a8b297e06888941a86ea0c1c45083",
    ("bernierllc/claude-skills", 235): "01889dc9e38fd5dea2751191bbf5628747d4330c",
    ("bernierllc/agency-agents", 22): "eb758bc4e1f25b3e939a45e6abdd080b8046fd28",
    ("bernierllc/nevar-aec-catalog", 36): "e6e55d73ad10f062351a670629e42123e079d02c",
    ("bernierllc/neverhub", 1): "949dab94718ed84c353004b8ddd24d4853a9f627",
    ("bernierllc/brain-trust-mcp", 22): "530591fb0e0e7ebe66a2a0151e776fe83bb5cefc",
    ("bernierllc/communitycenter", 2): "e86dbcd9a45c429f2c8e73f6292cc4991570f26d",
    ("bernierllc/retrograde", 3): "2e0fe3001aa94f7308b5dbb3a939da086d1e46f1",
    ("bernierllc/aihelp", 5): "35ef200ff1834d2b2757f1d38a0e1465cda0a3d4",
    ("bernierllc/rondemo", 6): "b7544101ed01822eca5a8a8e9a953d38131f3f81",
    ("bernierllc/spammer_evidence", 18): "75186602f3c6cadd1006f127f47bf07fbb2c3803",
    ("bernierllc/review-gate-repro14", 7): "8aae382ca1e6e64a1fe091651c581aa5e0626a4e",
    ("bernierllc/symmetrical-octo-couscous-demo-repository", 1): "97ddc198d9e62678b845c02b736ab1f27556435c",
    ("bernierllc/demo-repository", 1): "df5589e169d89c595ad57b24a4490497e352eb6c",
}


def waiver_expired(today=None):
    """True once the UTC date is after NOT_GREEN_UNTIL. today is for tests."""
    return (today or datetime.datetime.now(datetime.timezone.utc).date()) > NOT_GREEN_UNTIL


BILLING_ANNOTATION = ("The job was not started because recent account payments have failed or your spending limit "
                      "needs to be increased. Please check the 'Billing & plans' section in your settings")


def waiver_sha(cmd):
    """The head sha of a real `# not-green-ok: <NOT_GREEN_REASON> <40-hex sha>` comment, else None. Several
    different shas are ambiguous and waive nothing."""
    shas = {m.group(1) for c in shell_comments(cmd)
            if (m := re.fullmatch(rf"#\s*not-green-ok:\s*{re.escape(NOT_GREEN_REASON)}\s+([0-9a-f]{{40}})\s*", c))}
    return shas.pop() if len(shas) == 1 else None


def ubicloud_pr(repo, number, branch):
    """A PR the ask#463 waiver may cover: head exactly NOT_GREEN_BRANCH in a NOT_GREEN_ORG repo, or a named exception."""
    return (repo.partition("/")[0] == NOT_GREEN_ORG and (branch == NOT_GREEN_BRANCH or branch in NOT_GREEN_STAGING_BRANCHES)) \
        or (repo, number, branch) in NOT_GREEN_EXTRA_PRS


def waiver_applies(view, sha):
    """True when this PR qualifies (ubicloud_pr: same-repo branch into NOT_GREEN_BASE on github.com, or into main when
    NOT_GREEN_MAIN_PRS names it at exactly sha) and sha is its live head."""
    m = PR_URL.fullmatch(view.get("url") or "")
    base = view.get("baseRefName")
    return bool(m and m.group(1) == "github.com" and sha and view.get("headRefOid") == sha
                and ubicloud_pr(m.group(2), view.get("number"), view.get("headRefName"))
                and ((base == NOT_GREEN_BASE and (m.group(2), view.get("number")) not in NOT_GREEN_MAIN_PRS)
                     or (base == "main" and view.get("headRefName") not in NOT_GREEN_STAGING_BRANCHES
                         and NOT_GREEN_MAIN_PRS.get((m.group(2), view.get("number"))) == sha))
                and (view.get("headRepository") or {}).get("nameWithOwner") == m.group(2))


def billing_failure(h, e):
    """True when e is an authenticated Actions job of this PR that GitHub refused to start for billing: conclusion
    failure, no steps, and only the billing annotation. prov() proves the job is this PR's own, published by the
    Actions app (a third-party check run cannot forge the annotation). The collapse shows only a job's latest attempt,
    so every attempt of a same-named job in this PR's runs of that workflow must also have run no steps: a refused
    rerun never hides a real failure. Any lookup that does not answer is False."""
    wf = h.prov(e) if check_state(e) == "FAILURE" else None
    if not wf:
        return False
    job = RUN_ID.search(e["detailsUrl"]).group(2)
    runs = [r for r, w in h.workflows.items() if w == wf]
    h.deadline = min(h.deadline + PER_RUN_EXTRA_S * (2 + len(runs)), HOOK_END)  # sized per candidate, as for runs_to_look_up
    if _api_lines(h.view, f"actions/jobs/{job}", ".steps | length", h.cwd, h.deadline) != [0]:
        return False
    for run in runs:
        rows = _api_lines(h.view, f"actions/runs/{run}/jobs?filter=all&per_page=100",
                          ".jobs[] | [.name, (.steps | length)]", h.cwd, h.deadline)
        if not rows or any(len(r) != 2 or (r[0] == check_label(e) and r[1] != 0) for r in rows):
            return False
    notes = _api_lines(h.view, f"check-runs/{job}/annotations", ".[].message", h.cwd, h.deadline)
    return bool(notes) and all(n == BILLING_ANNOTATION for n in notes)


# Temporary doctor-only waiver (1.11.1), a second path apart from the ask#463 one above and never combined with it. Matt
# answered "Yes, doctor only (Recommended)" to: "Allow a not-green waiver for ONE check only: the hosted, non-required
# review-gate `doctor` check, which is red on the GitHub Actions billing stop? No --admin, no other red check waived, the
# repo's traffic cop merges with --match-head-commit, and only for these PRs at their shas: nevar-mail #1430 (89fc888e),
# #1379 (b67d082d), #1382 (3d199af4); nevar-api #131 (96a53682); and later nevar-validator #8 and nevar.io #410 once
# their repinned heads are green." (Platform Ops thread, relayed by the Program Cop; thread
# t3-thread://v2/1c0b8f40-397d-471a-b754-95f25be35d88/mcp:launch:9eebc4ffcf9961cdfeab6912a664bdc48360b24a2470245f26c5ac7715e3e09b).
# It waives only the check named `doctor` of review-gate-doctor.yml, and only when it carries the billing signature
# (billing_failure) and is required by no source. A moved head waives nothing. Retire with the ask#463 waiver
# (same NOT_GREEN_UNTIL): delete this block, doctor_sha, the `doctor` argument of not_green (with its doc_waived lines) and its branch in _check.
DOCTOR_WAIVER_REASON = "doctor-only"
DOCTOR_CHECK, DOCTOR_WORKFLOW, DOCTOR_EVENT = ADVISORY_CHECKS[0]
DOCTOR_WAIVER_PRS = {  # (repo, PR number) -> its full head sha (#8 and #410: approved once green; the guard cannot check that)
    ("bernierllc/nevar-mail", 1430): "89fc888ebfdb1b1ef2f18a482312b086e3dc97c8",
    ("bernierllc/nevar-mail", 1379): "b67d082d17e947231b5e29c05113bb9853ddc59c",
    ("bernierllc/nevar-mail", 1382): "3d199af47b0d3bbcc99e75f3e304048d8cc6f573",
    ("bernierllc/nevar-api", 131): "96a5368269f3f80c66dd76abbfefa3a977369c3a",
    ("bernierllc/nevar-validator", 8): "de1ce851aa6c97147c3d5c5cbec1b530595c97c7",
    ("bernierllc/nevar.io", 410): "3dccebc07b9c802f701035d808b9e406c150402f",
}


def doctor_sha(cmd):
    """The head sha of a real `# not-green-ok: doctor-only <40-hex sha>` comment, else None (several shas: None)."""
    shas = {m.group(1) for c in shell_comments(cmd)
            if (m := re.fullmatch(rf"#\s*not-green-ok:\s*{re.escape(DOCTOR_WAIVER_REASON)}\s+([0-9a-f]{{40}})\s*", c))}
    return shas.pop() if len(shas) == 1 else None


def doctor_applies(view, sha):
    """True when this PR is in DOCTOR_WAIVER_PRS at exactly sha, which is also its live head: a same-repo branch into
    NOT_GREEN_BASE on github.com."""
    m = PR_URL.fullmatch(view.get("url") or "")
    return bool(m and m.group(1) == "github.com" and sha and view.get("headRefOid") == sha
                and DOCTOR_WAIVER_PRS.get((m.group(2), view.get("number"))) == sha
                and view.get("baseRefName") == NOT_GREEN_BASE
                and (view.get("headRepository") or {}).get("nameWithOwner") == m.group(2))


def doctor_waived(h, view, bad, policy, why):
    """(red doctor jobs the marker may waive, the base branch's required checks when they were read). Waives a red
    `doctor` job only when it is an authenticated job of review-gate-doctor.yml (h.prov), carries the billing
    signature, and no source requires a check named doctor (the policy file, rulesets, classic protection). Fails
    closed: an unreadable policy or a lookup that did not answer waives nothing."""
    cands = [e for e in bad if e.get("name") == DOCTOR_CHECK and h.prov(e) == (DOCTOR_WORKFLOW, DOCTOR_EVENT)]
    if not cands or why or not view.get("baseRefName"):
        return [], None
    base_req = branch_required(h, view["baseRefName"])
    names = {n for n, _ in (policy or ())} | {n for n, _ in base_req}
    if h.failed or DOCTOR_CHECK in names:
        return [], base_req
    return [e for e in cands if billing_failure(h, e)], base_req


# Temporary `--admin` exception for the same PRs (ask#463; Matt, via Platform Ops' comment 8018266995: "Option 1, allow
# --admin for those five PRs"; wider scope read from comment 8019777559 by Platform Ops and the Program Cop). A
# pull_request-mode bypass window lets the cop merge only with `--admin`, which skips the ruleset's required checks, so
# it is allowed only here: on a ubicloud_pr, with the not-green-ok marker, when a billing-failed check was actually
# waived, and while the one ruleset that applies to the base has its bypass open right now. 1.11.0 reads that ruleset
# id live (it was pinned per PR in 1.10.0); the open window, which Platform Ops opens per repo, is the authority.
# Retire with the waiver: delete admin_refusal and the `--admin` branch in check().
NO_CLASSIC_PROTECTION = "404 Branch not protected"


def admin_refusal(h, view, sha, waived):
    """'' when `--admin` may merge this PR now, else why not. Runs after not_green passed with a waiver (waived is the
    billing-failed checks it waived, so an all-green PR never gets --admin). Reads GitHub live and fails closed: exactly
    one ruleset may apply to the base branch (--admin skips every ruleset the token can bypass), no classic branch
    protection may exist (--admin would skip it too), and that ruleset must say the cop's token can bypass it for pull
    requests only (the window Platform Ops holds). An unread, cut-short or unrecognised answer refuses."""
    if not (waived and waiver_applies(view, sha)):
        return ("--admin is allowed only on a PR the ask#463 waiver covers, with its `# not-green-ok` marker, and only "
                "when a billing-failed check was waived")
    h.deadline = min(h.deadline + 3 * PER_RUN_EXTRA_S, HOOK_END)
    base = quote(view["baseRefName"], safe="")
    ids = _api_lines(view, f"rules/branches/{base}?per_page=100", ".[].ruleset_id", h.cwd, h.deadline)
    if not ids or any(type(i) is not int or i <= 0 for i in ids) or len(set(ids)) != 1:
        return (f"--admin needs exactly one ruleset to apply to {view['baseRefName']} "
                "(could not confirm it)")
    rid = ids[0]
    if _api(view, f"branches/{base}/protection", ".url", h.cwd, h.deadline)[1] != NO_CLASSIC_PROTECTION:
        return f"--admin would also skip classic branch protection on {view['baseRefName']} (or it could not be read)"
    if _api_lines(view, f"rulesets/{rid}", ".current_user_can_bypass", h.cwd, h.deadline) != ["pull_requests_only"]:
        return f"the bypass window on ruleset {rid} is not open (or could not be read)"
    return ""


def not_green(ref, repo="", cwd=None, notes=None, seen=None, waive=None, admin=False, doctor=None):
    """Return '' when the PR's checks allow a merge, else a description of why not. seen, when given, gets the
    PR view and its Head, for the checks that run after this one on the same merge (stale_guard).
    waive is the pinned head sha from a `# not-green-ok` comment: it waives billing_failure checks, and only on a
    ubicloud_pr whose live head is waive (waiver_applies).
    doctor is the pinned head sha from a `# not-green-ok: doctor-only` comment: it waives a billing-failed `doctor`
    job and nothing else, on a PR of DOCTOR_WAIVER_PRS whose live head is doctor (doctor_applies, doctor_waived).
    admin is True for a `--admin` merge: GitHub stops enforcing the base branch's required checks for it, so the
    guard enforces them itself, with or without a policy file, and no advisory check may be red (ask#463).

    Without .github/required-checks.json on the default branch, every check must be green. With it,
    required checks (policy file, rulesets, classic protection) must be present, pinned and SUCCESS, and
    only ADVISORY_CHECKS entries may be red; their lines go to notes. A failed lookup turns that
    exemption off. cwd is the merge's effective dir: without -R, gh resolves the PR number in that
    dir's repo. With -R the dir doesn't matter, so an unresolved one is ignored.
    """
    if repo:
        cwd = None
    elif cwd and ("$" in cwd or "`" in cwd):
        return f"can't resolve the merge's working directory ({cwd}); pass -R owner/repo"
    CUT_SHORT.clear()
    deadline = min(time.monotonic() + GH_BUDGET_S, HOOK_END)
    timeout = _left(deadline, 8)
    if timeout is None:  # the hook's budget is spent: refuse now rather than let the hook time out (which allows)
        return OUT_OF_TIME
    try:
        out = subprocess.run(["gh", "pr", "view", *([ref] if ref else []), *(["-R", repo] if repo else []), "--json",
                              "statusCheckRollup,mergeStateStatus,headRefOid,number,url,headRefName,headRepository,baseRefName"],
                             cwd=cwd, capture_output=True, text=True, timeout=timeout)
        if out.returncode != 0:
            return f"gh failed: {out.stderr.strip()}"
        view = json.loads(out.stdout)
        rollup = view.get("statusCheckRollup") or []
    except (OSError, subprocess.SubprocessError, ValueError, AttributeError) as e:
        return f"gh failed: {e}"
    if not rollup:
        return "no checks reported yet"
    h = Head(view, cwd, deadline)
    if seen is not None:
        seen.update(view=view, head=h)
    # The rollup lists every workflow run on the head: a PR whose first Review Gate run failed
    # (body lacked `## Review`) keeps that red run after a newer run goes green. GitHub already
    # collapses re-attempts *within* a run (only the latest attempt is listed), so identity is the
    # run id in detailsUrl (/actions/runs/<run>/job/<job>), not the name. Per (workflow, job name),
    # the newest run supersedes older runs (by the run's first startedAt over all its jobs, ISO-8601 UTC), and every
    # same-named job inside that run is a distinct job that must be green on its own: a later green
    # job (e.g. one with `needs:`) never hides an earlier failed sibling. Runs tied on startedAt
    # cannot be ordered, so all of them count (fail closed). The workflow is identified by the run's
    # file path and event from the Actions API, never by the editable `name:` (a PR can add a workflow
    # named `CI` whose green job would otherwise supersede the real CI failure), and an entry counts as
    # that run's job only when h.prov() authenticates it: the jobs API lists its job id in that run with
    # the same name and conclusion, and the check run is that job's own (h.ident: a forged check run
    # copying an old green job's URL with a later startedAt must not supersede a newer failed run).
    # Status contexts, third-party check runs, another PR's runs on a shared head sha, and any entry
    # without startedAt or an authenticated run of THIS PR are never collapsed and must be green on their own.
    groups, latest, run_start = {}, [], {}
    # Only a run that holds a non-SUCCESS entry can have anything to prove: a run whose every job is SUCCESS has no
    # red job to hide and no red job of another run to supersede (a name with only SUCCESS entries has nothing
    # to supersede), so it takes no provenance lookup (one jobs call per run). A run that does hold one is looked
    # up with ALL its jobs, because a run starts when its first job does. A long rollup of green runs no longer
    # spends the budget the few red ones need, and the budget grows by PER_RUN_EXTRA_S per run still to look up
    # (at most RUN_EXTRA_MAX_S, so a promotion's freshness check keeps its own budget under the hook's).
    # (workflow, event, name) comes from the run map (no jobs call), so a same-named job in an unrelated workflow
    # does not pull its run into the lookups.
    def wf_name(e):
        m = RUN_ID.search(e.get("detailsUrl") or "")
        return (h.workflows.get(m.group(1)), check_label(e)) if m and m.group(1) in h.workflows else None
    open_names = {k for e in rollup if not required_ok(e) and (k := wf_name(e))}
    runs_to_look_up = {RUN_ID.search(e["detailsUrl"]).group(1) for e in rollup if wf_name(e) in open_names}
    h.deadline = min(h.deadline + min(RUN_EXTRA_MAX_S, PER_RUN_EXTRA_S * len(runs_to_look_up)), HOOK_END)
    for e in rollup:
        # gh serializes a missing startedAt as the zero time "0001-01-01T00:00:00Z", not null
        m = RUN_ID.search(e.get("detailsUrl") or "")
        if (e.get("startedAt") or "") > "0002" and m and m.group(1) in runs_to_look_up and (wf := h.prov(e)):
            run_key = RUN_ID.search(e["detailsUrl"]).group(1)
            # A run starts when its first job does, across ALL its jobs: a dependency-delayed job
            # in an older run must not make that run outrank a newer one.
            run_start[run_key] = min(run_start.get(run_key, e["startedAt"]), e["startedAt"])
            groups.setdefault((wf, e.get("name")), {}).setdefault(run_key, []).append(e)
        else:
            latest.append(e)
    for runs in groups.values():
        newest = max(run_start[k] for k in runs)
        latest += [e for k, es in runs.items() if run_start[k] == newest for e in es]
    bad = [e for e in latest if not green(e)]
    waived = [e for e in bad if billing_failure(h, e)] if waive and waiver_applies(view, waive) else []
    bad = [e for e in bad if not any(e is w for w in waived)]
    required, why = read_policy(h)
    doc_waived, base_req = doctor_waived(h, view, bad, required, why) if doctor and doctor_applies(view, doctor) else ([], None)
    bad = [e for e in bad if not any(e is w for w in doc_waived)]
    req_lines, advisory = [], []
    forced = admin  # --admin always reads the rulesets and takes no advisory exemption, whatever the policy file says
    if required is not None or why or forced:  # opted in (or the file is unreadable): requirements and advisory list
        if why:
            h.failed.append((POLICY_FILE, why))
        req = set(required or ())
        if view.get("baseRefName"):
            req |= base_req if base_req is not None else branch_required(h, view["baseRefName"])
        else:
            h.failed.append(("rules", "no base branch"))
        for name, pin in sorted(req, key=repr):
            matches = [e for e in latest if check_label(e) == name and h.satisfies(e, pin)]
            if not matches:
                req_lines.append(f"required check {name} is MISSING on {h.sha}")
            req_lines += [f"required check {name} is {check_state(e)} on {h.sha}" for e in matches
                          if not required_ok(e) and not any(e is w for w in waived)]
        names = {n for n, _ in req}
        advisory = [] if forced else [(e, p) for e in bad if (p := advisory_path(h, e, names))]
        if h.failed:  # any lookup that did not resolve turns the exemption off (never "none required")
            advisory = []
            if forced:  # and an --admin merge cannot go on with any lookup unresolved (it skips what they would enforce)
                req_lines.append("required-check lookup unavailable under --admin")
        bad = [e for e in bad if not any(e is a for a, _ in advisory)]
    adv_lines = [f"advisory check {check_label(e)} is {check_state(e)} (pinned advisory: {p}); not blocking"
                 for e, p in advisory]
    if CUT_SHORT:  # a lookup a time limit cut short: never "all green", whatever that lookup was
        return OUT_OF_TIME
    if not bad and not req_lines:
        if seen is not None:
            seen["waived"] = waived
        if notes is not None:
            notes += adv_lines + [f"WAIVED billing-failed check {check_label(e)} (run {RUN_ID.search(e['detailsUrl']).group(1)}, "
                                  f"head {h.sha}) under not-green-ok {NOT_GREEN_REASON}: log it on ask#463" for e in waived]
            notes += [f"WAIVED doctor check (run {RUN_ID.search(e['detailsUrl']).group(1)}, head {h.sha}) under "
                      f"not-green-ok {DOCTOR_WAIVER_REASON}: log it on ask#463" for e in doc_waived]
        return ""
    return "; ".join(filter(None, [", ".join(f"{check_label(e)}: {check_state(e)}" for e in bad), *req_lines,
                                   *adv_lines, *(f"required-check lookup unavailable: {s} {w}; using the all-green rule"
                                                 for s, w in h.failed)]))


# Plan S2b steps 3-4, plans/2026-11-16-unforgeable-required-checks.md in agents-environment-config: the aec script
# that decides whether the latest guard attempt for a PR has its own App success. Vendored byte-identical from a
# released aec tag next to this file; absent until a released tag carries it.
FRESHNESS_SCRIPT = Path(__file__).with_name("check-guard-freshness.py")
FRESH_BUDGET_S = 20  # the open-PR lookup plus the script's two paginated listings, under hooks.json's timeout_ms


# INTERIM one-time guard bootstrap, Matt's M4 approval (relayed by Program Cop · nevar.io, nevar-platform-ops#549):
# bernierllc/nevar-api PR 184 promotes the App-publisher guard to main, so the guard run that would publish its App
# check only exists once 184 is on main. Waives ONLY the freshness script's exit 1 with the "no App check of its own"
# reason, for that repo and PR number (never a SHA: nevar-api tracks this file, so no SHA can name the final head),
# and only before the expiry. Every other check in stale_guard still runs. Removed in the PR right after the merge.
BOOTSTRAP_WAIVER = ("bernierllc/nevar-api", 184, datetime.datetime(2027, 1, 2, tzinfo=datetime.timezone.utc))
BOOTSTRAP_HOST = "github.com"
# The freshness script's own sentence (check-guard-freshness.py), anchored so no other diagnostic can carry it.
BOOTSTRAP_REASON = ("::error::guard check not fresh for PR #{number} at {sha}: "
                    "latest guard attempt {attempt} has no App check of its own (an older success does not count)")
BOOTSTRAP_ATTEMPT = re.compile(r"\d+-\d+")


def bootstrap_waived(host, repo, number, sha, detail):
    """True only for the one waived host + repo + PR, when the WHOLE diagnostic is the one freshness sentence for
    this PR and pinned head, before the expiry. It follows the PR's live head (no SHA can be named, see above);
    the merge's --match-head-commit pin and every other check still apply to whatever head that is."""
    w_repo, w_number, w_expiry = BOOTSTRAP_WAIVER
    prefix, suffix = BOOTSTRAP_REASON.split("{attempt}")
    prefix, suffix = prefix.format(number=number, sha=sha), suffix
    return (host == BOOTSTRAP_HOST and repo == w_repo and number == w_number
            and detail.startswith(prefix) and detail.endswith(suffix)
            and BOOTSTRAP_ATTEMPT.fullmatch(detail[len(prefix):len(detail) - len(suffix)]) is not None
            and datetime.datetime.now(datetime.timezone.utc) < w_expiry)


def stale_guard(h, sha):
    """'' when a merge commit into main may go ahead, else why not. Runs right before the merge, on the pinned head,
    every time (no cached verdict). Two checks, in the plan's order:
    1. exactly one open PR, this one, has sha as its head: a second PR on the same SHA shares its check suites, so
       its later success could stand in for this PR's failed guard attempt (step 4);
    2. check-guard-freshness.py must exit 0 (step 3), on every promotion: never scoped by whether the App has
       published on the head, because a guard attempt that fails before publishing its App check is exactly the
       case that must refuse (RULING 7383460862). The script owns CHECKS_APP_ID and reads it from the environment."""
    deadline = min(time.monotonic() + FRESH_BUDGET_S, HOOK_END)
    number = h.view.get("number")
    if sha != h.sha:
        return f"the pinned head {sha} is not PR #{number}'s head {h.sha or '(unknown)'}"
    # The open-PR list, not commits/{sha}/pulls: that omits open PRs once the SHA is on the default branch
    # (a repo whose default branch is staging), so it would refuse every promotion there.
    rows, why = _api(h.view, "pulls?state=open&per_page=100",
                     f'.[] | select(.head.sha == "{sha}") | .number', h.cwd, deadline)
    if why:
        return f"can't list the open PRs whose head is {sha} ({why}); try again"
    if rows != [number]:
        return (f"open PRs with head {sha}: {', '.join(f'#{n}' for n in rows) or 'none'}, not just #{number}. "
                "PRs sharing a head SHA share its check suites, so close the other PR or move its branch first")
    if not FRESHNESS_SCRIPT.is_file():
        return (f"{FRESHNESS_SCRIPT.name} is not vendored next to "
                "pr-guard.py, so the guard check's freshness can't be evaluated. Install a pr-merge-flow release "
                "that vendors it")
    m, timeout = PR_URL.fullmatch(h.view.get("url") or ""), _left(deadline, FRESH_BUDGET_S)
    if not m or timeout is None:
        return "no PR URL or no time left to run the freshness check; try again"
    try:
        out = subprocess.run([sys.executable, str(FRESHNESS_SCRIPT), "--pr", str(number), "--head-sha", sha],
                             env={**os.environ, "REPO": m.group(2), "GH_HOST": m.group(1)}, cwd=FRESHNESS_SCRIPT.parent,
                             capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.SubprocessError) as e:
        return f"the freshness check could not run ({e}); try again"
    detail = (out.stderr or out.stdout).strip() or f"exit {out.returncode}"
    if out.returncode == 1 and bootstrap_waived(m.group(1), m.group(2), number, sha, detail):
        return ""
    if out.returncode == 1:
        return f"the guard check is not fresh ({detail}). Re-run the guard job on PR #{number}, then merge"
    if out.returncode:
        return f"the guard check's freshness could not be evaluated ({detail}); try again"
    return ""


def env_split_string(cmd):
    """True when an `env` command (any path, bare or behind a wrapper) takes a split-string option: any short
    option word holding an `S` (`-S`, `-Sgh`, `-vS`, `-uXS`), `--split-string[=]` or a prefix
    of it. The string is never parsed: re-implementing env's splitting lost a block in 1.5.2-1.5.4. A NAME=value
    word ends env's options. Any other option word or option value that is not a plain word (`$`, a backtick,
    a brace, `$'…'`, a glob) may become -S once the shell expands it, so it counts too."""
    for argv in segments(cmd, raw=True):
        if argv[:1] != ["env"]:
            continue
        k, value = 1, False
        while k < len(argv):
            w = argv[k]
            k += 1
            if not value and ASSIGN.match(w):
                break
            if not literal(w):
                return True
            if value:
                value = False
                continue
            if w == "-":  # same as -i
                continue
            if w == "--" or not w.startswith("-"):
                break
            if w.startswith("--"):
                name = w[2:].split("=", 1)[0]
                if len(name) and "split-string".startswith(name):
                    return True
                value = "=" not in w and any(o.startswith(name) for o in ("unset", "chdir", "argv0"))
                continue
            if "S" in w:  # anywhere in the cluster, even as -u's value (`-uXS`): fail closed
                return True
            m = re.match(r"-[^uCPa]*[uCPa]", w)  # the first option taking a value; nothing glued = the next word
            value = bool(m and m.end() == len(w))
    return False


def polls(cmd):
    segs = list(segments(cmd))
    heads = [a[0] for a in segs]
    reads = [a for a in segs if tuple((gh_words(a) or ([],))[0][:2]) in STATUS_READS]  # gh_words owns "is this gh"
    if "sleep" not in heads or not reads:
        return False
    # One sleep and one read after a merge is a verify, not a poll. The merge is found by command tokens
    # (gh_pr, as merge_calls does), never by words inside an argument. The allowance is exactly two commands
    # after the merge, the sleep then the read: any further segment (a pipeline, xargs, watch, a wrapper, a
    # subshell, a loop body) may run the read repeatedly, so it stays a poll.
    # Only a call that can merge counts. `--disable-auto` (cancels auto-merge) and `--help`/`-h` may merge nothing,
    # so any of them among the tokens, in any form or position, rules the call out: no value parsing and no
    # last-wins (the options are independent, so one's `=false` says nothing about another). Fails closed.
    merged = next((i for i, a in enumerate(segs) if (gh_pr(a) or ("",))[0] == "merge"
                   and not {t.split("=", 1)[0] for t in merge_args(a)[1]} & {"--disable-auto", "--help", "-h"}), None)
    looped = any(h in ("for", "while", "until", "done") for h in heads)
    if merged is None or looped or heads.count("sleep") != 1:
        return True
    tail = segs[merged + 1:]
    return not (len(tail) == 2 and tail[0][0] == "sleep" and tail[1] in reads)


def join_continuations(cmd):
    """Delete backslash-newline as the shell does before running: everywhere except inside single quotes.

    ponytail: a flat quote scan. When it can't follow the quoting (a heredoc, `$(...)`, a backtick, `$'...'`, a
    quote in a comment), every backslash-newline is joined: that only means more is checked.

    Bash does not continue a comment: a comment ending in a backslash ends at its newline, so that newline stays.
    """
    comments = shell_comments(cmd)
    for c in comments:  # \x01 keeps the comment's newline out of the join below, then comes back as a newline
        if c.endswith("\\"):
            cmd = cmd.replace(c + "\n", c + "\x01")
    return _join_continuations(cmd, comments).replace("\x01", "\n")


def _join_continuations(cmd, comments):
    if re.search(r"<<|`|\$\(|\$'", cmd) or any(re.search(r"['\"]", c) for c in comments):
        return cmd.replace("\\\n", "")
    out, i, quote = [], 0, None
    while i < len(cmd):
        c = cmd[i]
        if c == "\\" and quote != "'" and i + 1 < len(cmd):
            out.append("" if cmd[i + 1] == "\n" else cmd[i:i + 2])
            i += 2
            continue
        if c in "'\"" and quote in (None, c):
            quote = None if quote else c
        out.append(c)
        i += 1
    return "".join(out)


# Environment variables that change which repo or host a `gh` call reaches. The guard's own lookups run in the
# guard's environment, so a merge that sets, clears or hides one of these would go somewhere other than where the
# guard looked. HOME is read as a plain word only when it isn't `$HOME`, `${HOME}` or a path part. BASH_ENV,
# SHELLOPTS and BASHOPTS make a shell load a file or turn on `allexport` before it runs the command.
SELECTOR_MENTION = re.compile(r"GH_REPO|GH_HOST|GH_ENTERPRISE_TOKEN|GITHUB_ENTERPRISE_TOKEN|GH_CONFIG_DIR|XDG_CONFIG_HOME"
                              r"|BASH_ENV|SHELLOPTS|BASHOPTS|[-+]o\s*(?:allexport|keyword)|(?<![\w$/{])HOME(?![\w}])")
SELECTOR_ENV = ("GH_REPO", "GH_HOST", "GH_ENTERPRISE_TOKEN", "GITHUB_ENTERPRISE_TOKEN", "GH_CONFIG_DIR", "XDG_CONFIG_HOME")
# Builtins that assign or export a variable by a name the text may not spell (`export "$n=x"`, `read "$n"`), or that
# redefine what the word `gh` runs (`alias gh='gh -R owner/red'`, `function gh { … }`, `enable -n`).
ENV_SETTERS = {"export", "declare", "typeset", "readonly", "local", "eval", "source", "read", "mapfile", "readarray",
               "getopts", "let", "unset", "alias", "unalias", "function", "shopt", "enable"}
# A shell started by the command runs its own text, which this guard does not parse (`bash -c '. f; gh pr merge …'`).
SHELLS = {"bash", "sh", "zsh", "dash", "ksh", "ash", "fish", "csh", "tcsh"}
FUNC_DEF = re.compile(r"[\w.:-]+\s*\(\s*\)")  # `gh() { … }`
SOURCE_SAFE_FIRST = {"git", "gh", "ls", "cd", "cat", "rm", "cp", "mv", "grep", "find", "echo", "diff", "test", "["}
# `gh pr merge` options whose value is free text the merge sends (the commit subject and body), not a command.
TEXT_FLAGS = {"--subject", "-t", "--body", "-b"}


def drop_text_args(toks):
    """toks without the literal value of a commit subject/body option, so a `--subject 'fix GH_REPO handling'` or
    `--body export` is not read as a selector or a builtin. Only a value with no `$` or backtick goes (the shell
    expands those into something else), and never an operator token."""
    out, skip = [], False
    for t in toks:
        if skip:
            skip = False
            if not re.search(r"[$`]", t) and not (t and set(t) <= OPERATORS):
                continue
        if t in TEXT_FLAGS:
            skip = True
        elif re.match(r"--(?:subject|body)=", t) and not re.search(r"[$`]", t):
            t = t.split("=", 1)[0] + "="
        out.append(t)
    return out


# git and gh run an argument as a command in some subcommands (`git submodule foreach`, `rebase --exec`, `bisect run`,
# `-c alias.x=!…`, `fetch --upload-pack`, `gh extension exec`, `gh alias set --shell`), so for them a shell name is
# data only after a subcommand that never does. Everything else in SOURCE_SAFE_FIRST only reads or moves files.
GIT_DATA_SUBCOMMANDS = {"status", "log", "diff", "show", "branch", "checkout", "switch", "add", "commit", "restore",
                        "rev-parse", "rev-list", "remote", "tag", "stash", "reset", "ls-files", "ls-remote",
                        "merge-base", "worktree", "config", "push", "fetch", "pull", "merge", "rebase", "cherry-pick",
                        "revert", "clone"}
GH_DATA_SUBCOMMANDS = {"pr", "issue", "run", "repo", "api", "release", "label", "search", "status", "workflow"}
GIT_EXEC_OPTIONS = ("-c", "-x", "--exec", "--upload-pack", "--receive-pack", "--ssh-command", "--exec-path", "--tree-filter")


GIT_EXEC_SUBCOMMANDS = {"push", "fetch", "pull", "clone", "ls-remote", "rebase"}  # the ones that take an exec option


def is_exec_option(arg, abbreviated):
    """Git accepts any unambiguous prefix of a long option (`--upload-p` is `--upload-pack`). Where the command takes an
    exec option at all (`abbreviated`), every `--x...` that prefixes one counts, ambiguous or not; elsewhere `--u` is
    `status --untracked-files`, so only the full name counts. Short options are exact."""
    name = arg.split("=", 1)[0]
    if abbreviated and name.startswith("--") and len(name) > 2:
        return any(o.startswith(name) for o in GIT_EXEC_OPTIONS if o.startswith("--"))
    return name in GIT_EXEC_OPTIONS


def shell_name_is_data(words):
    """True when a shell name among a statement's words is an argument to a command that only reads or moves around
    (`grep bash`, `cd /tmp/bash`, `git log --grep bash`), not a command it runs."""
    first = words[0]
    if first not in SOURCE_SAFE_FIRST:
        return False
    if first == "find":
        return not any(a in ("-exec", "-execdir", "-ok", "-okdir") for a in words)
    if first in ("git", "gh"):
        args, i = words[1:], 0
        while i < len(args) and args[i].startswith("-"):  # global options; `-C <dir>` takes a value
            i += 2 if args[i] == "-C" else 1
        sub, rest = (args[i] if i < len(args) else None), args[i + 1:]
        takes_exec = first == "git" and sub in GIT_EXEC_SUBCOMMANDS
        if (any(is_exec_option(a, True) for a in args[:i]) or any(is_exec_option(a, takes_exec) for a in rest)
                or (sub == "clone" and "-u" in rest)):  # `clone -u` is `--upload-pack`; blocked even after `--` (a repo named -u): finding the real `--` needs each option's arity, which is how `--template -- -u bash` slipped through
            return False
        allowed = GIT_DATA_SUBCOMMANDS if first == "git" else GH_DATA_SUBCOMMANDS
        return sub in allowed and not any(a in ("foreach", "run", "exec") for a in rest[:2])
    return True


def selector_risk(cmd):
    """Why a command that merges a PR may reach a different repo or host than the guard checks, or None.

    One fail-closed rule instead of reading the shell: it scans the text, so it does not depend on segments()
    finding the merge. When `gh` and `merge` both appear, the command must not (1) spell a selector variable
    (GH_REPO, GH_HOST, … in any quoting), (2) use a builtin that sets a variable by a name it need not spell
    or changes what `gh` runs (ENV_SETTERS, `printf -v`, `set` with the `a`/`k` options, `.`/`source`, a
    `name() { … }` definition), (3) start a nested shell (SHELLS), or (4) put `env` next to an expansion or next
    to a selector the guard itself inherited. A literal commit subject/body is text, not a command. The way out
    is `-R owner/repo` (or `-R host/owner/repo`).

    Threat model: this guards against an agent's mistake, not a hostile shell; authoritative enforcement is the
    server-side ruleset and review-gate's merge-guard.

    shortcut: a selector exported by the shell before the hook runs is seen only when `env` is in the command;
    a name built from pieces at run time (`GH_$x`) is not seen. Upgrade when one bites.
    """
    raw_text = re.sub(r"[\\'\"]", "", cmd)
    if not (re.search(r"\bgh\b", raw_text) and re.search(r"\bmerge\b", raw_text)):
        return None
    toks = shell_tokens(strip_comments_and_heredocs(cmd))
    if toks is None:  # unparseable: split on every operator character, as segments() does
        toks = [t for part in re.split(r"([;&|()\n])", cmd) for t in ([part] if part in OPERATORS else part.split())]
        text = raw_text
    else:
        toks = [t.translate(UNHIDE) for t in toks]
        toks = drop_text_args(toks) if "<<" not in cmd else toks
        # a heredoc body is not in the tokens, so a command with one is scanned as written
        text = raw_text if "<<" in cmd else " ".join(toks)
    m = SELECTOR_MENTION.search(text) or FUNC_DEF.search(text)
    if m:
        return m.group(0)
    stmt = []
    for t in toks + [";"]:
        if not (t and set(t) <= OPERATORS):
            stmt.append(t)
            continue
        words, stmt = stmt, []
        # `grep bash`, `cd /tmp/bash`: a shell name is data when the command only reads or moves around
        shell_is_data = shell_name_is_data(drop_leading_prefixes(words) or [""])
        for i, w in enumerate(words):
            rest = words[i + 1:]
            if w in ENV_SETTERS:
                return w
            if not shell_is_data and os.path.basename(w) in SHELLS:
                return "a nested shell (" + w + ")"
            if w == "." and words[0] not in SOURCE_SAFE_FIRST:
                return w
            if w == "printf" and any(a.startswith("-v") for a in rest):
                return "printf -v"
            if w == "set" and any(re.fullmatch(r"[-+][A-Za-z]*[ak][A-Za-z]*", a) for a in rest):
                return "set " + next(a for a in rest if re.fullmatch(r"[-+][A-Za-z]*[ak][A-Za-z]*", a))
            if os.path.basename(w) == "env" and (re.search(r"[$`]", text) or any(os.environ.get(n) for n in SELECTOR_ENV)):
                return "env with an expansion or an inherited selector"
    return None


def check(cmd, cwd, notes=None):
    """Return a block message, or None to allow. Lines the model should see on an allowed merge go to notes.

    Runs under a SIGALRM watchdog set just inside the hook budget: anything still running when it fires raises
    OutOfTime, which no allow-on-error handler catches, and the command is refused. A hook that hits
    hooks.json's timeout would let the command through instead."""
    global HOOK_END
    HOOK_END = time.monotonic() + HOOK_BUDGET_S

    def _alarm(*_):
        raise OutOfTime

    # shortcut: no watchdog off the main thread or without setitimer (Windows); the per-call deadlines remain
    armed = hasattr(signal, "setitimer") and threading_main()
    if armed:
        prev = signal.signal(signal.SIGALRM, _alarm)
        signal.setitimer(signal.ITIMER_REAL, max(HOOK_BUDGET_S - 0.5, 0.01))
    try:
        try:
            return _check(cmd, cwd, notes)
        finally:  # the timer is one-shot: once this line runs (or the alarm has fired) no alarm can follow
            if armed:
                signal.setitimer(signal.ITIMER_REAL, 0)
    except OutOfTime:  # raised in _check or on entry to the inner finally
        return f"Blocked: {OUT_OF_TIME}."
    finally:
        if armed:
            signal.signal(signal.SIGALRM, prev)


def threading_main():
    import threading
    return threading.current_thread() is threading.main_thread()


def _check(cmd, cwd, notes=None):
    # The shell deletes backslash-newline (outside single quotes) before running, so detectors see the joined
    # text; the mention scan also sees the raw text, where a quoted `\<newline>@codex` stays a mention.
    raw, cmd = cmd, join_continuations(cmd)
    if polls(cmd):
        return ("Blocked: never poll: run `gh pr checks <n> --watch --fail-fast` in the background "
                "and let the harness wake you.")
    if (codex_mention_post(cmd, cwd) or codex_mention_post(raw, cwd)) and not has_override(cmd, "codex-review-ok"):
        return ("Blocked: this comment mentions the Codex bot, which starts a Codex review on Matt's quota. "
                "Codex reviews a PR's first head only. For a later head, run a fallback reviewer and add "
                "`Fallback review: <reviewer> on <sha> — verdict: <clean|findings fixed>` to the PR's "
                "## Review section. Only when Matt explicitly asked for a Codex review here, add "
                "`# codex-review-ok: <reason>` (the colon is optional) to the command.")
    block = body_file_block(cmd, cwd)
    if block and not has_override(cmd, "codex-review-ok"):
        return block
    sel = selector_risk(cmd)
    if sel:
        return (f"Blocked: this merge command uses {sel}, which can send the merge to a different repo or host than the "
                "one the guard checks. Pass the target as `-R owner/repo` (or `-R host/owner/repo`) and drop the "
                "GH_*/HOME/config-variable settings, `export`/`eval`/`source`-style builtins and `env` wrapper "
                "from the command that merges.")
    if (re.search(r"\bgh\b", re.sub(r"[\\'\"]", "", cmd)) and re.search(r"\bmerge\b", cmd)
            and shell_tokens(strip_comments_and_heredocs(cmd)) is None):
        return ("Blocked: can't parse this command, and it may merge a PR. Run the merge on its own, as one plain "
                "`gh pr merge …` call.")
    calls = list(merge_calls(cmd, cwd))
    # First pass, no lookups: the refusals a merge the parser did read gets whatever else the command holds.
    for d, ref, toks, repo in calls:
        if repo is None:
            return ("Blocked: can't parse this merge (a short-flag cluster such as `-dR x` or `-st 5`). "
                    "Spell each flag separately and pass the repo as a standalone `-R owner/repo`.")
        if doctor_sha(cmd) and (flag_on(toks, ("--admin",)) or waiver_sha(cmd)):
            return ("Blocked: the doctor-only not-green-ok waiver never takes --admin and is never combined with the "
                    "ask#463 marker: use one marker, without --admin.")
        # The --admin exception (admin_refusal) is vetted after the lookups; a `--disable-auto` call skips those, so it gets none.
        if flag_on(toks, ("--admin",)) and (not waiver_sha(cmd) or flag_on(toks, ("--disable-auto",))):
            return "Blocked: never bypass required checks with --admin; fix the red check or ask Matt."

        if flag_on(toks, ("--auto",)):
            return ("Blocked: never `--auto`: Review Gate does not re-run on late review or thread events, "
                    "so auto-merge can land a PR a late P2 should have stopped. Hand the PR to the repo's "
                    f"traffic cop, which merges with `gh pr merge {ref or '<n>'} --squash --match-head-commit <sha>` "
                    "(`--merge` for promotions into main).")
        heads = [t.partition("=")[2] for t in toks if t.partition("=")[0] == "--match-head-commit"]
        if not flag_on(toks, ("--disable-auto",)) and (not heads or not re.fullmatch(r"[0-9a-f]{40}", heads[-1])):
            return (f"Blocked: pin the reviewed head with its full 40-hex SHA: `gh pr merge {ref or '<n>'} --squash --match-head-commit <sha>` "
                    "(`--merge` for promotions into main), so a push after review cannot be merged unreviewed.")
    # A merge the parser recognised must be one plain gh call (merge_alone): nothing else may run beside it, and
    # a redirection cannot fake `--disable-auto` (`> --disable-auto`). Known gap, not closed here: a gh or merge
    # spelled with `$'...'`/`$"..."` quoting (`$"gh" pr merge`), also after a comment or quoted `$'`, is not
    # recognised at all, so it never reaches this line; plans/2026-12-06-pr-guard-quoting-scanner.md owns the fix.
    if calls and not merge_alone(cmd):
        return RUN_ALONE
    for d, ref, toks, repo in calls:
        # merges nothing: cancels an enabled auto-merge (--auto, and --admin alongside it, blocked above). Only when on:
        # `--disable-auto=false` leaves the option off, so that call merges and takes the full checks.
        if flag_on(toks, ("--disable-auto",)):
            continue
        heads = [t.partition("=")[2] for t in toks if t.partition("=")[0] == "--match-head-commit"]
        seen, kept = {}, []
        marker = waiver_sha(cmd)
        if marker and waiver_expired():
            return (f"Blocked: the ask#463 not-green-ok waiver and --admin exception expired after {NOT_GREEN_UNTIL} (UTC). "
                    "Its retirement is owned by the AEC traffic cop (tracked on ask#463): drop the marker and merge the "
                    "plain way, or ask the AEC cop to extend it in a new pr-merge-flow release.")
        doc_marker = doctor_sha(cmd)
        if doc_marker and waiver_expired():
            return (f"Blocked: the doctor-only not-green-ok waiver expired after {NOT_GREEN_UNTIL} (UTC). Its retirement "
                    "is owned by the AEC traffic cop (tracked on ask#463): drop the marker and merge the plain way, or "
                    "ask the AEC cop to extend it in a new pr-merge-flow release.")
        why = not_green(ref, repo, d, kept, seen, marker if heads[-1] == marker else None,
                        admin=flag_on(toks, ("--admin",)), doctor=doc_marker if heads[-1] == doc_marker else None)
        if not why and flag_on(toks, ("--admin",)):
            denied = admin_refusal(seen["head"], seen["view"], marker if heads[-1] == marker else None, seen.get("waived"))
            if denied:
                return f"Blocked: never bypass required checks with --admin ({denied}); fix the red check or ask Matt."
            kept.append(f"ADMIN merge (--admin) of {ref or 'this branch'} on head {heads[-1]} under not-green-ok "
                        f"{NOT_GREEN_REASON}: log it on ask#463")
        if notes is not None and not why:
            notes += kept
        if why:
            return (f"Blocked: checks are not all green for {ref or 'this branch'} ({why}): "
                    "wait for them (`gh pr checks <n> --watch --fail-fast` in the background) or fix the red "
                    "check, then merge.")
        # Promotions into main merge by merge commit; squash and rebase merges into main are not promotions.
        # No method flag counts as a merge commit: an interactive gh asks for the method after this hook ran.
        if (not flag_on(toks, ("--squash", "-s")) and not flag_on(toks, ("--rebase", "-r"))
                and seen and seen["view"].get("baseRefName") == "main"):
            why = stale_guard(seen["head"], heads[-1])
            if why:
                return f"Blocked: merge into main refused for {ref or 'this branch'}: {why}."
    if draft_violation(cmd) and not draft_mode():
        return ("Blocked: PRs open ready for review, never as drafts. Drop --draft / --undo. "
                "If the user explicitly asked for a draft, ask them to run it with `! gh pr create --draft ...`, "
                "or set aec's pr_open_mode to draft.")
    for d in pr_create_dirs(cmd, cwd):
        if d.startswith(WRAPPED):
            return ("Blocked: `gh pr create` behind a wrapper (`env`, `sudo`, `command -p`/`--`, …) runs in a "
                    "directory the guard can't resolve, so it can't check for an unpinned fork. Pass "
                    "`-R <owner>/<repo>`, or run `gh pr create` without the wrapper.")
        # A dir with $ or a backtick can't be resolved statically: skip, don't block.
        try:
            fork = None if "$" in d or "`" in d else unpinned_fork(d)
        except OutOfTime:
            return f"Blocked: {OUT_OF_TIME}."
        if fork:
            return (f"Blocked: {fork} has no `gh repo set-default`, so `gh pr create` would open the "
                    "PR on the upstream repo. Pass `-R <owner>/<repo>` or run "
                    "`gh repo set-default <owner>/<repo>` first.")
    # Before the sync-base early return: that comment waives only the base-sync check, never this one.
    if env_split_string(cmd):
        return ("Blocked: `env -S` / `--split-string` runs a string the guard can't read the way env does. "
                "Run the command directly, or as `env NAME=value gh …`.")
    if any(re.match(r"#\s*sync-base:", c) for c in shell_comments(cmd)):  # a real shell comment, not quoted text
        return None
    for d, sub, refs in sync_calls(cmd, cwd):
        if "$" in d or "`" in d:
            return (f"Blocked: `git {sub}` runs in a directory the guard can't resolve ({d}). "
                    "Don't sync the base into every worktree in a loop: most of those PRs are already "
                    "mergeable, and each sync restarts their CI and review. Run it per worktree with a "
                    "literal path so each PR is checked, or add `# sync-base: <reason>` if you need a "
                    "specific base commit.")
        try:
            state = pr_state(d)
        except OutOfTime:
            return f"Blocked: {OUT_OF_TIME}."
        if not state:
            continue
        base, status = state
        if names_base(refs, base) and status in MERGEABLE:
            return (f"Blocked: this branch's PR into `{base}` is {status}, so GitHub can already merge it. "
                    f"Pulling `{base}` in restarts CI and review for nothing. Sync only when "
                    "`gh pr view --json mergeStateStatus` says DIRTY (a conflict). To land the PR: "
                    "hand it to the repo's traffic cop: `gh pr merge <n> --squash --match-head-commit <sha>` (or `--merge` for promotions). If you truly need "
                    f"a commit from `{base}` (a fix your tests depend on), add `# sync-base: <reason>`.")
    return None


def payload_cwd(payload, inp):
    """The dir the command runs in, ahead of the session cwd: Gemini run_shell_command passes it as
    tool_input.dir_path, Codex exec_command as tool_input.workdir (1.6.3)."""
    return next((d for d in (inp.get("dir_path"), inp.get("workdir"), payload.get("cwd")) if d and isinstance(d, str)),
                os.getcwd())


def main():
    # Same payload handling as review-gate's merge-guard.py: any routed tool carrying a command is checked, whatever
    # the harness names it (`Bash`, `mcp__…__Bash`, `run_shell_command`) and whether it says tool_input or input; the
    # old `tool_name == "Bash"` allow-list let every other shape through unchecked. Text that is not JSON passes
    # unchecked (as before); a payload that is not an object raises and the __main__ handler blocks, and so does a
    # command that is present but not a string (a list is the Codex shell tool's shape): never skipped as "no command".
    try:
        data = json.load(sys.stdin)
    except ValueError:
        return 0
    inp = data.get("tool_input") or data.get("input") or {}
    if not isinstance(inp, dict):  # a text-argument tool such as apply_patch is not a shell call, a shell tool is
        if re.search(r"bash|shell", str(data.get("tool_name") or data.get("toolName") or ""), re.I):
            raise TypeError(f"{type(inp).__name__} tool_input on a shell tool")
        return 0
    cmd = inp.get("command") or inp.get("cmd") or ""
    if not cmd:  # a tool with no command (Edit, Read) is not a shell call
        return 0
    if not isinstance(cmd, str):
        raise TypeError(f"command is {type(cmd).__name__}, not a string")
    notes = []
    msg = check(cmd, payload_cwd(data, inp), notes)
    if msg:
        print(msg, file=sys.stderr)
        return 2
    if notes:  # exit-0 stdout reaches the model only as hookSpecificOutput.additionalContext JSON
        print(json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse", "additionalContext": "\n".join(notes)}}))
    return 0

def fb_log(subject: str, severity: str, summary: str) -> None:
    """Best-effort feedback-loop capture: a missing or failing store never affects this hook."""
    import os
    import subprocess
    candidates = [os.environ.get("AGENT_FEEDBACK_BIN"),
                  Path(os.environ.get("CLAUDE_PROJECT_DIR", ".")) / ".claude/skills/feedback-loop/scripts/feedback.py",
                  Path.home() / ".claude/skills/feedback-loop/scripts/feedback.py"]
    for c in candidates:
        if c and Path(c).is_file():
            try:
                subprocess.Popen(["python3", str(c), "log", subject, "--reporter", "hook",
                                  "--severity", severity, "--summary", summary, "--quiet"],
                                 stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                 stderr=subprocess.DEVNULL, start_new_session=True)
            except OSError:
                pass  # best-effort by design: feedback must never break the hook
            return


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as exc:  # fail closed: PreToolUse blocks only on exit 2, and a crash (exit 1) would allow
        fb_log("hook:pr-merge-flow/pmf-pr-guard", "high", f"pr-guard crashed: {type(exc).__name__}")
        import traceback
        traceback.print_exc()
        print(f"Blocked: pr-guard crashed ({type(exc).__name__}: {exc}), so the command was not checked.",
              file=sys.stderr)
        sys.exit(2)
