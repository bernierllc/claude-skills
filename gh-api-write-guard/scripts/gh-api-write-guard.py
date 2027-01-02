#!/usr/bin/env python3
"""PreToolUse guard: block an agent's `gh api` writes to GitHub objects an authorized human administrator owns.

When the hook can read the call, blocks a non-GET/HEAD `gh api` call whose path is one of:
  repos/<o>/<r>/environments/<name>[/...]      (except PUT/DELETE of .../secrets/<NAME>)
  repos/<o>/<r>/rulesets[/...]
  repos/<o>/<r>/branches/<b>/protection[/...]
  orgs/... and organizations/<id>/...          (every path under these roots, rulesets included)
  enterprises/...                              (every path under this root, rulesets included)
(Other organization and enterprise roots, teams/, scim/, admin/ and enterprise/, are not protected.)
plus `gh api graphql` mutations naming branch protection, rulesets or environments, a repository PATCH that sets
`default_branch` (or whose body cannot be inspected), and `gh repo edit --default-branch`. When the hook can
read the call, direct `curl` and `wget` writes are refused for the same objects: any write to a ruleset path, a
GraphQL mutation or opaque GraphQL body, and a repository write that sets `default_branch` or has a body the hook
cannot read. When the hook can read the call, a `gh alias` definition that could later make a protected write is
refused when it is set. SKILL.md "Known limits" says what gets past.

PUT, PATCH and DELETE of an existing ruleset are refused through gh api, curl and wget when the hook can read the
call (see "Known limits"). The one such write it allows by design is CREATING a ruleset, and it is OFF BY DEFAULT: it
needs an installation file (see CONFIG_PATH and the skill's SKILL.md) holding five values (secret-store project,
secret-store config, repository owner, ask repository, authority key). Without that file the hook allows no create that it reads (SKILL.md
"Known limits" says what it does not read).
With it, a create is allowed only in exactly this single-command shape:

  doppler run --only-secrets GH_TOKEN -p <project> -c <config> -- gh api -X POST repos/<owner>/<repo>/rulesets --input <file>  # ask: <issue URL>

where <project>, <config> and <owner> equal the installation values, the payload file says "target": "branch", the
`# ask:` URL is a direct URL of an open issue labelled `ask` in the configured ask repository whose text holds the whole
line `ruleset: <owner>/<repo> <payload-file-name>` naming this pair, and `aec authority check <authority key> --actor
$AEC_ACTOR` exits 0 with both gates passed. A create adds a ruleset and cannot remove or weaken a check in an existing
one. The hook checks names, not payload bytes. `gh` and `aec` run only from absolute paths that pass one trust check
(owned by root or the current user, no group/other write bit and no write-granting ACL on the file or any directory
above it), never from PATH.

Threat model: the hook parses the line with the vendored shell parser beside it (parable.py; see lex): operators count only when unquoted, redirections are
removed, and every word records whether run-time expansion can change it (dynamic) or split it into more words
(split). On a line it can parse, command decisions use those roles, so a quoted ';' or a body value reading '-X GET' is just
data. Regexes over the text also decide: curl and wget hosts and protected paths, xargs/eval/exec/source near
`api`, a line it cannot parse, a line it cannot judge in time, a heredoc near a protected api path, an expansion cap and a crash of the hook. A parser or 1.1.0 file that does not
load as shipped refuses every command. When it
can read the call, it blocks a write whose endpoint is built at run time or is not canonical (%-encoded, dot
segments, //), a split word near a protected path, a gh subcommand built at run time, and xargs/eval/exec/source
near `api`.

Scope: this guard is aimed at honest and accidental protected writes only, and some get past (SKILL.md "Known limits"). Obfuscated spellings (ANSI-C quoting,
${IFS} standing in for whitespace, commands built at run time, a script or another client holding a credential with
administration rights) are OUT OF SCOPE: the real control there is credential permissions. A text parser over shell
input is not an access control; the hook is a guard rail for the agent's own shell.

Input: Claude Code PreToolUse JSON on stdin (`tool_input.command`). `--version` prints HOOK_VERSION.
"""
import hashlib
import importlib.util
import json
import os
import pwd
import re
import signal
import stat
import subprocess
import sys
import time
from urllib.parse import unquote

HOOK_VERSION = "1.2.0"

VALUE_FLAGS = {"-X", "--method", "-f", "--raw-field", "-F", "--field", "-H", "--header", "--input",
               "-q", "--jq", "-t", "--template", "--hostname", "--cache", "-p", "--preview"}
BODY_FLAGS = {"-f", "--raw-field", "-F", "--field", "--input"}
READ_METHODS = {"GET", "HEAD"}

PROTECTED = [
    (re.compile(r"^repos/[^/]+/[^/]+/environments/[^/]+(/.*)?$", re.I), "a deployment environment"),
    (re.compile(r"^repos/[^/]+/[^/]+/rulesets(/.*)?$", re.I), "a repository ruleset"),
    (re.compile(r"^repos/[^/]+/[^/]+/branches/.+/protection(/.*)?$", re.I), "branch protection"),
    (re.compile(r"^(orgs|organizations)(/.*)?$", re.I), "an organization object"),
    (re.compile(r"^enterprises(/.*)?$", re.I), "an enterprise object"),
]  # case-insensitive: a server that folds the case of a fixed segment must not get past the guard (GAWG-23)
RULESET_COLLECTION = re.compile(r"^repos/([^/]+)/([^/]+)/rulesets$", re.I)
REPO_ROOT = re.compile(r"^repos/[^/]+/[^/]+$", re.I)
ENV_SECRET = re.compile(r"^repos/[^/]+/[^/]+/environments/[^/]+/secrets/[^/]+$", re.I)
INDIRECT_ALWAYS = re.compile(r"(^|[\s;&|(])(\S*/)?(xargs|parallel|eval|exec|source|-exec|-execdir)(?=[\s<>|;&()]|$)")
PROTECTED_HINT = re.compile(r"(?i)rulesets|environments|/protection|\borgs\b|\borganizations/|\benterprises/|graphql|default_branch|default-branch")
# Programs that only read: an indirect-exec word among their own arguments is data (a grep pattern, a file name), not a
# command to run. Nothing else gets this allowance, so every other command keeps the strict check.
READ_ONLY_EXES = frozenset(
    {n for n in ("grep", "egrep", "fgrep", "cat", "head", "tail", "wc", "ls")}
    | {d + "/" + n for d in ("/bin", "/usr/bin") for n in ("grep", "egrep", "fgrep", "cat", "head", "tail", "wc", "ls")}
)  # exact spellings only: a project-local ./tools/grep is not a reader
HEREDOC = re.compile(r"<<(?!<)")  # << or <<-, not the <<< here-string
POSITIONAL = re.compile(r"\$\{?[@*0-9#]")
GH_HINT = re.compile(r"(?i)\bapi\b|\bgh\b|rulesets|environments|/protection|\borgs/|\borganizations/|\benterprises/|graphql")
BARE_GH = ("gh", "/opt/homebrew/bin/gh", "/usr/local/bin/gh", "/usr/bin/gh")  # names that mean gh when judging whether args are data
ASSIGNMENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=")
NON_CANONICAL = re.compile(r"%|//|#|(^|/)\.\.?(/|$)")  # gh drops a #fragment before sending, so it would hide the path (GAWG-16)
REPO_BY_ID = re.compile(r"^repositories(/|$)", re.I)  # the repository-ID alias of repos/<o>/<r>; its writes are refused (GAWG-17)
MAX_PAYLOAD = 1 << 20  # a ruleset payload is small; the hook reads at most this many bytes
CWD = os.getcwd()  # main() replaces it with the hook input's cwd, so a relative --input resolves as the shell will
GRAPHQL_PROTECTED = re.compile(r"(?is)\bmutation\b.*(BranchProtectionRule|Ruleset|Environment)")
EXPANSION_START = re.compile(r"[A-Za-z0-9_{(@*#?!$-]")


class Word(str):
    """One shell word after quote removal. dynamic: part of it is computed at run time ($x, ${..}, $(..), $'..').
    split: bash may turn it into several words (an unquoted expansion, "$@", or brace expansion {a,b})."""
    dynamic = split = False


class Op(str):
    """An unquoted control operator: ; & | ( ) or newline. It ends a command."""


class Redir(str):
    """An unquoted redirection operator. The next word is its target (none after `>&-` / `<&-`)."""


# The two files beside this hook. A missing, empty, truncated, unreadable or changed one refuses every command.
OWN_FILES = {
    "parable.py": "cf768550f4e60afe94a5dd19cb7f2005ed22bf7fa071c58f4cfe5bb1ab85051e",
    "gh_api_write_guard_v110.py": "2abbdb0fd22d0d51e3c535cd963051e49e31f87ecd8e34d0a74e486854328fac",
}


class Mark(str):
    """The URL from a `# ask: <URL>` comment; it ends the command on that line."""


class Unparsed(ValueError):
    """The parser rejected the line (or crashed on it)."""


_parable = None


def _load(name, filename):
    path = os.path.join(os.path.dirname(os.path.realpath(__file__)), filename)
    with open(path, "rb") as f:
        if hashlib.sha256(f.read()).hexdigest() != OWN_FILES[filename]:
            raise ImportError(filename + " is not the file this hook shipped with")
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _parser_module():
    """The vendored parser beside this file."""
    global _parable
    if _parable is None:
        module = _load("gh_guard_parable", "parable.py")
        _mark_closed_heredocs(module.Parser)
        _parable = module
    return _parable


def _mark_closed_heredocs(parser_class):
    """The parser does not say whether a heredoc met its delimiter, so mark each one that does: a line after its own
    opener that is exactly the delimiter. `EOF)`, end of text, and a body the parser never read stay unmarked."""
    gather = parser_class._gather_heredoc_bodies

    def marked(self):
        for doc in self._pending_heredocs:
            start = self.pos
            while self.pos < self.length:
                line, end = self._read_heredoc_line(doc.quoted)
                if self._line_matches_delimiter(line, doc.delimiter, doc.strip_tabs)[0]:
                    doc.closed = True
                    break
                self.pos = end + 1
            self.pos = start
            self._pending_heredocs = [doc]  # one at a time, so the next one starts where this one ended
            gather(self)

    parser_class._gather_heredoc_bodies = marked


def lex(cmd):
    """-> (items, subs): the line as Words/Ops/Redirs/Marks, and the item list of every command substitution
    ($(..), `..`, <(..), >(..)), which runs too and is checked like the line. Structure comes from the Parable
    parser; this turns its tree back into the flat stream the rules read. Raises ValueError when it cannot follow
    the line (the parser rejects it, NUL, ${..} holding quotes or substitutions)."""
    if "\x00" in cmd:
        raise ValueError("NUL in command")
    # Neither of these is known to reach a write; they are refused because how bash reads them depends on context.
    if "\r" in cmd:
        raise Unparsed("carriage return in command")
    if "\\\n" in cmd and re.search(r"<<-?[ \t]*(?:\\|['\"])", cmd):
        raise Unparsed("a backslash-newline beside a quoted-delimiter heredoc")
    if "`" in cmd and re.search(r"#[^\n]*\\\n", cmd):  # the parser joins it before the substitution is seen
        raise Unparsed("a continued comment beside backticks")
    items, subs = _tokens(cmd)
    # The parser drops comments, so the `# ask:` marker is recovered here: it counts only when the parser itself
    # treats that `#` as a comment (a word at that spot would add a token; inside a comment it adds none).
    m = re.search(r"(?:^|(?<=[ \t\n;&|()]))#[ \t]*ask:[ \t]+(\S+)[ \t\r\n]*\Z", cmd)
    if m:
        head = cmd[:m.start()]
        try:
            if _shape(_tokens(head)) == _shape((items, subs)) != _shape(_tokens(head + "x")):
                items.append(Mark(m.group(1)))
        except ValueError:
            pass  # the line before the `#` does not parse on its own, so there is no marker
    return items, subs


def _shape(lexed):
    return [[(type(x).__name__, str(x)) for x in part] for part in (lexed[0], *lexed[1])]


def _tokens(cmd):
    parable = _parser_module()
    items, subs = [], []
    try:
        for k, node in enumerate(parable.Parser(cmd, False, False).parse()):
            if k:
                items.append(Op("\n"))
            _emit(node, items, subs)
    except ValueError:
        raise
    except Exception as e:  # ParseError, RecursionError or a parser bug: all mean "cannot follow this line"
        raise Unparsed(f"{type(e).__name__}: {e}") from e
    return items, subs


def _emit(node, out, subs):
    """Append one parser node to `out`, keeping shell keywords as words, as they appear on the line."""
    def kw(*words):
        out.extend(_word(w, subs) for w in words)

    def ops(text):
        out.extend(Op(c) for c in text)

    def walk(child):
        _emit(child, out, subs)

    def do_done(body):
        ops(";")
        kw("do")
        walk(body)
        ops(";")
        kw("done")

    kind = node.kind
    if kind == "command":
        for w in node.words:
            _emit_word(w, out, subs)
    elif kind == "list":
        for part in node.parts:
            walk(part)
    elif kind == "operator":
        ops(node.op)
    elif kind == "pipeline":
        for k, part in enumerate(node.commands):
            if k and "pipe-both" not in (part.kind, node.commands[k - 1].kind):
                ops("|")
            walk(part)
    elif kind == "pipe-both":
        ops("|&")
    elif kind == "redirect":
        _emit_redirect(node, out, subs)
    elif kind == "heredoc":  # the body is data for the program; violations() refuses heredocs near protected paths
        delim = _word(node.delimiter, subs)
        delim.heredoc = node
        out.extend((Redir("<<-" if node.strip_tabs else "<<"), delim))
    elif kind == "subshell":
        ops("(")
        walk(node.body)
        ops(")")
    elif kind == "brace-group":
        kw("{")
        walk(node.body)
        ops(";")
        kw("}")
    elif kind == "if":
        kw("if")
        walk(node.condition)
        ops(";")
        kw("then")
        walk(node.then_body)
        if node.else_body:
            ops(";")
            kw("else")
            walk(node.else_body)
        ops(";")
        kw("fi")
    elif kind in ("while", "until"):
        kw(kind)
        walk(node.condition)
        do_done(node.body)
    elif kind in ("for", "select"):
        kw(kind, node.var)
        if node.words is not None:
            kw("in")
            for w in node.words:
                _emit_word(w, out, subs)
        do_done(node.body)
    elif kind == "for-arith":
        for text in (node.init, node.cond, node.incr):
            _arithmetic(text)
        kw("for")
        do_done(node.body)
    elif kind == "case":
        kw("case")
        _emit_word(node.word, out, subs)
        kw("in")
        for arm in node.patterns:
            ops("\n")
            kw(arm.pattern)
            ops(")")
            if arm.body:
                walk(arm.body)
            ops(";;")
        kw("esac")
    elif kind == "function":
        kw(node.name)
        ops("()")
        walk(node.body)
    elif kind == "coproc":
        kw("coproc", *([node.name] if node.name else []))
        walk(node.command)
    elif kind in ("negation", "time"):
        kw("!" if kind == "negation" else "time", *(["-p"] if getattr(node, "posix", False) else []))
        if node.pipeline:
            walk(node.pipeline)
    elif kind == "cond-expr":
        kw("[[")
        walk(node.body)
        kw("]]")
    elif kind == "unary-test":
        kw(node.op)
        _emit_word(node.operand, out, subs)
    elif kind == "binary-test":
        _emit_word(node.left, out, subs)
        kw(node.op)
        _emit_word(node.right, out, subs)
    elif kind in ("cond-and", "cond-or"):
        walk(node.left)
        ops("&&" if kind == "cond-and" else "||")
        walk(node.right)
    elif kind == "cond-not":
        kw("!")
        walk(node.operand)
    elif kind == "cond-paren":
        ops("(")
        walk(node.inner)
        ops(")")
    elif kind == "arith-cmd":
        _arithmetic(node.raw_content)
        ops(";")  # only a command boundary: `(` `)` side by side reads as a function definition
    elif kind not in ("empty", "comment"):
        raise Unparsed(f"unhandled shell construct {kind}")
    for r in getattr(node, "redirects", None) or []:
        walk(r)


def _emit_word(w, out, subs):
    array = next((p for p in w.parts if p.kind == "array"), None)
    if array is None:
        out.append(_word(w.value, subs))
        return
    # `x=(..)`: the elements are listed as their own words, so an argv kept in an array is read like a command
    out.extend((_word(w.value[:w.value.index("(")], subs), Op("(")))
    for element in array.elements:
        _emit_word(element, out, subs)
    out.append(Op(")"))


def _emit_redirect(node, out, subs):
    fd, op = re.match(r"(\d*|\{\w+\})(.*)", node.op, re.S).groups()
    if fd.startswith("{"):
        out.append(_word(fd, subs))
    target = node.target.value
    if target.startswith("&"):  # the parser puts the `&` of >&2, <&- on the target
        op, target = op + "&", target[1:]
        if target == "-":
            out.append(Redir(op + "-"))
            return
    out.extend((Redir(op), _word(target, subs)))


def _brace(cmd, j):
    """j is just after '${' -> (body, index after the matching '}')."""
    depth, k = 1, j
    while k < len(cmd):
        c = cmd[k]
        if c in "'\"`" or cmd.startswith("$(", k):
            raise ValueError("quotes or substitution inside ${..}")  # shortcut: rare in agent commands; fail closed near api
        if c == "\\":
            k += 2
            continue
        depth += (c == "{") - (c == "}")
        if depth == 0:
            return cmd[j:k], k + 1
        k += 1
    raise ValueError("unbalanced ${")


def _unclosed_heredocs(body):
    """A heredoc opened in a substitution must end inside it on its own delimiter line (not `$(cat <<E)` or
    `EOF)`): otherwise bash versions run the following lines as commands and the parser drops or keeps them as data."""
    for item in body:
        doc = getattr(item, "heredoc", None)
        if doc is not None and not getattr(doc, "closed", False):
            raise Unparsed("a heredoc that does not end inside its substitution")


def _arithmetic(text):
    """Quotes do not stop a substitution inside arithmetic (`(( '$(x)' ))` runs x), so any substitution there is
    refused. Unbalanced parentheses mean bash reads `((` as two subshells, which run commands. Two words side by
    side (`gh repo`, `x --flag`) are not arithmetic."""
    if re.search(r"[A-Za-z_]\w*\s+(?:[A-Za-z_]|--?[A-Za-z])", text):
        raise Unparsed("a command inside arithmetic")
    depth = 0
    for c in text:
        depth += (c == "(") - (c == ")")
        if depth < 0:
            break
    if depth or "$(" in text or "`" in text:
        raise Unparsed("a substitution or subshell inside arithmetic")


def _word(raw, subs):
    """Quote removal on one word the parser delimited. Substitutions inside it are parsed by the parser too."""
    parable = _parser_module()
    buf, n, dyn, split = [], len(raw), False, False

    def add(text, d=False, s=False):
        nonlocal dyn, split
        buf.append(text)
        dyn, split = dyn or d, split or s

    def expansion(i, method, s):
        """Hand the substitution at raw[i] to the parser -> index after it, or None if it is not one."""
        parser = parable.Parser(raw, False, False)
        parser.pos = i
        node, text = getattr(parser, method)()
        if node is None:
            return None
        if method != "_parse_backtick_substitution" and raw.startswith("$((", i):
            if raw[parser.pos - 2:parser.pos] != "))":
                raise Unparsed("`$((` that does not end in `))`")
            _arithmetic(raw[i + 3:parser.pos - 2])  # the source, not the parser's re-print
        else:
            body = []
            _emit(node.command, body, subs)
            subs.append(body)
            _unclosed_heredocs(body)
        add("`..`" if method == "_parse_backtick_substitution" else "$(..)", True, s)
        return parser.pos

    def dollar(i, quoted):
        e = raw[i + 1]
        if e == "(":
            end = expansion(i, "_parse_arithmetic_expansion", not quoted) if raw.startswith("((", i + 1) else None
            end = end or expansion(i, "_parse_command_substitution", not quoted)
            if end is None:
                raise Unparsed("unbalanced $(")  # the parser took the line, this scan cannot
            return end
        if e == "{":
            body, k = _brace(raw, i + 2)
            add("${" + body + "}", True, not quoted or "@" in body)
            return k
        add("$", True, not quoted or e == "@")  # the name that follows stays in the text as literal chars
        return i + 1

    def required(i, method, s, what):
        end = expansion(i, method, s)
        if end is None:
            raise Unparsed(f"unbalanced {what}")
        return end

    i = 0
    while i < n:
        c = raw[i]
        nxt = raw[i + 1] if i + 1 < n else ""
        if c == "\\":
            if nxt != "\n":  # a continuation is removed
                add(nxt or c)
            i += 2
        elif c == "'":
            j = raw.find("'", i + 1)
            if j < 0:
                raise Unparsed("unbalanced '")
            add(raw[i + 1:j])
            i = j + 1
        elif c == "$" and nxt == "'":  # ANSI-C quoting: escapes make the value unknowable here
            j = i + 2
            while j < n and raw[j] != "'":
                j += 2 if raw[j] == "\\" else 1
            if j >= n:
                raise Unparsed("unbalanced $'")
            add(raw[i + 2:j], True)
            i = j + 1
        elif c == '"' or (c == "$" and nxt == '"'):
            j = i + (2 if c == "$" else 1)
            add("", c == "$")  # $"..": locale translation, so run-time
            while True:
                if j >= n:
                    raise Unparsed('unbalanced "')
                d = raw[j]
                e = raw[j + 1] if j + 1 < n else ""
                if d == '"':
                    break
                if d == "\\" and e in '$`"\\\n':
                    if e != "\n":
                        add(e)
                    j += 2
                elif d == "`":
                    j = required(j, "_parse_backtick_substitution", False, "`")
                elif d == "$" and EXPANSION_START.match(e):
                    j = dollar(j, True)
                else:
                    add(d)
                    j += 1
            i = j + 1
        elif c == "`":
            i = required(i, "_parse_backtick_substitution", True, "`")
        elif c == "$" and EXPANSION_START.match(nxt):
            i = dollar(i, False)
        elif c in "<>" and nxt == "(":  # process substitution: a word (/dev/fd/N)
            i = required(i, "_parse_process_substitution", False, "<(")
        else:
            # brace expansion {a,b} makes several words; an unquoted glob character may match files, so the word the
            # program sees is unknowable here (GAWG-02). A glob is dynamic but not split, so .[].name still reads.
            add(c, c in "*?[", c == "{")
            i += 1
    w = Word("".join(buf))
    w.dynamic, w.split = dyn, split
    return w


def commands(items):
    """Split lexed items into commands at control operators."""
    out = [[]]
    for x in items:
        if isinstance(x, Op):
            out.append([])
        else:
            out[-1].append(x)
    return [c for c in out if c]


def words_of(command):
    """The command's argv: bash removes redirections and their targets before the program runs."""
    out, skip = [], False
    for x in command:
        if skip:
            skip = False
        elif isinstance(x, Redir):
            skip = x not in (">&-", "<&-")
        elif isinstance(x, Word):
            out.append(x)
    return out


def normalize(path):
    path = re.sub(r"^https?://[^/]+/", "", path)
    path = path.split("?", 1)[0].lstrip("/")
    # GitHub Enterprise serves REST under api/v3/ and GraphQL at api/graphql. A doubled slash is left for NON_CANONICAL.
    path = re.sub(r"(?i)^api/(?:v3/(?!/)|(?=graphql/?$))", "", path)
    return path.rstrip("/")


SHORT_VALUE = set("XfFHqtp")  # gh api shorthands that take a value
SHORT_BOOL = set("i")  # --include


def _part(w, text):
    """A piece of word w (an attached option value, a normalized path) keeps w's run-time flags."""
    p = Word(text)
    p.dynamic, p.split = w.dynamic, w.split
    return p


def parse_api(args):
    """args = the argv Words after `api` -> (method, path Word, [(body flag, value Word)], uncertain).
    Short options follow pflag: clusters (-iXPUT), attached values (-fname=x, -X=PUT). The method comes from the
    parsed -X/--method option only, so a body value reading `-X GET` is just a value (Codex round 6).
    Method "?" when a -X value is built at run time. uncertain: an unknown shorthand, a second positional, or a word
    the shell may split into more words (so the parse above may not be what gh sees)."""
    path, opts, unknown, i = None, [], False, 0
    while i < len(args):
        a = args[i]
        unknown = unknown or a.split
        if a.startswith("--") and len(a) > 2:
            flag, eq, val = a.partition("=")
            if flag in VALUE_FLAGS:
                if eq:
                    val = _part(a, val)
                else:
                    i += 1
                    val = args[i] if i < len(args) else Word("")
                    unknown = unknown or val.split
                opts.append((flag, val))
            # else a boolean long flag: --paginate, --silent, --include, ...
        elif a.startswith("-") and len(a) > 1:
            for k in range(1, len(a)):
                c = a[k]
                if c in SHORT_VALUE:
                    val = a[k + 1:]
                    if val.startswith("="):
                        val = val[1:]
                    if val:
                        val = _part(a, val)
                    else:
                        i += 1
                        val = args[i] if i < len(args) else Word("")
                        unknown = unknown or val.split
                    opts.append(("-" + c, val))
                    break
                if c not in SHORT_BOOL:
                    unknown = True
                    break
        elif path is None:
            path = a
        else:  # gh api takes one endpoint; a second positional means we misread the line
            unknown = True
        i += 1
    methods = [v for f, v in opts if f in ("-X", "--method")]
    body = [(f, v) for f, v in opts if f in BODY_FLAGS]
    if any(m.dynamic for m in methods):
        method = "?"
    else:
        method = (methods[-1] if methods else ("POST" if body else "GET")).upper()
    path = path if path is not None else Word("")
    return method, _part(path, normalize(path)), body, unknown



HOME = pwd.getpwuid(os.getuid()).pw_dir  # never $HOME: the hook's env must not choose the policy
# The user-owned installation file (outside any repository). It is the only way to turn the ruleset create on.
CONFIG_PATH = os.path.join(HOME, ".config", "gh-api-write-guard", "install.json")
CONFIG_KEYS = ("doppler_project", "doppler_config", "owner", "ask_repository", "authority_key")
NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
REPO_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*/[A-Za-z0-9][A-Za-z0-9._-]*$")
KEY_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]*$")
# Fixed system locations used only when the installation file sets no path; never resolved through PATH.
SYSTEM_GH = ("/opt/homebrew/bin/gh", "/usr/local/bin/gh", "/usr/bin/gh")
SYSTEM_AEC = ("/opt/homebrew/bin/aec", "/usr/local/bin/aec", "/usr/bin/aec", os.path.join(HOME, ".local", "bin", "aec"))
DEADLINE_S = 5.0  # whole-hook budget for the lookups and the authority check together
GATES = ("ask_complete", "poa_rules_hold")
HARD_DEADLINE_S = 7.0  # under the 10 s hook timeout: a timed-out hook allows the call, so refuse first
_started = time.monotonic()
_used_markers = set()

MAC_ACL_ENTRY = re.compile(r"^\s*\d+:\s+(.+?)\s+(allow|deny)\s+(\S+)\s*$")
POSIX_ACL_NAMED = re.compile(r"^(user|group):([^:]+):([r-][w-][x-])")
POSIX_ACL_OTHER = re.compile(r"^(default:|#|(user|group|mask|other)::)")
MAC_WRITE_PERMS = {"write", "append", "delete", "chown", "writeattr", "writeextattr", "writesecurity",
                   "add_file", "add_subdirectory", "delete_child"}


def _me():
    return pwd.getpwuid(os.getuid()).pw_name


def _remaining():
    return DEADLINE_S - (time.monotonic() - _started)


def _run(argv, env, capture):
    """Run argv in its own process group within the shared deadline -> (returncode, stdout bytes).
    Raises TimeoutExpired (after killing the whole group, so a grandchild cannot hold the hook) or OSError."""
    remaining = _remaining()
    if remaining <= 0:
        raise subprocess.TimeoutExpired(argv[0], 0)
    p = subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE if capture else subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL, cwd="/", env=env, start_new_session=True)
    try:
        out, _ = p.communicate(timeout=remaining)
    except subprocess.TimeoutExpired:
        os.killpg(p.pid, signal.SIGKILL)
        p.communicate()
        raise
    return p.returncode, out


# ---- the one trust check: gh, aec and the installation file all pass through it -----------------------------------

def _acl_lines(path):
    """The raw ACL entry lines of one path (macOS: `ls -lde` entries; Linux: `getfacl -p` lines).
    Raises OSError when they cannot be read: an unreadable ACL means the path is not trusted."""
    env = {"HOME": HOME, "PATH": "/usr/bin:/bin"}
    try:
        if sys.platform == "darwin":
            rc, out = _run(["/bin/ls", "-lde", path], env, True)
            if rc != 0:
                raise OSError("ls -lde failed")
            return out.decode("utf-8", "replace").splitlines()[1:]
        try:
            attrs = os.listxattr(path)
        except AttributeError as e:
            raise OSError("no way to read ACLs on this platform") from e
        if "system.posix_acl_access" not in attrs:
            return []
        getfacl = next((g for g in ("/usr/bin/getfacl", "/bin/getfacl") if os.path.isfile(g)), None)
        if getfacl is None:
            raise OSError("the path has an ACL and getfacl is not installed")
        rc, out = _run([getfacl, "-p", path], env, True)
        if rc != 0:
            raise OSError("getfacl failed")
        return out.decode("utf-8", "replace").splitlines()
    except subprocess.SubprocessError as e:
        raise OSError(f"ACL read failed: {type(e).__name__}") from e


def _write_grant(line):
    """True when one ACL entry line grants write to someone other than root or the current user."""
    line = line.strip()
    if not line:
        return False
    m = MAC_ACL_ENTRY.match(line)
    if m:
        who, kind, perms = m.groups()
        if kind != "allow" or who in (f"user:{_me()}", "user:root"):
            return False
        return bool(MAC_WRITE_PERMS & set(perms.split(",")))
    m = POSIX_ACL_NAMED.match(line)
    if m:
        kind, who, perms = m.groups()
        return "w" in perms and not (kind == "user" and who in (_me(), "root"))
    if POSIX_ACL_OTHER.match(line):
        return False
    raise OSError(f"unreadable ACL entry {line!r}")


def _trust_chain(path):
    """Every path whose owner or mode decides who can change what `path` resolves to: the path, each directory above
    it, and each symlink met on the way with the directories of its target, one hop at a time (GAWG-04)."""
    chain = []

    def add(p):
        while True:
            if p not in chain:
                chain.append(p)
            q = os.path.dirname(p)
            if q == p:
                return
            p = q

    add(path)
    cur, pending, hops = os.sep, [x for x in path.split(os.sep) if x], 0
    while pending:
        part = pending.pop(0)
        if part == ".":
            continue
        if part == "..":
            cur = os.path.dirname(cur)
            continue
        nxt = os.path.join(cur, part)
        if os.path.islink(nxt):
            hops += 1
            if hops > 40:
                raise OSError("too many symbolic links")
            add(nxt)
            target = os.readlink(nxt)
            if os.path.isabs(target):
                cur = os.sep
            pending = [x for x in target.split(os.sep) if x] + pending
            continue
        cur = nxt
        add(cur)
    return chain


def untrusted_reason(path):
    """None when path is an absolute, normalized path whose file and every directory above it (followed lexically
    and through symlinks) is owned by root or the current user, has no group/other write bit and no write-granting
    ACL entry. Otherwise the reason. Known limit: a process running as the same user can replace the hook itself."""
    if not os.path.isabs(path) or os.path.normpath(path) != path:
        return f"{path} is not an absolute, normalized path"
    try:
        chain = _trust_chain(path)
    except OSError as e:
        return f"{path} cannot be resolved ({type(e).__name__})"
    for p in chain:
        try:
            st = os.stat(p)
        except OSError as e:
            return f"{p} cannot be inspected ({type(e).__name__})"
        if st.st_uid not in (0, os.getuid()):
            return f"{p} is not owned by root or the current user"
        if st.st_mode & (stat.S_IWGRP | stat.S_IWOTH):
            return f"{p} is writable by group or others"
        try:
            if any(_write_grant(line) for line in _acl_lines(p)):
                return f"{p} has an ACL entry that grants write"
        except OSError as e:
            return f"{p} has an ACL that cannot be read ({e})"
    return None


PACKAGE_PREFIXES = ("/opt/homebrew", "/usr/local")  # their own .git is the package manager's


def _in_work_tree(path):
    """True when a directory above the resolved path holds .git (a repository file is not an installed binary)."""
    # The configured spelling and its resolved target are both checked, so a symlink inside a checkout that points
    # elsewhere is refused too (GAWG-09). A path under the working directory counts even without a .git marker.
    # Every hop of the symlink walk counts, not just the first spelling and the last target (GAWG-14).
    cwd = os.path.realpath(CWD)
    try:
        candidates = _trust_chain(os.path.abspath(path)) + [os.path.realpath(path)]
    except OSError:
        return True
    for p in candidates:
        for q in {p, os.path.realpath(p)}:
            if cwd != os.sep and (q == cwd or q.startswith(cwd + os.sep)):
                return True
            if q not in PACKAGE_PREFIXES and os.path.lexists(os.path.join(q, ".git")):
                return True
    return False


def resolve_binary(configured, system):
    """-> (path, None) or (None, reason). A path the installation file sets is the only candidate: no fallback."""
    reasons = []
    for c in ([configured] if configured else list(system)):
        if not (os.path.isfile(c) and os.access(c, os.X_OK)):
            reasons.append(f"{c} is not an executable file")
            continue
        if configured and _in_work_tree(c):
            reasons.append(f"{c} is inside a git working tree or the working directory; use an installed binary, not a repository file")
            continue
        why = untrusted_reason(c)
        if why is None:
            return c, None
        reasons.append(why)
    return None, "; ".join(reasons) or "none found"


def load_config():
    """-> (config dict, None) or (None, reason). Off by default: a missing, untrusted, unreadable or malformed
    installation file means no create the hook reads is allowed."""
    if not os.path.isfile(CONFIG_PATH):
        return None, f"no installation file at {CONFIG_PATH}; ruleset creation is off"
    why = untrusted_reason(CONFIG_PATH)
    if why:
        return None, f"installation file not trusted: {why}"
    try:
        with open(CONFIG_PATH) as f:
            cfg = json.load(f)
    except (OSError, ValueError) as e:
        return None, f"installation file unreadable ({type(e).__name__})"
    if not isinstance(cfg, dict):
        return None, "installation file is not a JSON object"
    checks = {"doppler_project": NAME_RE, "doppler_config": NAME_RE, "owner": NAME_RE,
              "ask_repository": REPO_RE, "authority_key": KEY_RE}
    for k in CONFIG_KEYS:
        v = cfg.get(k)
        if not isinstance(v, str) or not checks[k].match(v):
            return None, f"installation file value {k} is missing or malformed"
    for k in ("gh_path", "aec_path"):
        if k in cfg and not (isinstance(cfg[k], str) and os.path.isabs(cfg[k])):
            return None, f"installation file value {k} must be an absolute path"
    return cfg, None


# ---- the single allowed write: create one branch ruleset ----------------------------------------------------------

def _gh(gh, *args):
    rc, out = _run([gh, "api", *args], {"HOME": HOME, "PATH": "/usr/bin:/bin"}, True)
    if rc != 0:
        raise subprocess.CalledProcessError(rc, "gh api")
    return json.loads(out)


def ask_verified(url, cfg, gh, pair):
    """-> (ok, why). The `# ask: <URL>` marker is accepted only when this hook verifies it itself: the direct URL of
    an issue in the configured ask repository (never a comment URL), which is open, labelled `ask`, not a pull
    request, and holds the whole line `pair` naming the repository and payload file. Any lookup error answers no.
    Known limit: the lookup runs as the default gh login, so it cannot prove who wrote the ask; a token
    permission is the real control."""
    repo = cfg["ask_repository"]
    m = re.match(r"^https://github\.com/" + re.escape(repo) + r"/issues/(\d+)$", url)
    if not m:
        if "#issuecomment-" in url:
            return False, "the ask marker is a comment URL; cite the direct URL of the open ask issue"
        return False, f"the ask marker must be the direct URL of an issue in {repo}"
    try:
        issue = _gh(gh, f"repos/{repo}/issues/{m.group(1)}")
        if issue.get("state") != "open" or issue.get("pull_request") is not None:
            return False, "the ask is not an open issue"
        labels = {lb.get("name") for lb in issue.get("labels") or [] if isinstance(lb, dict)}
        if "ask" not in labels:
            return False, "the ask issue is not labelled ask"
        if pair not in [ln.strip() for ln in (issue.get("body") or "").splitlines()]:
            return False, f"the ask issue does not hold the line `{pair}`"
    except (OSError, subprocess.SubprocessError, ValueError, AttributeError, TypeError) as e:
        return False, f"ask lookup failed ({type(e).__name__})"
    return True, None


def authority_allows(aec, key):
    """-> (ok, why): `aec authority check <key> --actor $AEC_ACTOR` with both gates passed exits 0. A missing
    AEC_ACTOR, a timeout or any other error answers no."""
    actor = os.environ.get("AEC_ACTOR", "").strip()
    if not actor:
        return False, "AEC_ACTOR is not set in the hook's environment"
    argv = [aec, "authority", "check", key, "--actor", actor] + [x for g in GATES for x in ("--gate", g + "=pass")]
    try:
        rc = _run(argv, {"HOME": HOME, "PATH": "/usr/bin:/bin"}, False)[0]
    except (OSError, subprocess.SubprocessError) as e:
        return False, f"aec authority check failed ({type(e).__name__})"
    return (True, None) if rc == 0 else (False, f"aec authority check refused {key} for {actor}")


def payload_is_branch_ruleset(name):
    """The allowance is for branch rulesets: the --input file must parse and say "target": "branch"."""
    try:
        fd = os.open(os.path.join(CWD, os.path.expanduser(name)), os.O_RDONLY | os.O_NONBLOCK)  # a FIFO must not stall the hook
        try:
            if not stat.S_ISREG(os.fstat(fd).st_mode):
                return False, f"payload {name} is not a regular file"
            raw = os.read(fd, MAX_PAYLOAD + 1)
        finally:
            os.close(fd)
        if len(raw) > MAX_PAYLOAD:
            return False, f"payload {name} is larger than {MAX_PAYLOAD} bytes"
        data = json.loads(raw)
    except (OSError, ValueError, RecursionError, MemoryError) as e:  # shortcut: a ruleset is small; deep nesting fails closed
        return False, f"payload {name} unreadable ({type(e).__name__})"
    if isinstance(data, dict) and data.get("target") == "branch":
        return True, None
    return False, f"payload {name} does not say \"target\": \"branch\""


def _only_create_args(args):
    """True only for the literal shape `-X POST <endpoint> --input <file>` (after `api`), in that order (GAWG-02)."""
    return len(args) == 5 and args[0] == "-X" and args[1] == "POST" and not args[2].startswith("-") and args[3] == "--input"


def _create_refusal(words, i, method, path, body, uncertain, args, marker, depth, single):
    """None when this is the one allowed create, else the reason it is refused."""
    if method != "POST":
        return "an existing ruleset cannot be changed or removed by an agent"
    cfg, why = load_config()
    if cfg is None:
        return why
    if not (depth == 0 and single):
        return "a create is allowed only as the whole command, not nested or chained"
    if os.environ.get("GH_HOST"):  # the ask lookup clears it, the create would inherit it (GAWG-08)
        return "GH_HOST is set in the environment; the create would go to a different host than the ask lookup"
    wrapper = words[:i - 1]
    if any(ASSIGNMENT.match(w) for w in wrapper):
        return "environment assignments on the command line (AEC_ACTOR=, GH_HOST=, GH_TOKEN=) are not allowed"
    gh_word = words[i - 1] if i >= 1 else None
    if gh_word is None or gh_word.dynamic or gh_word not in ("gh", cfg.get("gh_path")):
        return "the command must run gh by name or by the installation's gh path"
    shape = ("doppler", "run", "--only-secrets", "GH_TOKEN", "-p", cfg["doppler_project"], "-c", cfg["doppler_config"], "--")
    if tuple(wrapper) != shape or any(w.dynamic or w.split for w in wrapper):
        return ("wrap the call exactly as `doppler run --only-secrets GH_TOKEN -p <project> -c <config> -- gh api ...` "
                "with the installation's project and config")
    if uncertain or any(w.dynamic for w in args):
        return "the arguments cannot be inspected (run-time expansion or unparsed words)"
    flags = [f for f, _ in body]
    if any(f in ("-f", "--raw-field", "-F", "--field") for f in flags):
        return "field flags (-f, -F) are not allowed; send the payload with --input <file> only"
    if flags != ["--input"] or body[0][1] in ("", "-"):
        return "the payload must be --input <file>, not stdin or an empty name"
    if any(a == "--hostname" or a.startswith("--hostname=") for a in args):
        return "--hostname redirects the call to another host"
    if not _only_create_args(args):
        return "only -X POST, the endpoint and --input <file> are allowed"
    m = RULESET_COLLECTION.match(path)
    if m is None or m.group(1) != cfg["owner"]:
        return f"the repository owner must be {cfg['owner']}"
    if not NAME_RE.match(m.group(2)):  # {repo}, :repo and other gh placeholders expand to a repository the ask never names (GAWG-15)
        return "the repository must be a literal name, not a placeholder"
    name = str(body[0][1])
    if not marker:
        return "the command line must end with `# ask: <direct URL of the open ask issue>`"
    gh, why = resolve_binary(cfg.get("gh_path"), SYSTEM_GH)
    if gh is None:
        return f"gh is not trusted: {why}"
    pair = f"ruleset: {m.group(1)}/{m.group(2)} {os.path.basename(name)}"
    ok, why = ask_verified(str(marker), cfg, gh, pair)
    if not ok:
        return why
    ok, why = payload_is_branch_ruleset(name)  # only after the ask is verified: nothing is opened for an unasked create
    if not ok:
        return why
    aec, why = resolve_binary(cfg.get("aec_path"), SYSTEM_AEC)
    if aec is None:
        return f"aec is not trusted: {why}"
    ok, why = authority_allows(aec, cfg["authority_key"])
    return None if ok else why


_asked = {}


def create_refusal(words, i, method, path, body, uncertain, args, marker, depth, single):
    """_create_refusal, once per call: the 1.1.0 floor reads the same create, and the ask and authority checks
    must run once. Its authority code is the same as 1.1.0's."""
    def seen(ws):
        return [(str(w), getattr(w, "dynamic", False), getattr(w, "split", False)) for w in ws]

    key = repr((seen(words), i, method, path, [(f, str(v)) for f, v in body], uncertain, seen(args), str(marker),
                depth, single))
    if key not in _asked:
        _asked[key] = _create_refusal(words, i, method, path, body, uncertain, args, marker, depth, single)
    return _asked[key]


# ---- the guard -----------------------------------------------------------------------------------------------------

def _flat(s):
    # Admission checks see what bash sees: `\`-newline joined and quotes removed.
    return re.sub(r"[\"'\\]", "", s.replace("\\\n", ""))


def _only_readers(cmds, subs, cmd):
    """True only when the whole line is plain static reader commands: no substitution, grouping, function definition,
    heredoc or here-string, and every command is a reader spelled exactly. Anything mixed keeps the strict check on the
    whole flattened text, so a redefined reader name or a quoted indirect word can never ride on the exemption."""
    # `&` covers `|&` (implicit 2>&1) and background stdin redirects; a continuation can hide either (rounds 6-7)
    # newlines, globs, history and variable expansion all leave the lexer's static view (round 8). `~/` alone is
    # kept: it is plain $HOME (the very case this fix exists for, `grep -n xargs ~/.claude/hooks/...`), while
    # `~user`, `~+` and `~-` are refused. A HOME inherited from the environment is the accepted environment case.
    # `||` is a conditional list the lexer reads as two pipes (round 9)
    # an empty segment (`| |`, `; ;`, a leading or trailing separator) is a syntax error bash rejects but commands() drops
    if subs or re.search(r"[<>#(){}`\r\n&*?\[\]$!]|~(?!/)|\\\n|\|\||;;|[|;]\s*[|;]|^\s*[|;]|[|;]\s*$", cmd):  # a CR stays in bash's command name but the lexer drops it (round 4 P2)  # redirects and comments carry text that is not reader argv (Codex round 3 P2)
        return False
    return bool(cmds) and all(
        (ws := words_of(c)) and not any(w.dynamic for w in ws) and str(ws[0]) in READ_ONLY_EXES for c in cmds)


def violations(cmd, depth=0, defined=False, env=None):
    if depth == 0:
        _capped.clear()
        _asked.clear()
    try:
        found = _violations(cmd, depth, defined, env)
    except Exception:  # 1.1.0 may still refuse a line this version crashes on
        found = _floor(cmd) if depth == 0 else []
        if not found:
            raise
    if depth == 0 and _capped and GH_HINT.search(cmd):
        found.append("this line's variables are too many or too long to expand in full; write the literal command")
    if depth == 0 and not found:
        found = _floor(cmd)
    return found


_v110 = None


def _floor_module():
    global _v110
    if _v110 is None:
        _v110 = _load("gh_guard_v110", "gh_api_write_guard_v110.py")
    return _v110


def _floor(cmd):
    """What 1.1.0 refuses stays refused. Its lexer and Parable misread different lines, and every attempt to
    match one to the other left shapes that newly passed, so 1.1.0 (byte for byte, beside this file) also judges."""
    _floor_module()
    _v110.CWD = CWD
    _v110.create_refusal = create_refusal
    _v110._used_markers, _v110._started = set(), _started  # one line, one time budget
    return _v110.violations(cmd)


def _violations(cmd, depth, defined, env):
    if depth > 5:
        return ["shell nesting too deep to inspect"]
    flat = _flat(cmd)
    near = re.search(r"\bapi\b", flat) and PROTECTED_HINT.search(flat)
    if near and HEREDOC.search(cmd.replace("\\\n", "")):  # `<\`-newline`<` is still << (Codex round 10 P1)
        # DESIGN RESET option (a): heredoc bodies, delimiters and their expansion rules kept diverging from bash,
        # so a heredoc anywhere near a protected gh api path fails closed instead of being parsed.
        return ["a heredoc near a gh api call on a protected path cannot be inspected; "
                "write the body to a file and run the literal command"]
    try:
        items, subs = lex(cmd)
    except ValueError as e:  # bash can run some of these (`D=${1:-$(pwd)}`), so refuse the protected shapes
        # a curl/wget aimed at a repository or GraphQL URL is protected too (GAWG-07)
        client = re.search(r"\b(curl|wget)\b", flat) and re.search(r"repos/|graphql|rulesets", flat)
        # a line the parser rejects is never judged, so any `gh api` on it counts as near
        if near or client or (isinstance(e, Unparsed) and re.search(r"\bapi\b", flat)):
            return [f"a gh api or curl/wget call near a protected path cannot be parsed ({e}); run the literal command alone"]
        # an alias definition or repo edit on an unparsable line would otherwise run unjudged
        # No `gh` requirement: the program name can be computed (`$g alias set`).
        if re.search(r"\balias\b|\brepo\s+edit\b", flat):
            return [f"a line with alias or repo edit cannot be parsed ({e}); run the literal command alone"]
        return []
    cmds = commands(items)
    all_cmds = cmds + [c for body in subs for c in commands(body)]
    # a line that defines a function can redefine gh, so gh's arguments are no longer known to be data
    defines = defined or any(isinstance(a, Op) and isinstance(b, Op) and a == "(" and b == ")"
                             for a, b in zip(items, items[1:])) \
        or any(words_of(c)[:1] == ["function"] for c in all_cmds)
    env = _assigned(all_cmds, env or {})
    # Only the submitted line can earn the exemption: a nested body is judged without the context (an earlier
    # function definition, say) that could change what its words run, so it stays strict (round 5 P1).
    readers_only = depth == 0 and _only_readers(cmds, subs, cmd)
    if re.search(r"\bapi\b", flat) and INDIRECT_ALWAYS.search(flat) and not readers_only:
        return ["gh api fed by xargs/eval/exec/source cannot be inspected"]
    single = len(cmds) == 1 and not subs  # allowance: the gh api call is the whole line
    found = []
    for c in cmds:
        found += check_command(c, depth, single, readers_only, defines, env)
    for body in subs:  # a substitution runs too; its output only ever reaches the line as a dynamic word
        for c in commands(body):
            found += check_command(c, depth + 1, False, defines=defines, env=env)
    return found


# A short cluster may carry the option and its value (-d<value>, -sSd, -Fname=x), so any -d/-F/-T letter counts (GAWG-01).
CURL_WRITE_FLAGS = re.compile(r"^(?:-[^-\s]*[dFT]|(?:--data(?:-\w+)?|--json|--form|--expand-(?:data|data-\w+|json|form)|--form-string|--form-escape|--upload-file|--post-data|--post-file|--body-data|--body-file)(?:=|$))")
CLIENT_REPO_URL = re.compile(r"(?i)(?:^|/)(repos/[^/\s?#]+/[^/\s?#]+|repositories/[^/\s?#]+|graphql)/?(?:[;?#].*)?$")
# Protected paths on any host (a GitHub Enterprise host has its own name), plus any URL aimed at a GitHub host.
CLIENT_PROTECTED_TEXT = re.compile(r"(?i)rulesets|/branches/\S+/protection|/repos/[^/\s]+/[^/\s]+/environments/")
CLIENT_HOST_RUN = re.compile(r"[\w.-]*")
CLIENT_AFTER_HOST = re.compile(r"(?::\d*)?(?:[/?#]|$)")


def _client_github_url(w):
    """GAWG-61: a word whose host (at the start, or after :// or @ in its first token) names github. Linear: each candidate
    scans one host run, and the runs cannot overlap because :// and @ are not host characters."""
    s = str(w).lstrip()
    token = s.split(None, 1)[0] if s else ""
    starts = {0}
    for sep in ("://", "@"):
        i = token.find(sep)
        while i != -1:
            starts.add(i + len(sep))
            i = token.find(sep, i + 1)
    for st in starts:
        run = CLIENT_HOST_RUN.match(s, st).group()
        if re.search("github", run, re.I) and CLIENT_AFTER_HOST.match(s, st + len(run)):
            return True
    return False
# GNU getopt_long accepts a unique prefix of a long option, so --meth=DELETE and --js count as a method or body option.
CLIENT_WRITE_LONGS = ("request", "expand-request", "expand-data", "expand-json", "expand-form", "method", "data", "json", "form", "form-string", "upload-file", "post-data", "post-file",
                      "body-data", "body-file")


def _client_url_unreadable(w):
    """A URL whose host is computed at run time or globbed cannot be judged (GAWG-19, GAWG-20)."""
    u = _url_operand(w)
    m = CLIENT_URL_SCHEME.match(u)
    if m:
        auth = u[m.end():].partition("/")[0]
        if re.fullmatch(r"(?:[^@]*@)?\[[0-9A-Fa-f:.]+\](?::\d*)?", auth):  # an IPv6 literal is readable (GAWG-35)
            return False
        return auth == "" or re.search(r"[\[\]{}$`%]", auth) is not None
    # a scheme-less dotted host/path word counts too, since curl and wget guess the scheme
    head, slash, tail = u.partition("/")
    if not slash or not head or re.search(r"\s", head):
        return False
    hostport = head.rpartition("@")[2]  # the host is what follows the last @, however the userinfo looks (GAWG-55)
    if ("@" not in head and head[0] in "=-") or re.search(r"[\[\]{}$`%]", hostport) is None or CLIENT_BRACKET_HOST.fullmatch(hostport):
        return False
    # a dotless computed or escaped host is unreadable too when the path is API-shaped, read after decoding (GAWG-54, GAWG-56)
    return "." in hostport[1:] or _api_shaped("/" + tail) or _api_shaped("/" + _decoded(tail))


def _decoded(s):
    """Percent-decoded twice, so %2561pi cannot hide an API segment from the shape tests (GAWG-56)."""
    return unquote(unquote(s))


def _api_shaped(p):
    return re.match(r"(?i)/(?:api|repos|orgs|organizations|enterprises|repositories)/", p) is not None or re.search(r"(?i)/branches/|graphql", p) is not None


CLIENT_URL_SCHEME = re.compile(r"[A-Za-z][\w+.-]*://")
CLIENT_HOST = re.compile(r"[\w$`][^\s=@]*")
CLIENT_BRACKET_HOST = re.compile(r"\[[0-9A-Fa-f:.]+(?:%\w+)?\](?::\d*)?")


def _client_url_parts(w):
    """GAWG-46: the one place a word becomes (authority, path, strong, fileish), or None when it is not a URL.
    fileish: the word looks like @file or name=@dir, so it is no repository URL unless its path starts /api/. Every URL check
    (odd path, repository URL) reads it, so no check can skip a form the others accept. All string splits, no
    backtracking (GAWG-49). strong: the word is certainly a URL (a scheme, a dotted or bracketed host, a port or real
    userinfo); a bare dotless word/path may be a file operand and is judged only when its path is API-shaped.
    A scheme-less word with empty userinfo or one holding = needs a dotted host: @file and name=@dir are not URLs (GAWG-42)."""
    u = _url_operand(w)
    m = CLIENT_URL_SCHEME.match(u)
    auth, slash, path = (u[m.end():] if m else u).partition("/")
    if not slash:
        return None
    path = slash + path
    if m:
        return auth, path, True, False
    ui, at, hostport = auth.rpartition("@")
    if CLIENT_BRACKET_HOST.fullmatch(hostport):
        return auth, path, True, False
    host, colon, port = hostport.rpartition(":")
    has_port = bool(colon) and (port.isdigit() or port == "")
    if not has_port:
        host = hostport
    if ":" in host:  # header text such as X-Url:https://a.com is not a host
        return None
    if re.search(r"[%{}\[\]$`]", host):  # a computed, globbed or escaped host cannot be read, so it counts as a URL (GAWG-55)
        return auth, path, True, False
    if not CLIENT_HOST.fullmatch(host):
        return None
    dotted = "." in host
    if at and (ui == "" or "=" in ui) and not dotted:
        # @file or name=@dir: usually a file operand, so not a repository URL unless the path starts /api/ (GAWG-51); still
        # judged by the odd-path check when API-shaped (GAWG-52)
        return auth, path, False, re.match(r"(?i)/api/", path) is None
    return auth, path, dotted or has_port or bool(at and ui != "" and "=" not in ui), False


def _url_operand(w):
    """The URL a word carries: --url=<u> and --expand-url=<u> hold it after the equals sign (GAWG-29)."""
    u = re.sub(r"^--(?:expand-)?url=", "", str(w).strip().strip("'\""))
    return u.strip().strip("'\"").strip()  # the value of --url= may itself carry spaces or quotes (GAWG-43)


def _client_url_odd(w):
    """GAWG-25/26/27/28/29: a URL word whose path could be rewritten before it is sent (percent escapes, dot segments, a
    doubled slash, globbing, a curl {{variable}}) or whose host is not plain ASCII is refused on a write, as the gh side
    does for NON_CANONICAL. A query string never changes the resource, so only the path is judged (GAWG-31)."""
    if "{{" in w or w in ("--request-target",) or w.startswith("--request-target="):
        return True
    u = _url_operand(w)
    parts = _client_url_parts(w)
    if parts is None:
        return False
    host, path, strong, _ = parts
    path = re.split(r"[?#]", path, maxsplit=1)[0]
    path = re.sub(r"%20|\$\{\w+\}", lambda t: "$" if t.group(0)[0] == "$" else " ", path)  # ${NAME} is $NAME; %20 is a space (GAWG-35)
    # GAWG-33: a computed path segment on a host that does not name github hides an API path (a webhook token stays open).
    decoded = _decoded(path)  # shapes are read after decoding, so %61pi/%72epos count (GAWG-56)
    api_shaped = _api_shaped(path) or _api_shaped(decoded)
    # a dotless bare word may be a file path, so it is judged only when it shows an API shape once decoded (GAWG-46, 48, 53, 58)
    if not strong and not (api_shaped or re.search(r"(?i)/(?:repos|orgs|organizations|enterprises|repositories)/", decoded)):
        return False
    return (not host.isascii() or re.search(r"[%\[\]{}]|//", path) is not None
            or re.search(r"(?:^|/)\.\.?(?:/|$)", path) is not None
            or (re.search(r"[$`]", path) is not None and (api_shaped or _computed_outside_last_segment(path))))


def _computed_outside_last_segment(path):
    """GAWG-38: a computed value may be the last path segment (a webhook token); anywhere else it can carry repos/o/r.
    Deliberate over-refusal (GAWG-41): /items/$ID/comments on a local API is refused too, because the hook cannot tell the
    two apart. Known limit: a computed last segment can still expand to ../repos/o/r/..., reachable only on a GitHub
    Enterprise host with a literal prefix."""
    segs = path.strip("/").split("/")
    return len(segs) < 2 or any(re.search(r"[$`]", s) for s in segs[:-1])


def _client_repo_url(w):
    """CLIENT_REPO_URL judges URL operands only, not a file path, header or body text (GAWG-34).
    A computed host ($BASE/repos/o/r) is a URL here (GAWG-45); a file operand shaped like repos/o/r is refused too (GAWG-48)."""
    parts = _client_url_parts(w)
    return parts is not None and not parts[3] and CLIENT_REPO_URL.search(_url_operand(w)) is not None


def client_write_refusals(words):
    """A direct curl or wget write is refused when it targets a ruleset path (any method, POST included), sets the
    default branch or sends a body the hook cannot read to a repository URL, or sends a ruleset/branch-protection/
    environment mutation or an opaque body to GraphQL. Reads and writes elsewhere stay open.
    Known limit: a script, a config file (curl -K) or any other client is not parsed; credential permissions are the boundary."""
    if not any(not w.dynamic and os.path.basename(w) in ("curl", "wget") for w in words):
        return []
    text = " ".join(words)
    # Every transfer counts (--next starts another), and -X may sit in a cluster (-sSX DELETE, -sSXDELETE) (GAWG-06).
    methods = []
    for k, w in enumerate(words):
        m = re.match(r"^(?:--request=|--method=|--expand-request=)(.+)$", w) or re.match(r"^-[^-\s]*X(.+)$", w)
        if m:
            methods.append((str(m.group(1)), w.dynamic))
        elif (w in ("--request", "--method", "--expand-request") or re.match(r"^-[^-\s]*X$", w)) and k + 1 < len(words):
            methods.append((str(words[k + 1]), words[k + 1].dynamic))
    has_body = any(CURL_WRITE_FLAGS.match(w) for w in words) or any(
        w.startswith("--") and len(w) > 3 and any(l.startswith(w[2:].split("=", 1)[0]) for l in CLIENT_WRITE_LONGS)
        for w in words)  # abbreviated long options count as writes (conservative)
    # GAWG-19/20/21: a write is judged by where it goes. A GitHub host, a protected path or a host that cannot be read
    # is refused; a write to an unrelated literal host stays open.
    ruleset = (CLIENT_PROTECTED_TEXT.search(text) is not None
               or any(_client_github_url(w) or _client_url_unreadable(w) or _client_url_odd(w) for w in words)
               or any(w in ("--variable", "--expand-url") or w.startswith(("--variable=", "--expand-url=")) for w in words))
    if any(dyn for _, dyn in methods):
        if ruleset or any(_client_repo_url(w) for w in words):
            return ["a curl/wget method computed at run time near a repository or GraphQL URL cannot be inspected; "
                    "run the literal command"]
        return []
    write = has_body or any(v.upper() not in ("GET", "HEAD") for v, _ in methods)
    if not write:
        return []
    if ruleset:
        return ["curl/wget write to a GitHub host, a ruleset, branch protection, an environment, or a URL whose host cannot be read (use gh api, where the body is inspected)"]
    # DESIGN RESET option (a), review round 3: three rounds kept finding body, method and transfer-splitting gaps in
    # the curl/wget parser. Nothing is classified per transfer or per body any more: a curl/wget write with a repository
    # root or GraphQL URL anywhere in the command is refused outright (GAWG-11, GAWG-12).
    if any(_client_repo_url(w) for w in words):
        return ["curl/wget write to a repository or GraphQL URL (use gh api, where the body is inspected)"]
    if re.search(r"default[_-]branch", text) and any(w.dynamic for w in words):
        return ["curl/wget write that sets default_branch to a URL built at run time"]
    return []


def _may_be_gh(w):
    """gh by name, or a program name computed at run time, which could be gh."""
    return w.dynamic or os.path.basename(w) == "gh"


def repo_edit_default_branch(words):
    """`gh repo edit ... --default-branch` anywhere in the words (gh by name or computed, never through a wrapper's data)."""
    for k, w in enumerate(words):
        sub = words[k + 1:k + 3]
        if _may_be_gh(w) and len(sub) == 2 and all(a.dynamic or a == b for a, b in zip(sub, ("repo", "edit"))):
            if any(a == "--default-branch" or a.startswith("--default-branch=") for a in words[k + 3:]):
                return True
    return False


REPO_EDIT_TEXT_FLAGS = ("--description", "-d", "--homepage", "-h", "--visibility", "--add-topic", "--remove-topic")


def repo_edit_computed(words):
    """A `gh repo edit` argument computed at run time could be --default-branch; only the quoted value of a text flag
    is known to stay a value."""
    for k, w in enumerate(words):
        if _may_be_gh(w) and words[k + 1:k + 3] == ["repo", "edit"]:
            rest = words[k + 3:]
            if any(a.dynamic and (a.split or j == 0 or rest[j - 1] not in REPO_EDIT_TEXT_FLAGS)
                   and not (re.match(r"--[a-z-]+=", a) and not a.split) for j, a in enumerate(rest)):
                return True
    return False


def shell_text(words, env):
    """The text a quoted variable hands to `eval` or `sh -c`, with the line's assignments filled in."""
    for k, w in enumerate(words):
        if w == "eval":
            text = words[k + 1:]
        elif os.path.basename(w) in ("sh", "bash", "zsh", "dash", "ksh"):
            j = next((j for j in range(k + 1, len(words)) if re.fullmatch(r"-[a-z]*c[a-z]*", words[j])), None)
            text = [] if j is None else [a for a in words[j + 1:] if a != "--"][:1]
        else:
            continue
        if any(a.dynamic for a in text):
            return _fill(" ".join(text), env)
    return []


def alias_refusal(words):
    """gh stores an alias and runs it later under a name the guard never sees, so what it can expand to is judged here:
    no import, no shell form, and nothing that is or can be completed into an api call or a repo edit."""
    for k, w in enumerate(words):
        group, verb = words[k + 1:k + 2], words[k + 2:k + 3]
        if not _may_be_gh(w) or not group or not (group[0] == "alias" or group[0].dynamic):
            continue
        if group[0].dynamic:  # `gh "$a" set`; with both words computed, only a `set` that names api or repo
            if verb != ["set"] or w.dynamic and not {"api", "repo"} & set(" ".join(words[k + 3:]).split()):
                continue
        if verb and verb[0].dynamic:
            return "a gh alias command built at run time cannot be inspected"
        if verb == ["import"]:
            return "gh alias import (the imported aliases cannot be inspected)"
        if verb != ["set"]:
            continue
        rest = words[k + 3:]
        pos = [a for a in rest if a not in ("-s", "--shell", "--clobber", "--")]
        if len(pos) != 2 or any(a.dynamic for a in rest) or pos[1] == "-":
            return "a gh alias whose expansion cannot be read"
        body = _flat(pos[1]).split()
        if "-s" in rest or "--shell" in rest or (body and body[0].startswith("!")):
            return "a shell gh alias (run the command directly)"
        if "api" in body or "alias" in body or "$" in pos[1] \
                or ("repo" in body and (body[-1] == "repo" or "edit" in body)):
            return "a gh alias that can expand to an api call or a repo edit (run the command directly)"
    return None


VARIABLE = re.compile(r"\$(?:\{([A-Za-z_]\w*)\}|([A-Za-z_]\w*))")
MAX_READINGS = 64
# `g+=$g` doubles a value each time: unbounded, the hook would outlast its timeout, and a timed-out hook allows
MAX_VALUE = 65536
_capped = []  # non-empty once a cap has dropped part of a value: what was dropped was never judged


def _cap(items, limit):
    if len(items) > limit:
        _capped.append(limit)
    return items[:limit]


def _assigned(cmds, env):
    """env plus every literal NAME=value (or NAME+=value) on the line: name -> the values it may hold."""
    env = {k: list(v) for k, v in env.items()}
    for c in cmds:
        for w in words_of(c):
            m = re.match(r"(?s)^([A-Za-z_]\w*)(\+?)=(.*)$", w)
            if not m:
                continue
            name, append, value = m.groups()
            values = _fill(value, env) or [value]
            if append:
                values = [_cap(old + new, MAX_VALUE) for old in env.get(name, [""]) for new in values]
            env[name] = _cap(list(dict.fromkeys(env.get(name, []) + values)), MAX_READINGS)
    return env


def _fill(text, env):
    """Every way to fill the variables of text from env; [] when one of them is not set on the line."""
    parts = VARIABLE.split(text)
    out = [parts[0]]
    for k in range(1, len(parts), 3):
        values = env.get(parts[k] or parts[k + 1], [])
        out = _cap([_cap(head + v + parts[k + 2], MAX_VALUE) for head in out for v in values], MAX_READINGS)
    return out


def readings(words, env):
    """words as written, then as bash would split them after expanding the unquoted variables set on the line."""
    out = [[]]
    for w in words:
        filled = _fill(str(w), env) if w.dynamic and w.split else []
        options = [[Word(p) for p in f.split()] for f in filled if "$" not in f] or [[w]]
        out = _cap([head + o for head in out for o in options], MAX_READINGS)
    return [words] + [r for r in out if r != words]


def repo_root_refusal(method, body):
    """A repository write (PATCH, or an unknown method) is refused when it sets default_branch or its body cannot be read."""
    if method in READ_METHODS or method == "DELETE":
        return None
    for f, v in body:
        if f == "--input":
            return "a repository write whose body comes from a file or stdin cannot be inspected"
        if f in ("-F", "--field") and "=@" in v:
            return "a repository write whose field reads a file cannot be inspected"
        if f in ("-f", "--raw-field", "-F", "--field"):
            if "=" not in v:
                return "a repository write with a field that has no value cannot be inspected"
            if v.startswith("default_branch"):
                return "setting the default branch"
        if v.dynamic and f in BODY_FLAGS:
            return "a repository write with a body built at run time cannot be inspected"
    return None


def check_command(command, depth, single, readers_only=False, defines=False, env=None):
    words = words_of(command)
    if not words:
        return []
    marker = command[-1] if isinstance(command[-1], Mark) else None
    if marker in _used_markers:  # one marker covers one command
        marker = None
    elif marker:
        _used_markers.add(marker)
    found = []
    text = " ".join(words)
    # When the command itself is gh (after NAME= assignments), its arguments are data (--body, --title, -f ...):
    # gh never runs them as shell. Any wrapper (env, doppler, sudo) keeps the recursion.
    head = next((k for k, w in enumerate(words) if not ASSIGNMENT.match(w)), len(words))
    is_gh = not defines and head < len(words) and not words[head].dynamic and words[head] in BARE_GH
    found += client_write_refusals(words)
    read = readings(words, env or {})
    alias = next(filter(None, map(alias_refusal, read)), None)
    if alias:
        found.append(alias)
    if any(map(repo_edit_default_branch, read)):
        found.append("gh repo edit --default-branch (the default branch is an administrator's to change)")
    elif repo_edit_computed(words):
        found.append("a gh repo edit argument built at run time could be --default-branch; write the literal command")
    for t in shell_text(words, env or {}):
        found += violations(t, depth + 1, defines, env)
    # A plain reader (grep, cat, ...) never runs its arguments either; a quoted pattern naming `api` is data.
    is_reader = readers_only and head < len(words) and not words[head].dynamic and str(words[head]) in READ_ONLY_EXES
    for w in ([] if is_gh else words):  # nested shell body, e.g. sh -c '...' or doppler run -- bash -c '...'
        # a verified reader skips only the bare `api` trigger; curl/wget and `repo edit` words still recurse (round 4 P2)
        if (("api" in _flat(w) and not is_reader) or re.search(r"\b(curl|wget)\b|\brepo\s+edit\b", w)
                or re.search(r"\b(curl|wget)\b|\brepo\s+edit\b|\balias\s+(set|import)\b", _flat(w))) and re.search(r"\s", w):
            if POSITIONAL.search(w) and PROTECTED_HINT.search(text):  # bash -c 'gh api "$@"' _ <protected args>
                found.append("a nested shell reading its arguments near a protected path cannot be inspected")
            found += violations(w, depth + 1, defines, env)
    i = next((k for k, w in enumerate(words) if w == "api" and not w.dynamic), None)
    if i is None:
        head = next((w for w in words if not ASSIGNMENT.match(w)), None)
        after_gh = any(not w.dynamic and os.path.basename(w) == "gh" and k + 1 < len(words) and words[k + 1].dynamic
                       for k, w in enumerate(words))
        if GH_HINT.search(text) and ((head is not None and head.dynamic) or after_gh):
            found.append("a gh command built at run time cannot be inspected; run the literal command")
        return found
    args = words[i + 1:]
    method, path, body, uncertain = parse_api(args)
    # a repository write with an argument that cannot be read could carry `default_branch` (GAWG-13)
    if uncertain and (PROTECTED_HINT.search(text) or (method not in READ_METHODS and REPO_ROOT.match(path))):
        return found + ["unquoted expansions or unparsed arguments in a gh api call near a protected path; "
                        "quote them (\"$var\") or run the literal command"]
    if method in READ_METHODS:
        return found
    if path.dynamic or NON_CANONICAL.search(path):
        return found + [f"{method} {path}: a write endpoint must be literal and canonical"]
    if REPO_BY_ID.match(path):
        return found + [f"{method} {path}: a write by repository ID cannot be matched to a protected path; use repos/<owner>/<repo>"]
    if RULESET_COLLECTION.match(path) and method in ("POST", "?"):
        if any(isinstance(x, Redir) for x in command):
            return found + [f"{method} {path} (a repository ruleset): redirections are not allowed on a create"]
        why = create_refusal(words, i, method, path, body, uncertain, args, marker, depth, single)
        return found if why is None else found + [f"{method} {path} (a repository ruleset): {why}"]
    if REPO_ROOT.match(path):
        why = repo_root_refusal(method, body)
        return found + ([f"{method} {path}: {why}"] if why else [])
    if path.lower() == "graphql":
        queries = [v for f, v in body if f != "--input" and v.startswith("query=")]
        # a field whose name is computed at run time could be `query` (GAWG-01)
        if any(f == "--input" or (f in ("-F", "--field") and "=@" in v) for f, v in body) \
                or any(q.dynamic for q in queries) \
                or any(v.dynamic and not re.match(r"^[A-Za-z_]\w*=", v) for f, v in body if f != "--input"):
            found.append("graphql query from a file, stdin or a variable cannot be inspected")
        elif any(GRAPHQL_PROTECTED.search(q) for q in queries):
            found.append(f"{method} graphql mutation on branch protection/rulesets/environments")
        return found
    if method in ("PUT", "DELETE") and ENV_SECRET.match(path):
        return found
    for rx, what in PROTECTED:
        if rx.match(path):
            return found + [f"{method} {path} ({what})"]
    return found


class _TooSlow(BaseException):
    """Not an Exception, so nothing in the parser or the hook can swallow it."""


def _too_slow(*_):
    raise _TooSlow


def main():
    if "--version" in sys.argv[1:]:
        print(HOOK_VERSION)
        return 0
    try:
        data = json.load(sys.stdin)
    except ValueError:  # an unreadable envelope means the command was never seen: fail closed
        sys.stderr.write("gh-api-write-guard: blocked: the hook input is not valid JSON.\n")
        return 2
    cmd = (data.get("tool_input") or {}).get("command") if isinstance(data, dict) else None
    if not isinstance(cmd, str):
        return 0
    global CWD
    CWD = data.get("cwd") or CWD
    signal.signal(signal.SIGALRM, _too_slow)
    try:  # the alarm can fire while it is being cancelled; that raises out of the finally and still refuses
        try:
            signal.setitimer(signal.ITIMER_REAL, HARD_DEADLINE_S)
            try:  # both files load before anything is judged
                _parser_module()
                _floor_module()
            except Exception as e:
                found = [f"every command, because the guard's own files could not be loaded ({e}); "
                         "reinstall all three from outside this session"]
            else:
                found = violations(cmd)
        finally:
            signal.setitimer(signal.ITIMER_REAL, 0)
    except _TooSlow:  # the parser is exponential on deeply nested $( $( and <( <(, and never returns on <# or >#
        found = [f"the command could not be inspected in {HARD_DEADLINE_S:.0f} seconds; write it more simply"]
    except Exception as e:  # shortcut: a crash fails closed when the text names api, curl, wget, alias or repo edit (GAWG-03)
        found = [f"the command could not be inspected ({type(e).__name__})"] if re.search(
            r"\bapi\b|\b(curl|wget|alias)\b|\brepo\s+edit\b", cmd) else []
    if not found:
        return 0
    sys.stderr.write(
        "gh-api-write-guard: blocked " + "; ".join(found) + ".\n"
        "Environments, rulesets, branch protection, organization and enterprise objects and the default branch are for the installation's "
        "authorized human administrator to change. An agent may never change or delete an existing ruleset. "
        "When the installation enables it (see the skill's SKILL.md), the one allowed write is creating a branch ruleset "
        "as `doppler run --only-secrets GH_TOKEN -p <project> -c <config> -- gh api -X POST repos/<owner>/<repo>/rulesets "
        "--input <file>` ending `# ask: <direct URL of the open ask issue>`. "
        "Probe permissions with GET only. "
        "Environment secrets: use `gh secret set --env <name>` or PUT .../environments/<name>/secrets/<NAME>.\n")
    return 2


if __name__ == "__main__":
    sys.exit(main())
