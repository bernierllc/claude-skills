#!/usr/bin/env python3
"""PreToolUse guard against destructive shell commands (Claude Code Bash hook).

Exit 2 blocks the call; stderr is what the agent sees. Blocks, per simple command:
  rm -r (with or without -f) outside a .worktrees/ dir or a temp/scratchpad dir; git reset --hard;
  git push --force/-f/--force-with-lease/+refspec/--all/--branches, or any push to main; git clean -f;
  git stash drop/clear; git branch -D; supabase db reset/push --linked; curl requests that send a body
  or a method other than GET/HEAD; mutating railway commands against production (or with no explicit
  environment). It fails closed: a command it cannot parse, or one of those commands whose command
  word or a deciding argument is an expansion it cannot read (`$x`, `"$@"`, `$(...)`, `$'...'`), is
  blocked too. A directory it cannot follow (`cd "$d"`, a wrapper) makes relative paths unknown.
There is no override: nothing written into a command approves it. The block message tells the
agent to ask the user to run the command themselves (`! <command>` in Claude Code); it does not repeat a
command that names doppler, which may hold a token.
The one waiver is `data-ok: <where the data went or why it is disposable>`, which clears only the
check on removing a worktree that holds >10 MB of git-ignored data; the waiver is logged.
Read-only `railway run -- <curl GET/jq/grep/...>` probes are allowed outright.
`doppler run ... -- <command>` is read as <command>, so every rule applies to it. The installer can allow
exact `doppler run` commands in allowed-commands.json (see allowed_forms); by default none are.

Shell parsing is pr-merge-flow's `segments()` (heredocs, comments, quoting), vendored beside
this file as `vendored_pr_guard.py` so a change to another skill cannot change what this guard
allows. If that copy is missing, a crude operator split runs instead: it over-blocks (heredoc
text counts), never under-blocks.

Self-test: python3 destructive-guard.py --selftest
"""
import datetime
import errno
import fnmatch
import functools
import glob
import importlib.util
import json
import os
import re
import shlex
import stat
import subprocess
import sys
import time

_HERE = os.path.dirname(os.path.abspath(__file__))
RELEASE = os.path.basename(_HERE)  # releases/<sha>/ when installed
PR_GUARD = os.path.join(_HERE, "vendored_pr_guard.py")  # copy installed beside the guard, never loaded from another skill
# exact commands the installer allows: beside releases/ when installed (a release never changes), else beside the guard
ALLOWED_FORMS = os.path.join(os.path.dirname(os.path.dirname(_HERE)) if os.path.basename(os.path.dirname(_HERE))
                             == "releases" else _HERE, "allowed-commands.json")
DATA_OK = re.compile(r"data-ok:\s*(\S[^\n'\"]*)")
IGNORED_LIMIT = 10 * 2**20  # bytes of git-ignored data a worktree may hold when removed
SIZE_BUDGET = 3.0  # seconds to size it before failing closed
WALK_CAP = 200_000
WT_ROOT = re.compile(r"/(?:\.worktrees|\.claude/worktrees)/[^/]+$")
# wrapper -> its flags that take a value (skipped with the value)
WRAPPERS = {"sudo": {"-u", "-g", "-C", "-h", "-p"}, "command": set(), "time": set(), "nohup": set(),
            "exec": {"-a"}, "npx": set(), "bunx": set(), "nice": {"-n"},
            "xargs": {"-n", "-I", "-J", "-L", "-P", "-R", "-S", "-s", "-d", "-E", "-a"}, "env": {"-u", "-C", "-S"},
            "timeout": {"-s", "-k", "--signal", "--kill-after"}, "watch": set(),
            "ionice": {"-c", "-n", "-p"}, "stdbuf": {"-i", "-o", "-e"}, "setsid": set(),
            "caffeinate": {"-t", "-w"}, "doas": {"-u", "-C"}, "builtin": set()}
DURATION = {"timeout"}  # first positional is a duration, not the command
SHELLS = {"bash", "sh", "zsh", "dash"}
REGENERABLE = {"node_modules", ".next", ".turbo", "coverage", ".cache"}
PROD_ENVS = {"production", "prod"}
# railway subcommands that only read or change local link/auth state; every other one counts as mutating (fail closed)
RAILWAY_READONLY = {"status", "whoami", "list", "logs", "open", "docs", "help", "completion", "login", "logout",
                    "link", "unlink", "version"}  # not init: it creates a remote project
RAILWAY_ALIASES = {"env": "environment", "variable": "variables", "vars": "variables", "local": "run"}
# what a `railway run -- <inner>` may contain and still count as a read-only probe
READONLY_CMDS = {"jq", "grep", "head", "tail", "cat", "echo", "printf", "mktemp", "test", "wc", "sort"}
# curl flags that send a body, pick a method, or write files: -d -F -T -X -c -D -K -O, --request/--data*/...
CURL_WRITES = re.compile(r"^-[A-Za-z]*[dFTXcDKO]|^--(request|data|form|upload-file|json|cookie-jar|dump-header|"
                         r"trace|stderr|config|remote-name|output-dir)")
REDIRECT = re.compile(r"""("(?:\\.|[^"\\])*"|'[^']*')|(<<)|\d*>>?(&?)([^\s;&|()<>]*)""")
RAILWAY_VALUE_FLAGS = {"-e", "--environment", "-s", "--service", "-p", "--project"}


class DataBlock(str):
    """A block reason for removing a worktree that holds ignored data: the override is `data-ok:`."""


def _load_pr_guard():
    try:
        spec = importlib.util.spec_from_file_location("pr_guard", PR_GUARD)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod
    except Exception:  # fall back to the crude split: it over-blocks, and decide()/--selftest report it
        return None


def _crude_segments(cmd, raw=False):
    for part in re.split(r"[;&|\n()]", cmd):
        try:
            argv = shlex.split(part)
        except ValueError:
            argv = part.split()
        if argv:
            yield argv


def _hide_quoted_angles(mod):
    """Have the parser hide a quoted `<` or `>` as it hides quoted operators, so that raw words tell `'>x'`, an
    argument, from a redirection. In front of a command it drops both, as before."""
    angles = {0xE010: "<", 0xE011: ">"}
    mod.UNHIDE.update({k: ord(c) for k, c in angles.items()})
    mod.HIDE.update({ord(c): k for k, c in angles.items()})
    drop = mod.drop_leading_prefixes
    mod.drop_leading_prefixes = lambda argv: argv[len(argv) - len(drop([w.translate(angles) for w in argv])):]


_pr_guard = _load_pr_guard()
if _pr_guard:
    _hide_quoted_angles(_pr_guard)
segments = getattr(_pr_guard, "segments", None) or _crude_segments
_strip = getattr(_pr_guard, "strip_comments_and_heredocs", None)
_unhide = getattr(_pr_guard, "UNHIDE", {})
strip_heredocs = (lambda c: _strip(c).translate(_unhide)) if _strip else (lambda c: c)
# bash deletes backslash-newline (outside single quotes) before running: `git reset \<newline>--hard` is a reset
_join = getattr(_pr_guard, "join_continuations", None) or (lambda c: c.replace("\\\n", ""))
_comments = getattr(_pr_guard, "shell_comments", None)


def join_continuations(cmd):
    """Join backslash-newlines, except after a comment: bash ends a comment at the newline, backslash or not."""
    for c in (_comments(cmd) if _comments else []):
        if c.endswith("\\"):
            cmd = cmd.replace(c + "\n", c.rstrip("\\") + "\n")
    return _join(cmd)


_shell_tokens = getattr(_pr_guard, "shell_tokens", None)
# scope markers segments() yields, compared by identity; the crude split yields none
OPEN, CLOSE, CD_WRAPPED = (getattr(_pr_guard, k, object()) for k in ("OPEN", "CLOSE", "CD_WRAPPED"))
ANSI = getattr(_pr_guard, "ANSI", "\uE0FF")  # marks a $'...' word, which the parser decodes only approximately
MAX_DEPTH = 5


def opt_words(name, argv):
    """How many words the option argv[0] of wrapper name takes: 2 for a value-taking flag on its own (`-P 4`),
    else 1 (`-P4`, `-I{}`, plain flags). A value-taking letter later in a cluster (`-0P 1`, `-td`, `-iS`) is
    read differently by each tool (getopt, optional values, env -S), so it raises ValueError: the guard blocks
    rather than guess which word is the command."""
    w = argv[0]
    if w in WRAPPERS[name]:
        return 2
    if not w.startswith("--"):
        for k, c in enumerate(w[1:], 2):
            if name == "xargs" and c in "eil":  # GNU optional values: only ever the rest of the word (-iI)
                return 1
            if "-" + c in WRAPPERS[name]:
                if k > 2:
                    raise ValueError(f"`{name} {w}`: a value-taking option inside a cluster")
                return 1
    return 1


WATCH_FLAGS = re.compile(r"-[bceghprtvwx]*d?")  # no-value letters; -d's optional value is only ever attached
WATCH_LONG = {"--beep", "--color", "--no-color", "--errexit", "--chgexit", "--no-title", "--precise",
              "--no-wrap", "--no-linewrap", "--differences", "--differences=permanent", "--exec",
              "--help", "--version"}


def watch_opt(argv, exe):
    """Consume one watch option. Only spellings the guard can read are taken; any other option
    (an unknown flag, -d with an attached value, -q/-s with theirs) raises ValueError so check() blocks."""
    w = argv[0]
    if w == "--":
        return argv[1:], exe
    if w in ("-n", "--interval") and len(argv) > 1:
        return argv[2:], exe
    if re.fullmatch(r"-n\d[\d.]*|--interval=\d[\d.]*", w) or w in WATCH_LONG:
        return argv[1:], exe or w == "--exec"
    if WATCH_FLAGS.fullmatch(w) and w != "-":
        return argv[1:], exe or "x" in w
    raise ValueError(f"`watch {w}`: an option the guard cannot read")


def npx_calls(argv):
    """The -c / --call script anywhere in npx's words, as a one-item list (empty when there is none).
    npm expands clusters (-yc V is --yes --call V) and keeps the last call, and the guard cannot tell which
    words are option values (`--cache DIR`), so it reads every candidate and fails closed: two candidates,
    or a short-option word holding c that it cannot read (-cy, -ycx), raise ValueError and check() blocks."""
    out = []
    for i, w in enumerate(argv):
        nxt = argv[i + 1:i + 2]
        name, eq, val = w.lstrip("-").partition("=") if w.startswith("-") else ("", "", "")
        name = name.lower() if w.startswith("--") else name
        # npm strips extra hyphens (---call, and one: -call) and expands abbreviations (--c, --ca, --cal):
        # read every option word that could mean --call as one (long ones case folded, so --CALL over-blocks)
        if name and "call".startswith(name):
            if eq: out.append(val)
            else: out += nxt
        elif re.fullmatch(r"-[A-Za-z]*c", w):
            out += nxt
        elif w.startswith("-c") and not re.fullmatch(r"-c[A-Za-z]+", w):
            out.append(w[3:] if w.startswith("-c=") else w[2:])  # attached script: -c'git ...', -c=...
        elif re.match(r"-[^-]", w) and "c" in w:
            raise ValueError(f"`npx {w}`: an option cluster holding -c that the guard cannot read")
    if len(out) > 1:
        raise ValueError("npx: more than one -c / --call script; run one at a time")
    return out

def npx_bin(w):
    """The command an npx package word runs. A scoped package (`@railway/cli@latest`) runs a binary whose name is
    unknowable here, so it counts as its scope (fail closed); left as is, the parser would cut it to `cli`."""
    scoped = re.fullmatch(r"@([^/@]+)/.*", w)
    return scoped.group(1) if scoped else w


def may_name(w, names=()):
    """True when w, its braces read as `*`, may be a guarded command's name or one of names."""
    pat = tool_name(npx_bin(BRACE.sub("*", w)))
    return any(fnmatch.fnmatchcase(t, pat) for t in (*STRICT, *names))


def may_name_strict(w):
    """False only for a glob or brace word that cannot expand to a guarded command's name (`src/**/*.ts`), so it
    is no command to read; `g?t` and `{x,g}it` still can. Braces become `*` first, which over-matches (fail closed)."""
    return not (GLOB.search(w) or BRACE.search(w)) or may_name(w)


def readings(words, may_run=may_name_strict):
    """Every command that words could hold when option values and the command look alike: each word not starting
    with - as the command, with the rest as its arguments (`--cache DIR git reset` may run `DIR` or `git`)."""
    return [words[k:] for k, w in enumerate(words) if not w.startswith("-") and may_run(w)]


GUESS = "\uE0FE"  # in front of the name (after any path) of a command word that npx_script read out of another command's arguments


def npx_script(argv, doppler=True):
    """One script holding every way npx could read its words: the readings, then the -c / --call script.
    Over-reading is the fail-closed choice. The commands are shlex-quoted, and the call script goes last, so an
    unclosed quote or trailing backslash in it cannot swallow a command line. A doppler word after the one that
    surely is the command (`npx -y echo doppler ...`) is marked GUESS; with doppler=False, every one."""
    sure = next((k for k, w in enumerate(argv) if not w.startswith("-") and (
        k == 0 or argv[k - 1] in ("--", "-y", "--yes") or not argv[k - 1].startswith("-")
        or "=" in argv[k - 1])), len(argv))  # --opt=VALUE takes no further word
    lines = []
    for w, *rest in readings(argv):
        w = npx_bin(w)
        guess = tool_name(w) == "doppler" and not (doppler and len(argv) - len(rest) - 1 <= sure)
        lines.append(shlex.join([re.sub(r"(?=[^/]*$)", GUESS, w, count=1) if guess else w] + rest))
    return "\n".join(lines + npx_calls(argv))


def npm_exec_at(argv):
    """Index of `exec` / `x` in an npm command line (before any `--`), or None."""
    words = argv[:argv.index("--")] if "--" in argv else argv
    return next((i for i, w in enumerate(words[1:], 1) if w in ("exec", "x")), None)


# doppler's options (v3.77, deprecated ones included): those that take a value, and those that do not
DOPPLER_VALUES = {"-p", "--project", "-c", "--config", "-t", "--token", "--command", "--dynamic-ttl", "--fallback",
                  "--format", "--mount", "--mount-max-reads", "--mount-template", "--name-transformer",
                  "--only-secrets", "--passphrase", "--api-host", "--attempts", "--config-dir", "--configuration",
                  "--dashboard-host", "--mount-format",
                  "--dns-resolver-address", "--dns-resolver-proto", "--dns-resolver-timeout", "--scope", "--timeout"}
DOPPLER_BOOLS = {"--fallback-only", "--fallback-readonly", "--forward-signals", "--no-cache", "--no-dns-resolver",
                 "--no-exit-on-missing-only-secrets", "--no-exit-on-write-failure", "--no-fallback",
                 "--no-liveness-ping", "--offline", "--preserve-env", "--watch", "--debug", "--enable-dns-resolver",
                 "--json", "--no-check-version", "--no-read-env", "--no-timeout", "--no-verify-tls",
                 "--print-config", "--silent", "--silent-exit"}
# commands that run what their arguments say: behind an unknown doppler option, a glob that may name one is read too
RUNNERS = (*SHELLS, *WRAPPERS, "npm", "eval", "curl", "doppler", "find")
# doppler runs a --command value with $SHELL, and the guard cannot read these
FOREIGN_SHELLS = ("/fish", "/csh", "/tcsh")


def may_be_run(w):
    """True for `run`, and for a word the shell could turn into it (`$sub`, `r?n`, `{run,x}`, `[[:alpha:]]un`)."""
    lit = w.translate(_unhide)
    return lit == "run" or expands(w) or bool(GLOB.search(lit) or BRACE.search(lit)) and fnmatch.fnmatchcase(
        "run", re.sub(r"\{.*\}|\[.*\]", "*", lit))


SEQUENCE = re.compile(r"\{(?:([-+]?[0-9]+)\.\.([-+]?[0-9]+)|(.)\.\.(.))(?:\.\.[-+]?([0-9]+))?\}")


def sequence_words(brace):
    """The words of a brace without a comma: `{1..9}` as its two ends (no guarded name holds a digit), `{a..e}` as each
    character (every Nth for `{a..z..N}`, as bash 5 does), any other (`{x..yz}`) as the one word the shell leaves it, its
    braces hidden."""
    m = SEQUENCE.fullmatch(brace)
    if not m:
        return [f"_{brace[1:-1]}_"]
    if m[1]:
        return [m[1], m[2]]
    first, last, step = ord(m[3]), ord(m[4]), int((m[5] or "1").lstrip("0")[:9] or 1)
    chars = range(first, last + 1, step) if first <= last else range(first, last - 1, -step)
    return [chr(c) for c in chars[:65]]  # one more than brace_words() reads: `{a..\U0010ffff}` is a million


def brace_words(w):
    """The words the shell makes of w's braces, in order. Too many are one pattern for them all (`app**.json`), or `*`,
    any word, when one of them may be a command."""
    whole, todo, done = w, [w], []
    while todo:
        if len(todo) + len(done) > 64:
            pattern = whole
            while BRACE.search(pattern):
                pattern = BRACE.sub("*", pattern)
            return ["*"] if expands(whole) or may_name(pattern, RUNNERS) else [pattern]
        w = todo.pop()
        m = BRACE.search(w)
        if m:
            todo += [w[:m.start()] + a + w[m.end():] for a in (m[0][1:-1].split(",") if "," in m[0] else sequence_words(m[0]))]
        else:
            done.append(w)
    return done[::-1]


def may_run(w):
    """may_name_strict for the commands doppler may start, RUNNERS too, with each word of a brace word on its own."""
    if BRACE.search(w):
        return expands(w) or any(may_name(x, RUNNERS) for x in brace_words(w))
    return not GLOB.search(w) or may_name(w, RUNNERS)


def may_split(val):
    """True for a brace value that, unquoted, could put `run`, an option or a guarded command after itself. Not for
    `cache{old,new}.json`: quoted or not, reading it as one value misses nothing."""
    return bool(BRACE.search(val)) and (may_run(val) or any(
        x.startswith(("-", "*", "?", "[")) or may_be_run(x) for x in brace_words(val)))


# a redirection, target and all; the parser cuts the command at the `&` or `|` in one, except in a lone `2>&1`
_FD = r"(?:(?<![^\s;&|()<>])(?:\d+|\{\w+\}))?"
_DUP = r"(?<![^\s;&|()])\d*[<>]&(?:\d+-?|-)(?=[\s;&|()]|$)"
_TARGET = r"""[ \t]*(?:\\.|'[^']*'|"(?:\\.|[^"\\])*"|[^\s;&|()<>'"\\])*"""
_REDIRECT = rf"{_DUP}|{_FD}(?:%s<<<|<<-?|<>|>>?\||[<>]&|>>|[<>]){_TARGET}"
# (one simple command, one redirection in it): in sh, where `&>` ends the command; with bash's `&>` and zsh's `&>|` and
# `>>&`, which bash refuses; and with zsh's `>!`, which is a file named `!` in the others
REDIRECTIONS = [(re.compile(rf"(?:{r}|[^;&|()\n])+", re.S), re.compile(r, re.S))
                for r in (_REDIRECT % "", _REDIRECT % r"(?<![&|])&>>?\|?|>>?&\|?|", _REDIRECT % r"(?<![&|])&>>?[|!]?|>>?&?[|!]?|")]


def drop_redirects(text, shell=0):
    """text, as the parser strips it (quoted operators hidden), without the redirections of each simple command that
    names doppler: one of them would hide where the command behind doppler begins. Other commands stay as they are.
    shell: which of REDIRECTIONS reads it."""
    simple, redirection = REDIRECTIONS[shell]
    return simple.sub(lambda m: redirection.sub(" ", m[0]) if may_start_doppler(m[0]) else m[0], text)


def may_start_doppler(text):
    """Whether text holds the word doppler, however it is quoted."""
    return "doppler" in re.sub(r"['\"\\]", "", text)


def doppler_words(argv):
    """Read argv (doppler first) as doppler does, its options anywhere before `--`: (words, starts, scripts, idle,
    unknown, split). words is the subcommand and what follows it, without doppler's options; starts, the index in argv of
    each word that may begin a command; scripts, the --command values. idle: doppler surely starts no command
    (another subcommand, or --help that no expansion could cancel). unknown: an option the guard does not know, or an
    option value that may_split into more than plain words. split: the index of each value that may_split into plain
    words, no option and no `run` among them; unquoted, the command could begin inside it, and nowhere else new."""
    words, starts, scripts, split, helped, loose, unknown, i = [], [], [], [], False, False, False, 1
    while i < len(argv):
        w = argv[i]
        while re.match(r"-h[^=]", w):  # `-hp x` is `-h -p x`
            w, helped = "-" + w[2:], True
        name, eq, val = w.partition("=")
        i += 1
        if w == "--":
            words += argv[i:]
            starts += [k for k in range(i, len(argv)) if not argv[k].startswith("-")]
            break
        if w == "-" or not w.startswith("-"):
            words.append(w)
            starts.append(i - 1)
            if len(words) == 1 and not (loose or unknown or may_be_run(w)):
                return words, starts, scripts, True, False, []
        elif name in ("-h", "--help"):  # the last one counts, and --help=false starts the command after all
            helped = not eq or val in ("1", "t", "T", "true", "TRUE", "True")
        elif w in DOPPLER_VALUES:
            if w == "--command":
                scripts += argv[i:i + 1]
            val = "".join(argv[i:i + 1])
            if not re.search(r"\s", val):  # unquoted, a glob may hold `run` like an expansion
                loose = loose or bool(GLOB.search(val))
                if may_split(val):
                    split.append(i)
                    unknown = unknown or any(not x or x[0] == "-" or GLOB.search(x) or expands(x) or may_be_run(x)
                                             for x in brace_words(val))
            i += 1
        elif eq and name in DOPPLER_VALUES:
            if name == "--command":
                scripts.append(val)
        elif name not in DOPPLER_BOOLS and not re.match(r"-[pct].", w):  # -pNAME: the value attached
            unknown = True
        loose = loose or expands(w) or expands(val)  # unquoted, it may hold `run` or an option
    loose = loose or any(BRACE.search(w) for w in argv[:i])  # `{--help=false,--silent}` holds an option
    return words, starts, scripts, helped and not loose, unknown, split


_shell_set = False  # the command being checked sets SHELL to a shell that is not sh-like, or that the guard cannot read


SHELL_IN_VALUE = re.compile(r"((?:^|[\s;&|(])['\"]?(?:(?!SHELL=)\w+=['\"]?)+)SHELL(?=['\"]?=)")  # `OTHER='SHELL=/bin/fish'` sets OTHER
RAW_WORD = re.compile(r"""(?:\\.|'[^']*'|"(?:\\.|[^"\\])*"|[^\s;&|()<>'"\\])+""", re.S)  # quotes and all


def sets_foreign_shell(text):
    """Whether a word of text, or of a quoted script in it, sets SHELL to a shell that is not sh-like or that the guard
    cannot read. Comments and heredoc bodies do not count, nor another variable's value, unless an expansion may use it
    (`a=SHELL=/bin/fish; env $a ...`). shortcut: a word that only gets printed counts too."""
    text = _strip(text) if _strip else text
    if not re.search(r"[$`]", text.translate(_unhide)):
        text = SHELL_IN_VALUE.sub(r"\1_", text)  # the quotes stay
    for raw in RAW_WORD.findall(text):
        word = re.sub(r"['\"\\]", "", raw)
        if "SHELL" not in word:
            continue
        try:
            word = shlex.split(raw)[0]
        except ValueError:
            pass
        word = word.translate(_unhide)
        m = re.search(r"(?:\b|-S)SHELL(\+?)=(.*)", word, re.S)
        if not m:
            continue
        name, _, written = raw.partition("=")
        val, script = m[2], re.search(r"[\s;&|()]", word)
        if not (script and m.start()) and (m[1] or val.endswith(FOREIGN_SHELLS) or val in ("fish", "csh", "tcsh")):
            return True  # what stands before SHELL in a script may be a comment: the next line reads that
        if script and word != raw and sets_foreign_shell(word):
            return True
        if script and (m.start() or name.count("'") % 2 or name.count('"') % 2):  # a script, not `SHELL='/a b/sh'`
            continue
        if val not in ("$SHELL", "${SHELL}") and re.search(rf"[$`*?{{}}\[{ANSI}]", val + written):
            return True
    return False


def doppler_child(argv):
    """The command `doppler [opts] run [opts] [--] <command>` starts (`--command <text>` as `sh -c <text>`), or
    None when doppler starts none. When an unknown option hides where the command begins, it is a script of every
    reading, as for npx: each word as the command, with the words after it."""
    if not any(may_be_run(w) for w in argv[1:]):
        return None
    words, starts, scripts, idle, unknown, split = doppler_words(argv)
    if scripts and not idle and (_shell_set or os.environ.get("SHELL", "").endswith(FOREIGN_SHELLS)):
        raise ValueError("`doppler run --command` under a SHELL that is not sh-like (fish, csh); "
                         "use `doppler run -- <command>`")
    if unknown:
        lines = []
        for w, *rest in [argv[k:] for k in starts + split if may_run(argv[k])] + readings(words, may_run):
            made = brace_words(w)  # unquoted, `x{a,/git} status` is `xa x/git status`
            if len(made) > 1 and any(GLOB.search(x) or expands(x) for x in made) or made == ["*"] != [w]:
                raise ValueError(f"cannot tell which command `{w}` runs")
            lines += [made[k:] + rest for k, x in enumerate(made) if len(made) == 1 or may_name(x, RUNNERS)]
        lines += [["sh", "-c", s] for s in scripts]  # each on its own: an open heredoc in one would hide the next
        return ["sh", "-c", "\n".join(dict.fromkeys(shlex.join(x) for x in lines))]
    if idle:
        return None
    command = words[1:] if words[:1] == ["run"] else words  # not run: an expansion in front may hold it
    if scripts and command:  # of several --command values, doppler keeps the last
        raise ValueError("`doppler run`: a --command and a command; run one at a time")
    command = ["sh", "-c", scripts[-1]] if scripts else command
    # unquoted, the first word of `x{a,/git}` is the option's value and a later one may be the command
    # (with every word after it, and as doppler passes them on, without its own options)
    lines = [made[k:] + rest for j in split for made in [brace_words(argv[j])]
             for k in range(1, len(made)) if may_name(made[k], RUNNERS)
             for rest in (argv[j + 1:], doppler_words(["doppler", "run"] + argv[j + 1:])[0][1:])]
    if not lines:
        return command
    if not command[:1] or command[0].startswith("-"):  # quoted, the value leaves no command, only options for one
        command = []
    return ["sh", "-c", "\n".join(shlex.join(x) for x in [command] + lines if x)]


def unwrap(argv, doppler=True):
    """Drop VAR=val prefixes and wrappers (sudo, env, npx, xargs, doppler run, ...) and their flags. The read-only
    exemption passes doppler=False: a doppler command is checked by every rule but never earns that exemption."""
    child = False
    while argv:
        if re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", argv[0]):
            argv = argv[1:]
        elif os.path.basename(argv[0]) == "npm" and (i := npm_exec_at(argv)):
            argv = ["npx"] + argv[1:i] + argv[i + 1:]  # npm exec / npm x is npx; npm's options before it count too
        elif os.path.basename(argv[0]) in WRAPPERS:
            name, argv, exe = os.path.basename(argv[0]), argv[1:], False
            if name in ("npx", "bunx"):  # npx/npm exec/bunx: check every reading, since option values and the command look alike
                argv = ["sh", "-c", npx_script(argv, doppler)]
                continue
            while argv and argv[0].startswith("-"):
                # env -S / --split-string, the value attached (-S'..', --split-string=..) or the next word
                split = re.match(r"-S(.+)|--split-string=(.*)", argv[0]) if name == "env" else None
                if name == "env" and (split or argv[0] in ("-S", "--split-string") and len(argv) > 1):
                    val, rest = (split.group(1) or split.group(2) or "", argv[1:]) if split else (argv[1], argv[2:])
                    try:
                        argv = shlex.split(val) + rest
                    except ValueError:
                        argv = val.split() + rest
                    continue
                if name == "watch":
                    argv, exe = watch_opt(argv, exe)
                    continue
                argv = argv[opt_words(name, argv):]
            if name in DURATION and argv:
                argv = argv[1:]
            if name == "watch" and argv and not exe:  # watch joins its words and runs them with sh -c
                argv = ["sh", "-c", " ".join(argv)]
        elif (doppler and tool_name(argv[0]) == "doppler"
              and not (expands(argv[0]) or GLOB.search(argv[0]) or BRACE.search(argv[0]))  # it may be another command
              and (inner := doppler_child(argv))):
            argv, child = inner, True
        elif child and tool_name(argv[0].translate(_unhide)) in ("cd", "pushd", "popd"):
            return []  # doppler's child cannot move this shell: following it would misplace later relative paths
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
    if cwd is None and not os.path.isabs(os.path.expanduser(path)):
        return False  # relative to a directory the guard could not follow
    cwd = cwd or "/"  # only absolute paths get here with an unknown cwd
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
    if not rm_recursive(args):  # -r deletes writable files without -f too
        return None
    end = args.index("--") if "--" in args else len(args)
    targets = [a for a in args[:end] if not a.startswith("-")] + args[end + 1:]  # after `--`, `-x` is a path
    bad = [t for t in targets if not rm_target_ok(t, cwd)] or ([] if targets else ["(none)"])
    if bad:
        return (f"`rm -r` on {', '.join(bad)}: only paths inside a .worktrees/ directory or a "
                "temp/scratchpad directory are allowed")
    return None


def current_branch(d):
    try:
        return subprocess.run(["git", "-C", d, "branch", "--show-current"],
                              capture_output=True, text=True, timeout=5).stdout.strip()
    except (OSError, subprocess.SubprocessError):  # unknown (a timeout included): the caller fails closed
        return None


def long_opt(args, *names):
    """True when an argument is one of the long options `names`, spelled out or abbreviated (git takes any
    unambiguous prefix, `--f` for `--force`), or extends one (`--force-with-lease=x`). Fails closed: an
    ambiguous prefix git would reject still counts."""
    for a in args:
        if a == "--":
            return False
        k = a.split("=", 1)[0]
        if k.startswith("--") and len(k) > 2 and any(n.startswith(k) or k.startswith(n) for n in names):
            return True
    return False


def dry_run(args, short_values="", long_values=()):
    """True when git would run dry: the last of -n/--dry-run and --no-dry-run wins, as in git.

    An option that takes a value (`short_values` letters, `long_values` names) consumes the next word, so
    `git clean -e -n -f` excludes the pattern `-n` and runs for real. Any prefix of a value-taking long option
    counts as one (fail closed: when unsure whether a word is a value, it never earns the dry-run exemption).
    """
    on, skip = False, False
    for a in args:
        if skip:
            skip = False
            continue
        if a == "--":
            break
        if a.startswith("--"):
            k = a.split("=", 1)[0]
            if "=" not in a and len(k) > 2 and any(n.startswith(k) for n in long_values):
                skip = True
            elif a == "--dry-run":
                on = True
            elif a.startswith("--no-d") and "--no-dry-run".startswith(a):
                on = False
        elif re.match(r"^-[A-Za-z]+$", a):
            for i, c in enumerate(a[1:]):
                if c in short_values:  # the rest of the cluster, or the next word, is its value
                    skip = i == len(a) - 2
                    break
                if c == "n":
                    on = True
    return on


PUSH_VALUES = ("o", ("--push-option", "--repo", "--receive-pack", "--exec"))
CLEAN_VALUES = ("e", ("--exclude",))


def push_refspecs(args):
    """The refspecs of a push: positionals after the remote, with option values skipped. `--repo` names the remote
    itself, so then every positional is a refspec (an ambiguous `--re` counts, failing closed)."""
    pos, repo, i = [], False, 0
    while i < len(args):
        a = args[i]
        if a == "--":
            pos += args[i + 1:]
            break
        if a.startswith("--"):
            name, eq, _ = a.partition("=")
            repo = repo or long_opt([name], "--repo")
            i += 2 if long_opt([name], *PUSH_VALUES[1]) and not eq else 1
        elif a.startswith("-") and len(a) > 1:
            i += 2 if PUSH_VALUES[0] in a[1:] and a.index(PUSH_VALUES[0], 1) == len(a) - 1 else 1
        else:
            pos.append(a)
            i += 1
    return pos if repo else pos[1:]


def implied_push_blocks(d, opts):
    """With no refspec on the command line, config chooses what `git push` pushes: a block unless it is plain."""
    if any(o.startswith(("-c", "--config-env")) for o in opts):
        return "`git push` with no refspec: a config set on the command line can choose what it pushes: name the refspec"
    if _config_written:
        return "`git push` with no refspec: this command also changes git config, which can choose what it " \
               "pushes: name the refspec"
    if d is None:
        return None  # the HEAD check that follows fails closed on its own
    try:
        r = subprocess.run(["git", "-C", d, "config", "--get-regexp", r"^(remote\..*\.push|push\.default)$"],
                           capture_output=True, text=True, timeout=5)
    except (OSError, subprocess.SubprocessError):  # unknown: fail closed
        return "`git push` with no refspec: cannot read the config that chooses what it pushes"
    if r.returncode not in (0, 1):
        return "`git push` with no refspec: cannot read the config that chooses what it pushes"
    for line in r.stdout.splitlines():
        key, _, value = line.partition(" ")
        if key.endswith(".push") or value not in ("simple", "current", "nothing"):
            return f"`git push` with no refspec: config `{key}` chooses what it pushes: name the refspec"
    return None


def git_push_blocks(args, d, opts=()):
    flags = short_flags(args)
    if dry_run(args, *PUSH_VALUES):
        return None
    if "f" in flags or long_opt(args, "--force", "--force-with-lease", "--force-if-includes", "--mirror"):
        return "`git push`: force push"
    if long_opt(args, "--all", "--branches"):
        return "`git push --all` pushes every branch, `main` included"
    refspecs = push_refspecs(args)
    if not refspecs and (why := implied_push_blocks(d, opts)):
        return why
    if any(r.startswith("+") for r in refspecs):
        return "`git push`: force push (`+refspec`)"
    branch = None
    for r in refspecs or ["HEAD"]:
        if "*" in r or r == ":":
            return f"`git push`: refspec `{r}` pushes every matching branch, `main` included"
        dst = r.split(":")[-1].removeprefix("refs/heads/")
        if "$" in dst or "`" in dst:
            return f"`git push`: cannot tell which branch `{r}` pushes to: name it literally"
        if dst == "HEAD":
            if d is None:
                return "`git push`: cannot tell the current branch after a `cd` the guard could not follow"
            branch = branch if branch is not None else current_branch(d)
            if branch is None:
                return "`git push`: cannot tell the current branch (git did not answer)"
            dst = branch
        if dst == "main":
            return "`git push`: push to `main` (main is promotion-only)"
    return None


def git_parts(argv, cwd):
    """(directory after -C, subcommand, its args), or None for a bare `git`."""
    d, i = cwd, 1
    while i < len(argv) and argv[i].startswith("-"):
        a = argv[i]
        if a.startswith(("--git-dir", "--work-tree")):  # another repository: its branch is not looked up
            d = None
        if a in ("-C", "-c", "--git-dir", "--work-tree") and i + 1 < len(argv):
            if a == "-C":
                d = join_dir(d, argv[i + 1])
            i += 2
        else:
            if a.startswith("-C"):  # `-C<path>`
                d = join_dir(d, a[2:])
            i += 1
    return (d, argv[i], argv[i + 1:]) if i < len(argv) else None


def join_dir(d, path):
    """`path` resolved against directory `d`; None (unknown) when d is unknown and path is relative."""
    path = os.path.expanduser(path)
    return os.path.join(d, path) if d is not None or os.path.isabs(path) else None


def git_reset_blocks(args):
    if long_opt(args, "--hard"):
        return "`git reset --hard` discards uncommitted work"
    return None


def git_clean_blocks(args):
    flags = short_flags(args)
    # git prints usage and cleans nothing, unless -h is the value of an exclude (-e -h)
    if ("h" in flags or long_opt(args, "--help")) and "e" not in flags and not long_opt(args, "--exclude"):
        return None
    # no -f needed: clean.requireForce=false (in -c or any gitconfig the guard cannot see) lets plain clean delete
    if not dry_run(args, *CLEAN_VALUES):
        return "`git clean` deletes untracked files (use -n to preview)"
    return None


def git_stash_blocks(args):
    if args[:1] and args[0] in ("drop", "clear"):
        return f"`git stash {args[0]}` destroys stashed work"
    return None


def git_branch_D_blocks(args):
    flags = short_flags(args)
    if "D" in flags or (("d" in flags or long_opt(args, "--delete")) and ("f" in flags or long_opt(args, "--force"))):
        return "`git branch -D` deletes a branch that may be unmerged"
    return None


@functools.lru_cache(maxsize=1)
def git_commands():
    """git's own and installed commands; git runs these before it looks for an alias of the same name."""
    try:
        r = subprocess.run(["git", "--list-cmds=main,others"], capture_output=True, text=True, timeout=5)
    except (OSError, subprocess.SubprocessError) as e:  # no list: every subcommand gets an alias lookup instead
        print(f"destructive-guard: could not list git commands ({e})", file=sys.stderr)
        return frozenset()
    return frozenset(r.stdout.split()) if r.returncode == 0 else frozenset()


# Text that can change git config before a later command in the same invocation runs: a `git ... config`, or a
# config file named outright. Lookups made now read the config from before the command, so they are not trusted.
CONFIG_WRITE = re.compile(r"\bgit\b[^;&|\n()]*\sconfig\b|gitconfig|\.git/config|git/config|\.git/modules")
_config_written = False  # set by check() at depth 0 for the whole command, nested shells and aliases included


def git_alias(sub, d):
    """The alias `git <sub>` runs in directory d: '' for none, None when the guard cannot tell."""
    if sub in git_commands() or sub in GIT_DECIDING:
        return ""
    if d is None or not os.path.isdir(d) or _config_written:
        return None
    try:
        r = subprocess.run(["git", "config", "--get", f"alias.{sub}"], cwd=d, capture_output=True, text=True,
                           timeout=5)
    except (OSError, subprocess.SubprocessError):
        return None
    return r.stdout.strip() if r.returncode == 0 else ("" if r.returncode == 1 else None)


def check_git(argv, cwd, depth=0):
    """Dispatch a git command to its rule's predicate, following aliases."""
    parts = git_parts(argv, cwd)
    if not parts:
        return None
    d, sub, args = parts
    opts = argv[1:len(argv) - len(args) - 1]
    # `-c alias.x=...`, `-c include.path=...` or `--config-env` can define an alias the separate lookup
    # below would not see, so the guard trusts no lookup made under a command-line config override
    if (sub not in git_commands() and sub not in GIT_DECIDING
            and any(o.startswith(("-c", "--config-env")) for o in opts)):
        return f"`git {' '.join(opts)} {sub}`: a config set on the command line can make `{sub}` an alias for " \
               "anything: run the command it stands for"
    alias = git_alias(sub, d)
    if alias is None:
        return f"`git {sub}`: cannot tell whether it is an alias, or what it runs: run the command it stands for"
    if alias:
        if depth >= MAX_DEPTH:
            return f"`git {sub}`: aliases nest too deeply to check"
        if alias.startswith("!"):  # a shell command, run from the repository top level with the args appended
            return check(" ".join([alias[1:], *map(shlex.quote, args)]), d, depth + 1)
        try:
            words = shlex.split(alias)
        except ValueError:
            return f"`git {sub}`: cannot parse its alias `{alias}`"
        return check_git(["git", *opts, *words, *args], cwd, depth + 1)
    if sub == "reset":
        return git_reset_blocks(args)
    if sub == "push":
        return git_push_blocks(args, d, opts)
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
    except FileNotFoundError:  # nothing there, so nothing to lose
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
            except FileNotFoundError:  # removed mid-walk: it holds no data any more
                continue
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
    except (subprocess.TimeoutExpired, OSError):  # cannot size it: fail closed
        return cant
    if st.returncode:  # rev-parse saw a worktree but status cannot read it (a corrupt index): fail closed
        return cant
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
    if re.search(r"[$`*?]", path) or (p := join_dir(cwd, path)) is None:
        return None
    p = os.path.normpath(p)
    return p if WT_ROOT.search(p) else None


def rm_worktree_data(args, cwd):
    flags = short_flags(args)
    if not (flags & {"r", "R"} or "--recursive" in args):
        return None
    roots = (worktree_root(t, cwd) for t in args if not t.startswith("-"))
    return next((w for r in roots if r and (w := worktree_data_blocks(r))), None)


def git_worktree_data(argv, cwd):
    parts = git_parts(argv, cwd)
    if not parts or parts[1] != "worktree" or parts[2][:1] != ["remove"]:
        return None
    d, _, args = parts
    paths = [join_dir(d, t) if not re.search(r"[$`]", t) else None for t in args[1:] if not t.startswith("-")]
    if None in paths:
        return DataBlock("cannot tell which worktree `git worktree remove` removes (a variable, or a relative path "
                         "after a `cd` the guard could not follow): name it literally")
    return next((w for p in paths if (w := worktree_data_blocks(os.path.normpath(p)))), None)


# flags that leave `supabase db reset` on the local database; any other flag (--linked, --remote, --db-url,
# --project-ref, or one added later) may pick a remote target, so it blocks (fail closed)
SUPABASE_RESET_LOCAL_FLAGS = {"--local", "--no-seed", "--last", "--version", "--debug", "--yes", "--workdir",
                              "--experimental", "--network-id", "--output", "-o"}


# supabase's boolean flags; any other flag written without `=` may take the next word as its value
SUPABASE_BOOL_FLAGS = {"--local", "--linked", "--dry-run", "--yes", "--debug", "--no-seed", "--experimental",
                       "--include-all", "--include-roles", "--include-seed", "--create-ticket", "--skip-vault"}


def supabase_flag_on(own, name):
    """True only when `name` is surely on in supabase's own words (fail closed): some occurrence turns it on and is
    not possibly the previous flag's value (`--workdir --local` is a workdir), and no occurrence anywhere, possible
    value or not, turns it off (`--dry-run=false` after an unknown flag still disables)."""
    on = False
    for k, w in enumerate(own):
        if w != name and not w.startswith(name + "="):
            continue
        if w != name and w.split("=", 1)[1].lower() not in ("true", "t", "1"):
            return False
        prev = own[k - 1] if k else ""
        if not (prev.startswith("-") and "=" not in prev and prev not in SUPABASE_BOOL_FLAGS):
            on = True
    return on


def supabase_blocks(args):
    own = args[:args.index("--")] if "--" in args else args  # after `--` the words are positionals, not flags
    if supabase_flag_on(own, "--dry-run"):
        return None
    # supabase's words without flags; a flag's value may land among them (`db --output json push`), so `db` with a
    # later reset/push anywhere counts, not only adjacent; push wins over a reset that may be a flag's value
    # (`db --workdir reset push`), so the local-reset exemption never covers a push (fail closed)
    path = [w for w in own if not w.startswith("-")]
    for k, a in enumerate(path[:-1]):
        subs = {w for w in path[k + 1:] if w in ("reset", "push")}
        if a != "db" or not subs:
            continue
        sub = "push" if "push" in subs else "reset"
        if supabase_flag_on(own, "--local"):
            return None
        flags = {x.split("=", 1)[0] for x in args if x.startswith("-") and x != "--"}
        if sub == "reset" and flags <= SUPABASE_RESET_LOCAL_FLAGS:
            return None  # reset defaults to the local database
        return (f"`supabase db {sub}` may target a remote database (push defaults to the linked project). "
                "Pass --local or --dry-run")
    return None


def railway_inner(args):
    """argv of the command after `railway run [flags] [--]`. The first `--` or the first word after `run`,
    whichever comes first, starts the child; a later `--` belongs to the child."""
    skip, seen = False, False
    for k, a in enumerate(args):
        if skip:
            skip = False
        elif a == "--":
            return args[k + 1:]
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


def curl_blocks(args):
    """A block when a curl call sends a body or a method other than GET/HEAD, or reads options from a file."""
    for k, a in enumerate(args):
        m = re.fullmatch(r"-[A-WYZa-z]*X(.*)|--request(?:=(.*))?", a)
        method = (m.group(1) or m.group(2) or (args[k + 1] if k + 1 < len(args) else "")) if m else None
        if method is not None and method.upper() not in ("GET", "HEAD"):
            return f"`curl -X {method}` changes the remote resource"
        if re.match(r"^-[A-Za-z]*[dFTK]|^--(data|form|upload-file|json|config)", a):
            return f"`curl {a}` sends a body (or reads options from a file the guard cannot check)"
    return None


def readonly_cmd(argv, tmpvars):
    name, a = os.path.basename(argv[0]), argv[1:]
    if name == "curl":
        return not curl_writes(a, tmpvars)
    if name == "rm":
        pos = [x for x in a if not x.startswith("-")]
        return set(a) - set(pos) <= {"-f"} and bool(pos) and all(tmp_file_ok(x, tmpvars) and x != "/dev/null" for x in pos)
    if name == "sort":
        return not any(x.startswith("--o") or re.match(r"^-[A-Za-z]*o", x) for x in a)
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
        try:
            argv = unwrap(argv, doppler=False)
        except ValueError:  # unreadable wrapper options: not known to be read-only
            return False
        if argv and not readonly_cmd(argv, tmpvars):
            return False
    return True


def railway_run_readonly(inner):
    """True for a `railway run` payload that only reads: curl GETs plus jq/grep/... post-processing."""
    try:
        argv = unwrap(inner, doppler=False)
    except ValueError:  # unreadable wrapper options: not known to be read-only
        return None
    c, script = shell_script(argv) if argv and os.path.basename(argv[0]) in SHELLS else (None, None)
    if c is not None:
        ok = script is not None and readonly_script(argv[script])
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
    sub = RAILWAY_ALIASES.get(pos[0], pos[0])
    # railway's own words: those before `--`, and for run/ssh those before the child command, whose -h or
    # --environment are the child's and must not decide anything here
    own = args[:args.index("--")] if "--" in args else args
    if sub in ("run", "ssh"):
        own = args[:len(args) - len(railway_inner(args))]
    if sub not in ("run", "ssh") and ("-h" in own or "--help" in own):
        return None  # usage only
    if sub in RAILWAY_READONLY:
        return None
    if sub == "environment" and (pos[1:] in ([], ["list"], ["ls"]) or pos[1:2] == ["config"]):
        return None  # listing or showing config, not switching or deleting
    if sub == "service" and (pos[1:] in ([], ["status"], ["list"], ["ls"], ["logs"]) or pos[1:2] == ["link"]):
        return None  # linking (local) or reading; `service source disconnect` and the like mutate
    if sub == "variables" and pos[1:] in ([], ["list"], ["ls"]) and not any(a.startswith("--set") for a in own):
        return None  # reading; --set*, set, edit and the delete aliases (rm, remove) all write
    if sub == "run" and (inner := railway_inner(args)) and railway_run_readonly(inner):
        return None
    env = None
    for k, a in enumerate(own):
        if a in ("-e", "--environment") and k + 1 < len(own):
            env = own[k + 1]
        elif a.startswith("--environment="):
            env = a.split("=", 1)[1]
    # the environment deleted is a positional the guard cannot tell from an option's value (`--2fa-code 123456
    # production`), and -e does not name it, so deleting any environment blocks (fail closed)
    if sub == "environment" and pos[1:2] and pos[1] in ("delete", "remove", "rm"):
        return "`railway environment delete` may name production. Delete environments by hand"
    if env is None:
        return (f"`railway {pos[0]}` with no `--environment`: the linked environment may be "
                "production. Name the environment explicitly")
    if env.lower() in PROD_ENVS:
        return f"`railway {pos[0]}` against production"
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
        if depth:
            raise ValueError("unclosed `$(`")
        out.append(cmd[k + 2:j - 1])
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


def shell_script(argv):
    """(index of the -c flag, index of the script it runs) for `bash -c [opts] [--] '<cmd>'`; (None, None) without
    -c. The script index is None when an option in or after the -c cluster takes a value (`-o x`, `-cO x`), so the
    guard cannot tell."""
    c = next((k for k, a in enumerate(argv[1:], 1) if re.match(r"^-[A-Za-z]*c[A-Za-z]*$", a.translate(_unhide))),
             None)
    if c is None:
        return None, None
    if re.search(r"[oO]", argv[c].translate(_unhide)):
        return c, None
    k = c + 1
    while k < len(argv) and argv[k].translate(_unhide).startswith(("-", "+")):
        if argv[k].translate(_unhide) == "--":
            return c, (k + 1 if k + 1 < len(argv) else None)
        if re.match(r"^[-+][A-Za-z]*[oO]", argv[k].translate(_unhide)):
            return c, None
        k += 1
    return c, (k if k < len(argv) else None)


def shell_string_blocks(name, argv, cwd, depth, waived):
    """`bash -c '<cmd>'` and `eval <cmd>` run their argument as a command."""
    c_flag, script = shell_script(argv) if name in SHELLS else (None, None)
    if c_flag is not None:
        if script is None:
            return Unreadable(f"`{name} -c`: cannot tell which argument is the script: put it right after `-c`")
        return check(argv[script], cwd, depth + 1, waived)
    if name == "eval":
        return check(" ".join(argv[1:]), cwd, depth + 1, waived)
    return None


# An expansion the guard does not evaluate. A word that is nothing but these (`"$x"`, `$(f)`, `"$@"`) is unresolved.
EXPANSION = re.compile(r"\$\{[^}]*\}|\$\(.*\)|\$\w+|\$[@*#?$!-]|`[^`]*`|\$", re.S)
CURRENT_BRANCH = re.compile(r"\$\(\s*git\s+(?:branch\s+--show-current|rev-parse\s+--abbrev-ref\s+HEAD)\s*\)")
MKTEMP = re.compile(r"\$\(\s*mktemp\b[^()`$]*\)")
PLAIN_VALUE = r"[A-Za-z0-9_./+,:@%-][A-Za-z0-9_./+,:@%=-]*"
# git subcommands whose arguments decide a block (worktree only for remove/prune/move)
GIT_DECIDING = {"reset", "push", "clean", "stash", "branch", "worktree"}


def tool_name(w):
    """The command a word names, as every rule sees it: `npx supabase@latest` is supabase."""
    return re.sub(r"@.*$", "", os.path.basename(w))


def expands(w):
    """True for a raw word with any expansion the guard did not resolve, even one glued to literal text."""
    return ANSI in w or bool(re.search(r"[$`]", w))


def option_like(w):
    """True when an expanding word could be (or become) an option: it starts with `-` or with the expansion."""
    lit = w.translate(_unhide).lstrip("\"'")
    return lit.startswith(("-", "$", "`"))


def unresolved(w):
    """True for a raw word whose value the guard cannot read: an approximate $'...' or only expansions."""
    if ANSI in w:
        return True
    w = w.translate(_unhide)
    return bool(re.search(r"[$`]", w)) and not EXPANSION.sub("", w).strip("\"'")


# builtins that can set a variable by a name the guard does not see (`eval 'd=/x'`, `read d`, `. env.sh`)
# (any word position, so `sudo eval` and `while read d` count; `.` only as a command, since `jq .` is common)
STATEFUL = re.compile(r"(?:^|[\s;&|(])(?:eval|source|read|declare|typeset|local|readonly|unset|mapfile|readarray|"
                      r"let|getopts|printf[ \t]+-v)(?=[\s;&|)]|$)|(?:^|[;&|(\n])[ \t]*\.[ \t]")


def resolve(cmd):
    """cmd with the cheap, certain substitutions made: `$(git branch --show-current)` is HEAD, `$(mktemp ...)` a
    temp path, and a variable assigned one literal value once (`d=/tmp/x; rm -r "$d"`) that value.

    shortcut: only a single top-level literal assignment with no pipes, subshells or `&` anywhere is followed;
    loops, `read`, functions and conditionals stay unresolved (and so block). Upgrade to a real evaluator if that
    blocks a common safe pattern.
    """
    subs = {"git": "HEAD", "mktemp": "/tmp/mktemp.XXXXXX"}
    cmd = re.sub(rf"'[^']*'|{CURRENT_BRANCH.pattern}|{MKTEMP.pattern}",  # single-quoted text is never expanded
                 lambda m: m.group(0) if m.group(0)[0] == "'" else subs[re.match(r"\$\(\s*(\w+)", m.group(0)).group(1)], cmd)
    text = strip_heredocs(cmd)
    if (re.search(r"[()`|&]", re.sub(r"\d*[<>]&\d*-?|&>>?", "", text)) or STATEFUL.search(text)
            or STATEFUL.search(re.sub(r"[\\'\"]", "", text))):
        return cmd
    for m in re.finditer(rf"""(?:^|[;\n])[ \t]*(?:export[ \t]+)?([A-Za-z_]\w*)=({PLAIN_VALUE}|"{PLAIN_VALUE}"|'{PLAIN_VALUE}')[ \t]*(?=[;\n]|$)""", text):
        name, value = m.group(1), m.group(2).strip("\"'")
        use = re.compile(rf"\$(?:{name}|\{{{name}\}})(?!\w)")
        if (len(re.findall(rf"(?:^|(?<=[\s;&|('\x22])){name}(?!\w)", text)) == 1 and not use.search(text[:m.start()])
                and not any(use.search(q) for q in re.findall(r"'[^']*'", text))):
            cmd = use.sub(value, cmd)
    return cmd


def xargs_unsafe(name, rargv, reps=(), spread=()):
    """True when words appended by xargs, or put in place of one of the replace strings reps (spread: those of -J,
    which puts several words in place of one), could make this command one a rule blocks: any guarded tool, except rm
    that cannot recurse (no -r before a `--`, after which appended words are only paths), git subcommands no rule
    decides, and doppler when it surely starts no command."""
    if name == "doppler":
        words, starts, _, _, unknown, split = doppler_words(rargv)
        if unknown or split or all(may_be_run(w) for w in words[:1]):  # `run` with no command yet, or no sure subcommand
            return True
        # input inside the subcommand, or inside an option's name before it (`--conf{} secrets run`), may make it `run`
        # and so may the second of several words put in place of an option's value (`-J% doppler -p % secrets`)
        front = [w.translate(_unhide) for w in rargv[1:starts[0] + 1]] if starts else []
        return any(w in spread for w in front) or any(
            r in w and w.index(r) <= (w + "=").index("=") for r in reps
            for k, w in enumerate(front, 1) if k == starts[0] or w[0:1] == "-")
    if reps:  # -I/-J put input words anywhere, `--` and the subcommand included
        return name in ("rm", "git", "curl", "eval", "railway", "supabase") or name in SHELLS
    if name == "rm":
        return "--" not in rargv or rm_recursive(rargv[1:rargv.index("--")])
    if name == "git":
        i = 1
        while i < len(rargv) and rargv[i].startswith("-"):  # git's own options, as unresolved_blocks reads them
            i += 2 if rargv[i] in ("-C", "-c", "--git-dir", "--work-tree") else 1
        return i >= len(rargv) or rargv[i].translate(_unhide) in GIT_DECIDING
    return name in ("curl", "eval", "railway", "supabase") or name in SHELLS


def xargs_optwords(words):
    """Indices of `xargs` (words[0]) and its own option words, read by opt_words as unwrap() reads them, up to
    the command. An unknown value-taking option ends the run early, which only exempts fewer words: a block."""
    idx, j = {0}, 1
    while j < len(words) and words[j].startswith("-") and words[j] != "-":
        try:
            n = 1 if words[j] == "--" else opt_words("xargs", words[j:])
        except ValueError:  # unwrap() blocks this already; exempting fewer words only blocks more
            break
        idx.update(range(j, j + n))
        if words[j] == "--":
            break
        j += n
    return idx


def xargs_replstrs(words, letters="IJ"):
    """Every string an xargs -I/-J/-i/--replace among words could set as the replace string ("" when one cannot
    be read); with letters "J", only those of -J. All of them, not only the one xargs uses: which word is an option
    and which is another option's value is not worked out here, so every letter of every short-option cluster is read
    as a possible -I, -J or -i (`-0Ig`, `-iI`), and every `--r...` as --replace (GNU takes any unambiguous prefix; no
    other xargs long option starts with r)."""
    reps = set()
    for j, w in enumerate(words):
        if w.startswith("--r") and "I" in letters:
            name, eq, val = w.partition("=")
            reps.add(val if eq else "{}")
        elif w.startswith("-") and not w.startswith("--"):
            for k, c in enumerate(w[1:], 2):
                if c in letters:
                    reps.add(w[k:] or (words[j + 1] if j + 1 < len(words) else ""))
                elif c == "i" and "I" in letters:
                    reps.add(w[k:] or "{}")
    return reps


def rm_recursive(args):
    return bool(short_flags(args) & {"r", "R"}) or "--recursive" in args


def without_scripts(raw):
    """raw without the --command values behind doppler: check() reads such a script as a command of its own."""
    k = next((k for k, w in enumerate(raw) if tool_name(w.translate(_unhide)) == "doppler"), len(raw))
    return raw[:k + 1] + [w for before, w in zip(raw[k:], raw[k + 1:])
                          if before != "--command" and not w.startswith("--command=")]


def unresolved_blocks(raw, rargv, spec, doppler=True):
    """A block when a command word, or a word that decides one of the rules, is an expansion the guard cannot read.
    doppler: rargv is what doppler starts; False reads doppler as a command like any other.

    raw is the segment as parsed, rargv the same words after unwrap(); spec marks a segment behind a wrapper. There
    the parser also yields every later word as a possible command (`sudo a b` gives `a b` and `b`); those guesses
    are skipped here, since unwrap() already found the real command in the segment that starts with the wrapper.
    """
    first = raw[0].translate(_unhide) if raw else ""
    if not rargv or (spec and os.path.basename(first) not in WRAPPERS):
        return None
    if expands(rargv[0]):
        return f"cannot tell which command `{rargv[0].translate(_unhide)}` runs: name the command literally"
    name = tool_name(rargv[0].translate(_unhide))
    # unwrap() rebuilt the words (`env -S '...'`) when they are not a suffix of raw: then every raw word, split
    # the way -S splits it, counts as context, so an xargs or GIT_CONFIG in front is never lost
    behind = raw[:len(raw) - len(rargv)] if raw[len(raw) - len(rargv):] == rargv \
        else [p for w in (without_scripts(raw) if doppler else raw) for p in w.split()]
    if name == "git" and any(re.match(r"GIT_CONFIG\w*=", w.translate(_unhide)) for w in behind):
        return "`git` with `GIT_CONFIG*` set on the command: config from the environment can change what git runs"
    xargs = [os.path.basename(w.translate(_unhide)) == "xargs" for w in behind]
    after = [w.translate(_unhide) for w in behind[xargs.index(True):]] if any(xargs) else []
    reps = xargs_replstrs(after)
    sources = xargs_optwords(after)
    replace = bool(reps)
    # a replace string in any other word before the command (a wrapper, its options, env -S): xargs may rewrite it
    wrapped = any(r and r in w for j, w in enumerate(after) if j not in sources for r in reps)
    # a replace string inside the command word: input words choose the command, so nothing about it is known
    unsafe = (doppler or name != "doppler") and xargs_unsafe(name, rargv, reps, xargs_replstrs(after, "J"))
    if any(xargs) and (unsafe or wrapped or replace and (
            not reps or any(not r or r in rargv[0].translate(_unhide) for r in reps))):
        return (f"`xargs {name}`: xargs appends arguments the guard cannot see, so it cannot check the command; "
                "use `find ... -exec` or name the arguments")
    words = []
    if name in ("railway", "supabase"):  # up to `--`; the command after it is checked on its own
        words = rargv[1:rargv.index("--")] if "--" in rargv else rargv[1:]
    elif name in ("rm", "curl", "eval"):
        words = rargv[1:]
    elif name == "git":
        i = 1
        while i < len(rargv) and rargv[i].startswith("-"):
            i += 2 if rargv[i] in ("-C", "-c", "--git-dir", "--work-tree") else 1
        sub = rargv[i].translate(_unhide) if i < len(rargv) else ""
        rest = rargv[i + 1:]
        if any(expands(w) for w in rargv[1:i + 1]):
            words = rargv[1:i + 1]
        elif sub in GIT_DECIDING and not (sub == "worktree" and rest[:1] and rest[0] in ("add", "list")):
            words = rargv[1:]
    elif name in SHELLS:
        c, script = shell_script(rargv)
        op = next((k for k, a in enumerate(rargv[1:], 1) if not a.translate(_unhide).startswith("-")), None)
        end = (script if script is not None else len(rargv) - 1) if c is not None else op
        words = rargv[1:end + 1] if end is not None else []
    # rm and git: any expansion left in a deciding word blocks, even glued inside one (`res${E}et`,
    # `HEAD${X}`), since the guard cannot prove what the word becomes. Others keep the narrower rule.
    strict = name in STRICT
    bad = next((w for w in words if (expands(w) if strict else unresolved(w) or (expands(w) and option_like(w)))),
               None)
    if bad is not None:
        return (f"`{name}` with `{bad.translate(_unhide)}`: the guard cannot read what that expands to, so it "
                "cannot check the command; spell the value out")
    return None


STRICT = ("rm", "git", "railway", "supabase")
GLOB = re.compile(r"[*?[]")
BRACE = re.compile(r"\{[^{}]*(?:,|\.\.)[^{}]*\}")


def glob_blocks(argv, cwd):
    """bash expands braces and globs before the command runs (`git {reset,--hard}`, `rm -{r,f}`, `g?t`), so a
    guarded command's deciding word that has them blocks unless the guard can show what it becomes.

    The parser drops quotes, so a quoted `*` counts too (fail closed). A path glob is allowed when its matches in
    the known directory cannot become an option (none starts with `-`); after `--` nothing is an option.
    """
    first = argv[0]
    if GLOB.search(first) or BRACE.search(first):
        return f"cannot tell which command `{first}` runs: name the command literally"
    name = tool_name(first)
    if name not in STRICT:
        return None
    words = argv[1:]
    if name == "git":
        i = 0
        while i < len(words) and words[i].startswith("-"):
            i += 2 if words[i] in ("-C", "-c", "--git-dir", "--work-tree") else 1
        sub = words[i] if i < len(words) else ""
        if any(GLOB.search(w) or BRACE.search(w) for w in words[:i + 1]):
            return f"`git` with `{' '.join(words[:i + 1])}`: name the subcommand and its options literally"
        words = words[i + 1:] if sub in GIT_DECIDING else []
    elif name in ("railway", "supabase"):
        words = words[:words.index("--")] if "--" in words else words
    options = True
    for w in words:
        if w == "--" and options:
            options = False
            continue
        if BRACE.search(w):
            return f"`{name}` with `{w}`: brace expansion can make several words, options included; spell them out"
        if not GLOB.search(w):
            continue
        if not options:
            continue
        if w.startswith("-"):
            return f"`{name}` with `{w}`: the guard cannot tell which options that glob becomes; spell them out"
        if os.path.isabs(os.path.expanduser(w)):
            continue
        if cwd is None:
            return f"`{name}` with `{w}`: the directory is unknown, so the guard cannot tell what the glob matches"
        if any(os.path.relpath(m, cwd).startswith("-") for m in glob.glob(os.path.join(cwd, w))):
            return f"`{name}` with `{w}`: it matches a file whose name starts with `-`, which {name} reads as an option"
    return None


class Unreadable(str):
    """A block because the guard cannot read the command, not because a rule found something in it."""


def parse_failure(cmd):
    """A block reason when the shell parser cannot tokenize cmd (unbalanced quotes)."""
    if _shell_tokens and _strip and _shell_tokens(_strip(cmd)) is None:
        return Unreadable("the command has unbalanced quotes, so the guard cannot tell what it runs")
    return None


COMPOUND = {"if", "then", "else", "elif", "fi", "do", "done", "while", "until", "case", "esac", "for", "select",
            "function", "{", "}", "!", "coproc", "time"}


def cds_plain(cmd):
    """True when every `cd` in cmd provably runs and changes to its one directory: it starts a command list
    (`;`, newline, `(` or nothing before it), takes one directory and no redirect or extra word, and is followed
    by `;`, `&&`, newline, `)` or the end. Any other cd (`false && cd x`, `cd x | y`, `cd x >f`, `cd x y`, a cd
    in an if/loop/function) makes every cd in cmd leave the directory unknown, so relative paths block."""
    if not (_shell_tokens and _strip):
        return False
    toks = _shell_tokens(_strip(cmd))
    if toks is None:
        return False
    join = getattr(_pr_guard, "join_fd_dups", None)
    toks = [t.translate(_unhide) for t in (join(toks) if join else toks)]
    if "cd" not in toks:
        return True
    if COMPOUND & set(toks):
        return False
    is_op = lambda t: bool(t) and set(t) <= set(";&|()\n")
    for k, t in enumerate(toks):
        if t != "cd":
            continue
        if (toks[k - 1] if k else None) not in (None, ";", "\n", "("):
            return False
        j = k + 1
        while j < len(toks) and not is_op(toks[j]):
            j += 1
        if any(a.startswith("-") and a not in ("-", "--") for a in toks[k + 1:j]):
            return False  # `cd -@ /tmp` fails on bash 3.2 and stays put: options are not followed
        args = [a for a in toks[k + 1:j] if a != "--"]
        if len(args) > 1 or any(re.match(r"^\d*[<>&]", a) for a in args):
            return False
        if (toks[j] if j < len(toks) else None) not in (None, ";", "&&", "\n", ")"):
            return False
    return True


def cd_target(argv, cwd, oldcwd):
    """(new cwd, new oldcwd) after `cd`; None for a directory the guard cannot follow."""
    if any(a.startswith("-") and a not in ("-", "--") for a in argv[1:]):
        return None, cwd
    args = [a for a in argv[1:] if a != "--"]
    if not args:
        return os.path.expanduser("~"), cwd
    if args[0] == "-":
        return oldcwd, cwd
    if re.search(r"[$`]", args[0]) or ANSI in args[0]:
        return None, cwd
    d = join_dir(cwd, args[0].translate(_unhide))
    # a failed `cd` leaves the shell where it was (`;` still runs the next command), so only an existing
    # directory is followed
    return (d if d is not None and os.path.isdir(d) and os.access(d, os.X_OK) else None), cwd


# Every rule's decision, by global name: check() looks each up at call time, so the mutation check
# (tests/mutation_check.py) can disable one and prove that rule's own test file fails.
PREDICATES = ("glob_blocks", "rm_blocks", "git_reset_blocks", "git_push_blocks", "git_clean_blocks", "git_stash_blocks",
              "git_branch_D_blocks", "worktree_data_blocks", "supabase_blocks", "railway_blocks", "curl_writes",
              "railway_run_readonly", "nested_blocks", "shell_string_blocks", "curl_blocks", "unresolved_blocks",
              "doppler_child", "is_allowed_form")


FIND_ACTIONS = ("-exec", "-execdir", "-ok", "-okdir")


def find_actions(rargv, doppler):
    """(argv, cwd known) for each command a segment runs: the segment itself, or for `find`, every -exec/-ok action
    (each ends at `;` or `+`), or for `railway run`, also the child it runs here (whatever the environment).
    doppler: as for unwrap()."""
    if rargv and tool_name(rargv[0]) == "railway" and (inner := railway_inner(rargv[1:])):
        head = rargv[1:len(rargv) - len(inner)]
        if "run" in head or "local" in head:  # `ssh` runs its child remotely; run (alias local) runs it here
            return [(rargv, True)] + find_actions(unwrap(inner, doppler), doppler)
    if not rargv or os.path.basename(rargv[0]) != "find" or not any(a in FIND_ACTIONS for a in rargv):
        return [(rargv, True)]
    roots, words = [], rargv[1:]  # the start paths: `{}` is a path under one of them, not under the cwd
    while words and (words[0] in ("-H", "-L", "-P", "-D") or re.match(r"^-O\d*$", words[0])):
        words = words[2:] if words[0] == "-D" else words[1:]  # options before the roots
    for w in words:
        if w.startswith("-") or w in ("(", "!", ","):
            break
        roots.append(w)
    acts, cur = [], None
    for w in rargv[1:]:
        if cur is None:
            if w in FIND_ACTIONS:
                cur, indir = [], w.endswith("dir")
        elif w in (";", "\uE000", "+") and cur:
            acts.append((cur, indir))
            cur = None
        else:
            cur.append(w)
    if cur:  # an action with no terminator: find refuses it, but its words are checked anyway
        acts.append((cur, indir))
    # -execdir/-okdir run in each match's directory, which the guard cannot know: their cwd is unknown (None).
    # No root found means either GNU's implicit `.` or an option the guard doesn't know (BSD `-s`, `-x`, `-f path`)
    # hiding the real roots, so the cwd is unknown then too: fail closed rather than guess `.`.
    return [(unwrap([w.replace("{}", r.rstrip("/") + "/{}") for w in a], doppler), bool(roots) and not indir)
            for a, indir in acts for r in roots or ["."]]


# every wrapper option that takes no value of its own (GNU, BSD and util-linux manuals), the letters first; the word
# after any other option may be its value
FLAGS = {"env": ("i0v", "--ignore-environment", "--null", "--debug", "--list-signal-handling", "--default-signal",
                 "--ignore-signal", "--block-signal", "--help", "--version"),
         "sudo": ("ABbEeHiKklNnPSsVv", "--askpass", "--bell", "--background", "--preserve-env", "--edit", "--set-home", "--help",
                  "--login", "--remove-timestamp", "--reset-timestamp", "--list", "--no-update", "--non-interactive",
                  "--preserve-groups", "--stdin", "--shell", "--version", "--validate"),
         "xargs": ("0eiloprtx", "--null", "--eof", "--replace", "--max-lines", "--open-tty", "--interactive",
                   "--no-run-if-empty", "--verbose", "--exit", "--show-limits", "--help", "--version"),
         "time": ("ahlpqVv", "--append", "--portability", "--quiet", "--verbose", "--help", "--version"),
         "timeout": ("fpv", "--foreground", "--preserve-status", "--verbose", "--help", "--version"),
         "nice": ("", "--help", "--version"), "nohup": ("", "--help", "--version"), "stdbuf": ("", "--help", "--version"),
         "setsid": ("cfhVw", "--ctty", "--fork", "--wait", "--help", "--version"),
         "ionice": ("htV", "--ignore", "--help", "--version"), "caffeinate": ("dimsu",), "doas": ("Lns",),
         "command": ("pVv",), "exec": ("cl",),
         "watch": ("bCcdeghprtvwx", "--no-rerun", *WATCH_LONG)}


def names_command(words):
    """Whether one of these words, which stand between a wrapper and a guessed command, surely is a command itself:
    the guess is then an argument (`env python3 x.py doppler ...`). A word behind an option may be its value.
    shortcut: a value named like a read-only command (`sudo -u cat doppler ...`) counts as that command."""
    value, wrapper = False, "env"  # the parser drops env and leaves its options
    for w in words:
        w = os.path.basename(w.translate(_unhide))
        if w in WRAPPERS and not value:
            wrapper = w
        if w in READONLY_CMDS:
            return True
        if w.startswith("-"):
            letters, *names = FLAGS.get(wrapper, ("",))
            rest = w[1:].lstrip(letters)  # `-nE` is two options, `-n1` holds its value, `-nu` wants one
            value = w not in ("--", *names) and "=" not in w if w.startswith("--") else len(rest) == 1 and rest.isalpha()
        elif value or w in WRAPPERS or expands(w) or re.match(r"\w+\+?=|[\d.]+[a-z]?$", w):
            value = False
        else:
            return True
    return False


def check(cmd, cwd, depth=0, waived=None, doppler=None, anew=False):
    """The shared dispatcher: return a block reason, or None to allow.

    With a `waived` list (data-ok given), DataBlock reasons are appended to it instead of returned.
    doppler: None for every caller but check() itself, which passes True to read the command once more without the
    redirections of its doppler commands: only what doppler starts is checked then. The command as written is checked
    after that, and there doppler is a command like any other.
    anew: cmd is a wrapper that doppler starts; an absolute directory in it (`env -C /tmp`) is followed although cwd
    is unknown. Elsewhere join_dir() fails on one and the command is blocked, as before doppler was read.
    """
    global _config_written, _shell_set
    if depth > MAX_DEPTH:
        return "command nests shells/substitutions too deeply to check"
    behind = doppler  # check only what doppler starts
    if depth == 0 and not behind:  # shortcut: one flag per top-level command; nested checks see the outer command's text
        # quotes and backslashes removed too: `git con"fig"` is `git config` once the shell has read it
        # and continuations joined: nested commands are checked before any segment, so this text check must see
        # every spelling the shell would run as git config
        _config_written = any(CONFIG_WRITE.search(t) for c in (cmd, join_continuations(cmd))
                              for t in (c, re.sub(r"\$(?=')|['\"\\]", "", c)))
        _shell_set = False
    # A comment ending in a backslash: where the quoting can't be followed (a quoted heredoc fed to a shell,
    # `bash -c '...'`), whether that backslash joins the next line is unknown, so check both readings.
    unjoined = re.sub(r"(#[^\n]*)\\\n", r"\1\n", cmd)
    if unjoined != cmd:
        why = check(unjoined, cwd, depth, waived, anew=anew)
        if why:
            return why
    cmd = join_continuations(cmd)
    _shell_set = _shell_set or not behind and sets_foreign_shell(cmd)
    try:
        why = parse_failure(cmd) or (nested_blocks(cmd, cwd, depth, waived) if doppler is None else None)
    except ValueError as e:  # an unclosed `$(`: the guard cannot tell what runs
        return Unreadable(f"cannot parse the command ({e})")
    if why:
        return why
    if doppler is None:
        text = _strip(cmd) if _strip else cmd
        readings = {drop_redirects(text, shell) for shell in range(len(REDIRECTIONS))} - {text}
        for t in readings:  # stripped text has no heredoc bodies left, so their `<<EOF` goes too
            why = check(re.sub(rf"(?<!<)<<-?(?!<){_TARGET}", " ", t).translate(_unhide), cwd, depth, waived, True, anew)
            if why:
                return why
        doppler = not readings
    stack, oldcwd, spec, chain, at = [], None, False, [], 0
    resolved = resolve(cmd)
    plain = cds_plain(resolved)
    for raw in segments(resolved, raw=True):
        if raw is OPEN:
            stack.append((cwd, oldcwd, spec))
            continue
        if raw is CLOSE:
            cwd, oldcwd, spec = stack.pop() if stack else (cwd, oldcwd, spec)
            continue
        if raw is CD_WRAPPED:  # a command behind a wrapper: its directory is unknown, any word may be the command
            cwd, spec = None, True
            continue
        guess = spec and os.path.basename(raw[0].translate(_unhide)) not in WRAPPERS  # see unresolved_blocks
        # argument: words that surely are no command. Behind a wrapper the parser yields each tail of the same
        # words in turn; chain is the first one, at where in it this one starts
        k = len(chain) - len(raw)
        chain, at = (chain, k) if spec and k > at and chain[k + 1:] == raw[1:] else (raw, 0)
        argument = spec and names_command(chain[:at])
        if GUESS in raw[0]:
            raw, guess, argument = [raw[0].replace(GUESS, "")] + raw[1:], True, True
        try:
            try:
                actions = find_actions(unwrap(raw, doppler), doppler)
            except ValueError:  # `env echo doppler ...` only prints: an argument the guard cannot read is no block
                if not argument:
                    raise
                actions = find_actions(unwrap(raw, False), False)
            else:  # a wrapper behind doppler: the parser knows its directory (`env -C`, sudo), unwrap() does not
                child = raw
                while doppler and child and tool_name(child[0].translate(_unhide)) == "doppler":  # doppler may start doppler
                    child = doppler_child(child)
                if child and child is not raw and os.path.basename(child[0].translate(_unhide)) in WRAPPERS:
                    why = check(shlex.join(w.translate(_unhide) for w in child), cwd, depth + 1, waived, anew=True)
                    if why and not (argument and isinstance(why, Unreadable)):
                        return why
        except ValueError as e:
            if behind and not may_start_doppler(" ".join(raw)):  # only a redirection named it (`xargs >| doppler.log -0P 2`)
                continue
            return Unreadable(f"cannot read the wrapper options ({e}); spell each option as its own word")
        # what the command starts when doppler is read as any other command
        others = find_actions(unwrap(raw, False), False) if behind or doppler and may_start_doppler(" ".join(raw)) else actions
        if not behind and others is not actions:  # that reading first: `npx foo doppler run --command xargs` hands xargs to foo
            for rargv, _ in others:
                why = unresolved_blocks(raw, rargv, spec, False)
                if why:
                    return Unreadable(why)
        for rargv, here in actions:
            if not rargv:
                continue
            wd = cwd if here else None
            argv = [w.translate(_unhide) for w in rargv]
            name = tool_name(argv[0])
            printed = argument and (name == "doppler" or (rargv, here) not in others)  # what doppler would start, too
            if behind and (rargv, here) in others and name not in ("doppler", "cd", "pushd", "popd"):
                continue
            if CONFIG_WRITE.search(" ".join(argv)):  # the parsed words, for spellings the text check above misses
                _config_written = True
            why = unresolved_blocks(raw, rargv, spec, doppler) or (None if guess else glob_blocks(argv, wd))
            if why and not printed:
                return Unreadable(why)
            if name == "cd":
                known = "/" if anew and cwd is None and os.path.isabs(argv[-1]) else cwd
                cwd, oldcwd = cd_target(argv, known, oldcwd)[0] if plain else None, cwd
                continue
            if name in ("pushd", "popd"):  # shortcut: the directory stack (and CDPATH) is not modeled
                cwd = None
                continue
            if name == "curl":
                why = curl_blocks(argv[1:])
            elif name in SHELLS or name == "eval":
                why = shell_string_blocks(name, argv, wd, depth, waived)
                if printed and isinstance(why, Unreadable):
                    why = None
            elif name == "rm":
                why = rm_blocks(argv[1:], wd) or rm_worktree_data(argv[1:], wd)
            elif name == "git":
                # GIT_DIR / GIT_WORK_TREE set anywhere in the command point git at a repo the guard does not follow
                gd = None if re.search(r"\bGIT_(?:DIR|WORK_TREE|COMMON_DIR|CONFIG\w*)\b", resolved) else wd
                why = check_git(argv, gd) or git_worktree_data(argv, wd)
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


# a value that may be a doppler token: --token, -t (also at the end of a cluster, or with the value attached), or in
# DOPPLER_TOKEN; quotes may be anywhere in it
TOKEN = re.compile(r"""(?:--token['"]?(?:=|\s+)|(?<![\w-])-[A-Za-z]*t['"]?(?:=|\s+)|(?<![\w-])-t|DOPPLER_TOKEN\w*=)"""
                   r"""((?:'[^']*'|"[^"]*"|\\.|[^\s'"\\;|&])+)""")


def names_doppler(cmd):
    """Whether cmd names doppler or a DOPPLER_ variable, so that it may hold a token."""
    return "doppler" in re.sub(r"['\"\\\n]", "", cmd).lower()


def redact(text, cmd):
    """text without the doppler tokens in cmd: a block reason may quote words of the command."""
    if not names_doppler(cmd):
        return text
    texts = [t for c in (cmd, join_continuations(cmd)) for t in (c, *(r.sub(" ", c) for _, r in REDIRECTIONS[1:]))]  # `--token >x T`
    found = {v for c in texts for t in (c, re.sub(r"['\"\\]", "", c)) for v in TOKEN.findall(t)}
    found |= {v for c in texts for v in re.findall(r"dp\.[a-z]+\.[\w.-]+", c)}  # the shape of one, wherever it is
    found |= {f(v) for v in found for f in (lambda v: re.sub(r"['\"\\]", "", v), lambda v: v.strip("'\""))}
    found = sorted(found - {""}, key=len, reverse=True)
    return re.sub("|".join(map(re.escape, found)), "[redacted]", text) if found else text


def log_event(entry, cmd, cwd):
    """Append a guard event (a data-ok waiver) to $DESTRUCTIVE_GUARD_LOG, else ~/.claude/state/destructive-guard.jsonl."""
    try:
        path = os.path.expanduser(os.environ.get("DESTRUCTIVE_GUARD_LOG")
                                  or "~/.claude/state/destructive-guard.jsonl")
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        with open(path, "a") as f:
            f.write(json.dumps({"ts": datetime.datetime.now().astimezone().isoformat(timespec="seconds"),
                                "command": "(names doppler: not stored)" if names_doppler(cmd) else cmd[:500],
                                "cwd": cwd, **entry}) + "\n")
    except OSError as e:  # a failed log never changes the decision; it is reported
        print(f"destructive-guard: could not log the {entry.get('event')} event: {e}", file=sys.stderr)


# one word of a command, quoted or not, with nothing for the shell to expand, chain, redirect or comment out
# (a # inside a word is plain text; zsh makes a path of an unquoted =word, also after = or :); a backslash outside
# single quotes is not read, so the normal rules decide
PLAIN_WORD = r"""(?![#=])(?:[A-Za-z0-9_./:@%+,#-]|(?<![=:])=|[^\x00-\x7f]|'[^']*'|"[^"$`\\]*")+"""


def has_acl(fd):
    """Whether an open file has a macOS ACL, which its mode does not show (a Linux one does, as the group bits)."""
    if sys.platform != "darwin":
        return False
    import ctypes  # only needed when there is a setting to check
    libc = ctypes.CDLL(None, use_errno=True)
    libc.acl_get_fd_np.restype = ctypes.c_void_p
    ctypes.set_errno(0)
    # 0x100 is ACL_TYPE_EXTENDED; no ACL is NULL with ENOENT, and any other failure counts as having one
    return bool(libc.acl_get_fd_np(fd, 0x100)) or ctypes.get_errno() != errno.ENOENT


def allowed_forms():
    """The exact argv lists in ALLOWED_FORMS, `[["doppler", "run", ...], ...]`; none when the file is missing. A
    file that is malformed, holds anything but `doppler run` commands, or that someone other than the guard's own
    owner could write allows nothing, and says so."""
    try:
        # one descriptor, so the file checked is the file read; O_NONBLOCK: opening a FIFO must not hang the hook
        with open(os.open(ALLOWED_FORMS, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), encoding="utf-8") as f:
            st = os.fstat(f.fileno())
            if not stat.S_ISREG(st.st_mode) or st.st_uid != os.stat(__file__).st_uid or st.st_mode & 0o022:
                raise ValueError("it must be a regular file with the guard's owner and no group or world write")
            if has_acl(f.fileno()):
                raise ValueError("it must not have an ACL")
            forms = json.load(f)
        if not isinstance(forms, list) or not all(isinstance(a, list) and all(isinstance(w, str) for w in a)
                                                  and a[:2] == ["doppler", "run"] for a in forms):
            raise ValueError("it must be a JSON list of argv lists that start with doppler, run")
        return forms
    except FileNotFoundError:  # the default: nothing is allowed
        return []
    except (OSError, ValueError, RecursionError) as e:
        print(f"destructive-guard: ignoring {ALLOWED_FORMS}: {e}", file=sys.stderr)
        return []


def is_allowed_form(cmd):
    """True when cmd as a whole is one configured command, word for word: no other text, not even a comment."""
    if not re.fullmatch(rf"[ \t]*{PLAIN_WORD}(?:[ \t]+{PLAIN_WORD})*[ \t]*", cmd):
        return False
    argv = shlex.split(cmd)
    return argv[:2] == ["doppler", "run"] and argv in allowed_forms()


def decide(cmd, cwd):
    """-> (exit code, stderr message, log entries). Nothing written into the command can approve a block."""
    data_ok = DATA_OK.search(cmd)
    waived = [] if data_ok else None
    try:
        why = None if is_allowed_form(cmd) else check(cmd, cwd, waived=waived)
    except Exception as e:  # never let a parser bug wave a command through
        why = f"the guard could not parse this command ({type(e).__name__}: {e})"
    logs = [{"event": "worktree_data_ok", "reason": redact(data_ok.group(1).strip(), cmd)}] if waived else []
    if not why:
        return 0, "", logs
    note = "" if segments is not _crude_segments else (
        " (vendored parser missing, so quoted/heredoc text was checked too: "
        "vendored_pr_guard.py is missing beside the guard: reinstall the destructive-guard release)")
    ask = ("Ask the user to run it themselves. The command is not repeated here: it names doppler, so it may hold a token."
           if names_doppler(cmd) else f"Ask the user to run it themselves: `! {cmd}`.")
    return 2, f"Blocked by destructive-guard (release {RELEASE}): {redact(why, cmd)}.{note} {ask}", logs


def main():
    try:
        data = json.load(sys.stdin.buffer)  # bytes: JSON is UTF-8 whatever the locale
    except ValueError as e:
        print(f"Blocked by destructive-guard (release {RELEASE}): the hook input is not JSON ({e}), "
              "so the command cannot be checked.", file=sys.stderr)
        return 2
    if not isinstance(data, dict):
        print(f"Blocked by destructive-guard (release {RELEASE}): the hook input is not a JSON object, "
              "so the command cannot be checked.", file=sys.stderr)
        return 2
    if data.get("tool_name") != "Bash":
        return 0
    ti = data.get("tool_input")
    cmd = ti.get("command") if isinstance(ti, dict) else None
    if not isinstance(cmd, str):
        print(f"Blocked by destructive-guard (release {RELEASE}): the hook input has no string "
              "`tool_input.command`, so the command cannot be checked.", file=sys.stderr)
        return 2
    cwd = data.get("cwd") or os.getcwd()
    code, msg, logs = decide(cmd, cwd)
    for entry in logs:
        log_event(entry, cmd, cwd)
    if msg:
        print(msg, file=sys.stderr)
    return code


def selftest():
    """Smoke test with no dependencies beyond the vendored parser: one case per rule, through decide().

    The installer runs it under `/usr/bin/python3 -I -S` before switching releases; the full per-rule
    suite is tests/ (pytest).
    """
    wt = os.path.expanduser("~/projects/x")
    blocked = [
        "rm -rf src", "git reset --hard", "git push -f", "git push origin main", "git clean -fd", "git stash drop",
        "git branch -D x", "supabase db reset --linked", "railway up", "railway variables --set A=1 -e production",
        "railway run -e production -- curl -s -X POST https://x.test", "bash -c 'git reset --hard'",
        "echo $(git reset --hard)", "bash <<EOF\ngit reset --hard\nEOF",
        "git reset --hard # destructive-ok: asked", "git branch -D x # data-ok: disposable",
        "rm -r src", "git push --all", "curl -X DELETE https://x.test", "echo $(", "git \"$SUB\" --hard",
        "railway run -e production -- python3 -c 'print(1)'", "doppler run -p x -c y -- git reset --hard",
    ]
    allowed = [
        "rm -rf .worktrees/x", "rm -rf /tmp/foo", "git status", "git push origin feat/x", "git clean -n",
        "supabase db reset", "railway logs", "railway run -e production -- curl -s https://x.test/health | jq .",
        "git commit -m 'never git reset --hard'", "curl -s https://x.test", "d=$(mktemp -d); rm -rf \"$d\"",
    ]
    fails = [f"not blocked: {c!r}" for c in blocked if decide(c, wt)[0] != 2]
    fails += [f"blocked: {c!r}: {decide(c, wt)[1]}" for c in allowed if decide(c, wt)[0] != 0]
    if "destructive-ok" in decide("git branch -D x", wt)[1]:
        fails.append("block message mentions a marker")
    t = time.time()
    check("echo " + "$(" * 30 + "x" + ")" * 30, wt)
    if time.time() - t > 0.5:
        fails.append(f"nested $( took {time.time() - t:.1f}s")
    if segments is _crude_segments:
        fails.append("vendored parser not loaded")
    print("\n".join(fails) or f"ok: {len(blocked)} blocked, {len(allowed)} allowed")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(selftest() if sys.argv[1:] == ["--selftest"] else main())
