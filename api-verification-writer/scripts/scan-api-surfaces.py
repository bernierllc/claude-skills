#!/usr/bin/env python3
"""
scan-api-surfaces.py — Deterministic inventory of a repo's REST and MCP surfaces.

Sources, most authoritative first:
  1. OpenAPI/Swagger spec (JSON; YAML needs PyYAML, otherwise a finding says so)
  2. MCP `tools/list` dump (JSON) captured from a running test server
  3. Framework route scan (Next.js route files, Express-style, FastAPI/Flask)

Files only by default. --openapi also accepts an http(s) URL on a loopback/private/
.local/.test/.internal host (for specs built at runtime); prefer a pre-dumped JSON
file. Capture the MCP listing with the MCP SDK client or Inspector CLI and pass the
file via --mcp-tools.

Scope: --prefix /api/v1 (repeatable) limits spec operations and code routes to the
public surface; without it every route is compared, which is noisy when internal
UI/webhook routes live beside the public API. If no code route matches any spec
operation, ONE `spec-code-mismatch` finding replaces the per-route noise.

Where sources disagree the disagreement is a finding, not something to hide:
  undocumented-route    route in code, absent from the spec; or several routers share one relative path and the spec documents fewer of them
  spec-without-route    spec operation with no matching route in code
  no-security-declared  spec operation with no security at all (confirm it is public)
  unparsed-route-call   JS/TS route-looking call the code scan could not read
                        (acknowledge one with an `api-scan-ignore` comment on its line)
  mcp-no-description / mcp-no-annotations / mcp-no-output-schema

Output: JSON on stdout {operations, mcp_tools, findings}. Exit 0 always unless a
source file is unreadable (exit 1); --fail-on-findings exits 2 on any finding.
"""

from __future__ import annotations

import argparse
import bisect
import collections
import functools
import ipaddress
import json
import os
import re
import sys
import urllib.request
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

METHODS = ("get", "post", "put", "patch", "delete", "head", "options")
SKIP_DIRS = {".git", "node_modules", "dist", "build", ".next", "__pycache__", "venv", ".venv", "coverage",
             "__tests__"}
TEST_FILE_RE = re.compile(r"(\.(test|spec)\.[a-z]+$|^test_.*\.py$|_test\.py$)")
SPEC_NAMES = ("openapi.json", "openapi.yaml", "openapi.yml", "swagger.json",
              "docs/openapi.json", "docs/openapi.yaml", "docs/openapi.yml",
              "api/openapi.json", "api/openapi.yaml", "public/openapi.json")

EXPRESS_RE = re.compile(
    r"""\b(?:app|router|server|fastify)\s*\.\s*(get|post|put|patch|delete)\s*\(\s*['"`]([^'"`]+)['"`]""")

# Typed shorthand and app.route({...}) are read from tokens, in addition to EXPRESS_RE: comments and strings
# are real tokens there, so a commented-out key, a "}" inside a string or a "<" comparison cannot fake a route.
# shortcut: the lexer is not a parser (division, `/[/*]/`, JSX), so it can miss a route. CALL_RE finds call
# sites without it, and any site that neither reader understood is reported as `unparsed-route-call`.
# Upgrade: plans/2026-12-28-scan-api-surfaces-real-parser.md.
_TOKEN_RE = re.compile(r"""
    (?P<ws>\s+) | (?P<lc>//[^\n]*) | (?P<bc>/\*.*?\*/)
  | (?P<str>'(?:\\.|[^'\\\n])*'|"(?:\\.|[^"\\\n])*")
  | (?P<id>[A-Za-z_$][\w$]*) | (?P<arrow>=>) | (?P<p>.)""", re.X | re.S)
ROUTE_OWNERS = ("app", "router", "server", "fastify")
GENERIC_MAX_TOKENS = 2000
CALL_RE = re.compile(r"\b(?:%s)\s*\.\s*(?:%s|route)\s*[<(]" % ("|".join(ROUTE_OWNERS), "|".join(METHODS)))
_LITERAL_END_RE = re.compile(r"\s*(?:[,)]|(?:as|satisfies)\s+[\w$]+\s*[,)])")  # what may follow a whole-literal URL argument
_CASTS = (("id", "as"), ("id", "satisfies"))
# searched in comment tokens only, so a string cannot carry it; "-next-line" and prose mentions do not count
IGNORE_RE = re.compile(r"(?://|/\*+)[ \t]*api-scan-ignore(?![\w-])")
_REGEX_AFTER_ID = {"return", "typeof", "case", "in", "of", "delete", "void", "throw", "new", "else", "do"}
_GENERIC_BAD = set("+-*/%!~^=")  # operators that mean "comparison", not a type-argument list


def _skip_template(text: str, i: int) -> tuple[int, bool]:
    """(index after the template starting at text[i] == '`', whether it holds ${}); nested templates allowed."""
    dyn, n = False, len(text)
    i += 1
    while i < n:
        c = text[i]
        if c == "\\":
            i += 2
        elif c == "`":
            return i + 1, dyn
        elif c == "$" and text[i + 1:i + 2] == "{":
            dyn, depth, i = True, 1, i + 2
            while i < n and depth:
                c = text[i]
                if c == "`":
                    i, _ = _skip_template(text, i)
                    continue
                if c in "'\"":
                    m = _TOKEN_RE.match(text, i)
                    i = m.end() if m and m.lastgroup == "str" else i + 1
                    continue
                depth += (c == "{") - (c == "}")
                i += 1
        else:
            i += 1
    return n, dyn


def _regex_end(text: str, i: int) -> int | None:
    """Index after the regex literal starting at text[i] == '/', or None if it does not close on its line."""
    in_class, n = False, len(text)
    i += 1
    while i < n and text[i] != "\n":
        c = text[i]
        if c == "\\":
            i += 1
        elif c == "[":
            in_class = True
        elif c == "]":
            in_class = False
        elif c == "/" and not in_class:
            return i + 1
        i += 1
    return None


def js_tokens(text: str, starts: list[int] | None = None,
              comments: list[tuple[int, str]] | None = None) -> list[tuple[str, str]]:
    """(kind, value): kind is id, str (literal text), dyn (template with ${}), arrow or p (punctuation)."""
    toks, pos, n = [], 0, len(text)
    starts = [] if starts is None else starts  # source offset of each token
    while pos < n:
        if text[pos] == "`":
            end, dyn = _skip_template(text, pos)
            toks.append(("dyn", "") if dyn else ("str", text[pos + 1:end - 1]))
            starts.append(pos)
            pos = end
            continue
        m = _TOKEN_RE.match(text, pos)
        kind, pos = m.lastgroup, m.end()
        if comments is not None and kind in ("lc", "bc"):
            comments.append((m.start(), m.group()))
        if kind in ("ws", "lc", "bc"):
            continue
        if kind == "p" and m.group() == "/":
            prev = toks[-1] if toks else None
            if prev is None or (prev[0] == "p" and prev[1] not in ")]}") or (prev[0] == "id" and prev[1] in _REGEX_AFTER_ID):
                end = _regex_end(text, pos - 1)
                if end:
                    toks.append(("dyn", ""))  # a regex literal is an opaque value
                    starts.append(pos - 1)
                    pos = end
                    continue
        toks.append((kind, m.group()[1:-1] if kind == "str" else m.group()))
        starts.append(m.start())
    return toks


def _is(tok: tuple[str, str], value: str) -> bool:
    return tok[0] == "p" and tok[1] == value


def _skip_generic(toks: list[tuple[str, str]], j: int) -> int | None:
    """Index after an optional <...> type-argument list (balanced, string-aware); None if it is not one."""
    if j >= len(toks) or not _is(toks[j], "<"):
        return j
    angle = brace = paren = 0
    for k in range(j, min(len(toks), j + GENERIC_MAX_TOKENS)):
        if toks[k][0] != "p":
            continue
        c = toks[k][1]
        if c in _GENERIC_BAD:
            return None
        angle += (c == "<") - (c == ">")
        brace += (c == "{") - (c == "}")
        paren += (c == "(") - (c == ")")
        if (c == ";" and brace == 0) or brace < 0 or paren < 0:  # ";" separates members inside a { } type literal
            return None
        if angle == 0:
            return k + 1
    return None


_CONTINUES = {"as", "satisfies", "in", "instanceof"}


def _ends(toks: list[tuple[str, str]], k: int) -> bool:
    """True when a whole literal ends at toks[k]: `,` `)` `}` or `]`, after at most one `as T` / `satisfies T` with a one-word T.
    A longer type, or an operator after the cast (`'/a' as string + id`), means the literal is only part of the value."""
    if k + 2 < len(toks) and toks[k] in _CASTS and toks[k + 1][0] == "id":
        k += 2
    return k < len(toks) and any(_is(toks[k], c) for c in ",)}]")


def _string_consts(toks: list[tuple[str, str]], text: str) -> tuple[dict[str, str], dict[str, int]]:
    """Candidates for `const NAME = '/path'` at the top level of this file, and how often each name occurs.
    A candidate counts only when every occurrence is that declaration or a route use the readers consume
    (`x.get(NAME,` or a depth-1 `url: NAME` in `x.route({`); `js_routes` checks that, so no neighbouring-token
    guess decides a use. A value that continues (`'/a' + b`, `'/a'.x`, `'/a' as string + b`), one not starting
    with "/", a nested or repeated declaration is never a candidate.
    shortcut: same file only, so an imported constant stays an `unparsed-route-call`; upgrade: real parser plan."""
    # Counted in the raw text, not the tokens: a lexer misread cannot hide a second binding, and a mention in a comment, string or
    # template drops the name too (safe: the call is reported, never resolved wrongly).
    words = collections.Counter(re.findall(r"[\w$]+", text))  # one pass: a per-name scan is quadratic on a big file
    count = {n: words[n] for k, n in toks if k == "id"}
    found: dict[str, str] = {}
    depth = 0  # every bracket, so a `for (const P = '/a'; ;)` header is not top level
    for i in range(len(toks) - 3):
        if toks[i][0] == "p" and toks[i][1] in "{[(":
            depth += 1
        elif toks[i][0] == "p" and toks[i][1] in "}])":
            depth -= 1
        if toks[i] != ("id", "const") or toks[i + 1][0] != "id" or not _is(toks[i + 2], "=") or toks[i + 3][0] != "str":
            continue
        k = i + 4
        if k + 1 < len(toks) and toks[k] == ("id", "as") and toks[k + 1] == ("id", "const"):
            k += 2  # `'/a' as const` keeps the literal
        after = toks[k] if k < len(toks) else None
        whole = after is None or _is(after, ";") or _is(after, ",") or _is(after, ")") or (
            after[0] == "id" and after[1] not in _CONTINUES)
        name, value = toks[i + 1][1], toks[i + 3][1]
        if whole and not depth and value.startswith("/") and name not in found:
            found[name] = value
        else:
            found[name] = ""  # declared again or unusable: never resolvable
    return {n: v for n, v in found.items() if v}, count


def _route_object(toks: list[tuple[str, str]], k: int, consts: dict[str, str] | None = None,
                  used: list[str] | None = None) -> list[tuple[str, str]]:
    """(method, url) pairs from the object literal opening at toks[k]; only its own literal keys count."""
    if k >= len(toks) or not _is(toks[k], "{"):
        return []
    depth, methods, url = 0, [], None
    for i in range(k, len(toks) - 1):
        kind, val = toks[i]
        if kind == "p":
            depth += (val in "{[(") - (val in "}])")
            if depth == 0:
                break
            if depth == 1 and val == "." and i + 2 < len(toks) and _is(toks[i + 1], ".") and _is(toks[i + 2], "."):
                return []  # a spread can override method or url; the literal keys no longer decide the route
            if depth == 2 and val == "[" and (_is(toks[i - 1], "{") or _is(toks[i - 1], ",")):
                return []  # so can a computed key
            continue
        if depth != 1 or kind not in ("id", "str") or val not in ("method", "url"):
            continue
        if toks[i - 1] == ("id", "get") and _is(toks[i + 1], "("):
            return []  # a getter decides the value at run time
        if not (_is(toks[i - 1], "{") or _is(toks[i - 1], ",")):
            continue
        if _is(toks[i + 1], ",") or _is(toks[i + 1], "}") or _is(toks[i + 1], "("):
            return []  # and a shorthand {url} or {method}, or a url() method
        if not _is(toks[i + 1], ":"):
            continue
        if i + 3 >= len(toks):
            return []
        first, after = toks[i + 2], toks[i + 3]
        ends = _ends(toks, i + 3)
        if val == "url":
            if first[0] == "id" and ends and consts and first[1] in consts:
                if used is not None:
                    used.append(first[1])
                first = ("str", consts[first[1]])
            url = first[1] if first[0] == "str" and ends else None
        elif first[0] == "str" and ends:
            methods = [first[1]]
        elif _is(first, "["):
            found, j = [], i + 3
            while j < len(toks) and toks[j][0] == "str":
                found.append(toks[j][1])
                j += 1
                if j < len(toks) and _is(toks[j], ","):
                    j += 1
            closes = j + 1 < len(toks) and _is(toks[j], "]") and _ends(toks, j + 1)
            methods = found if closes else []
        else:
            methods = []
    return [(m, url) for m in methods] if url else []


def _line_of(text: str, offset: int) -> int:
    return bisect.bisect_left(_newlines(text), offset) + 1


@functools.lru_cache(maxsize=1)
def _newlines(text: str) -> list[int]:
    return [i for i, c in enumerate(text) if c == "\n"]


def js_routes(text: str, parsed: set[int] | None = None, ignored: set[int] | None = None) -> list[tuple[str, str]]:
    """(method, path) for app.get<T>('/x', h) shorthand and app.route({ method, url }) calls.
    `parsed` collects the source offset of every call that yielded a route; `ignored` collects the lines
    carrying an api-scan-ignore comment, whose calls yield nothing."""
    starts: list[int] = []
    comments: list[tuple[int, str]] = []
    toks, out = js_tokens(text, starts, comments), []
    consts, count = _string_consts(toks, text)
    uses: dict[str, int] = {}
    pending: list[tuple[int, list[tuple[str, str]], list[str]]] = []
    ignored = set() if ignored is None else ignored
    ignored.update(_line_of(text, pos + m.start()) for pos, c in comments for m in IGNORE_RE.finditer(c))
    for i in range(len(toks) - 3):
        if toks[i][0] != "id" or toks[i][1] not in ROUTE_OWNERS or not _is(toks[i + 1], ".") or toks[i + 2][0] != "id":
            continue
        name = toks[i + 2][1]
        if name != "route" and name not in METHODS:
            continue
        j = _skip_generic(toks, i + 3)
        if j is None or j + 1 >= len(toks) or not _is(toks[j], "("):
            continue
        found, used = [], []
        if name == "route":
            found = _route_object(toks, j + 1, consts, used)
        elif toks[j + 1][0] == "str" and j + 2 < len(toks) and _ends(toks, j + 2):
            found = [(name, toks[j + 1][1])]
        elif toks[j + 1][0] == "id" and toks[j + 1][1] in consts and j + 2 < len(toks) and _is(toks[j + 2], ","):
            found = [(name, consts[toks[j + 1][1]])]
            used.append(toks[j + 1][1])
        for n in used:  # an ignored call still uses the name, so its other routes resolve
            uses[n] = uses.get(n, 0) + 1
        if _line_of(text, starts[i]) in ignored:
            continue
        pending.append((starts[i], found, used))
    for start, found, used in pending:
        if found and all(count[n] == 1 + uses[n] for n in used):
            out += found
            if parsed is not None:
                parsed.add(start)
    return out


def express_routes(text: str, findings: list[dict], rel: str) -> list[tuple[str, str]]:
    """Routes from both readers. A call site neither one read in full becomes a finding, never a silent drop
    and never a truncated route. A line with an api-scan-ignore comment yields neither."""
    parsed: set[int] = set()
    ignored: set[int] = set()
    routes = js_routes(text, parsed, ignored)
    for m in EXPRESS_RE.finditer(text):
        whole = _LITERAL_END_RE.match(text, m.end()) and not (m.group().endswith("`") and "${" in m.group(2))
        if whole and _line_of(text, m.start()) not in ignored:  # not whole: '/a/' + id would inventory /a
            routes.append(m.groups())
            parsed.add(m.start())
    for m in CALL_RE.finditer(text):
        line = _line_of(text, m.start())
        if m.start() not in parsed and line not in ignored:
            findings.append({"kind": "unparsed-route-call", "id": f"{rel}:{line}", "file": rel, "line": line,
                             "detail": "looks like a route registration the scan could not read; check it by hand, "
                                       "then add an `// api-scan-ignore` comment on that line"})
    return routes
PY_RE = re.compile(r"""@\s*\w+\s*\.\s*(get|post|put|patch|delete)\s*\(\s*['"]([^'"]+)['"]""")
FLASK_RE = re.compile(r"""@\s*\w+\s*\.route\s*\(\s*['"]([^'"]+)['"](?:[^)]*methods\s*=\s*\[([^\]]*)\])?""")
# Both anchor at a line start or right after a `;`, a `}` or a closed `*/` on the same line, so a `//` line
# or `export` text after other code earlier on a line cannot match, and no lexer is needed.
# shortcut: an `export` that is really text can invent a route: at a line start inside a multi-line string,
# template literal or block comment, or after a `;`, `}` or `*/` inside a string, template literal, regex
# literal, `//` comment or block comment (on one line, or on an inner line of a multi-line one). The other limit:
# a comment between the export tokens (`export /*c*/ async function GET() {}`) is missed. An ordinary handler is
# never dropped, and a false positive is the safe direction for a verification-doc scanner, so there is no quote
# or comment heuristic; upgrade to a tokenizer if seen
_EXPORT_START = r"(?:^|(?<=[;}])|(?<=\*/))[^\S\n]*(export)"
NEXT_METHOD_RE = re.compile(
    _EXPORT_START + r"\s+(?:async\s+)?(?:function|const|let|var)\s+(GET|POST|PUT|PATCH|DELETE|HEAD|OPTIONS)\b", re.M)
EXPORT_LIST_START_RE = re.compile(_EXPORT_START + r"\s*\{", re.M)
_LIST_STOP_RE = re.compile(r"[}/]")
LIST_COMMENT_RE = re.compile(r"/\*.*?\*/|//[^\n]*", re.S)
HTTP_METHODS = {"GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS"}


def _export_lists(text: str):
    """Bodies of `export { A, B as C }` (with or without `from`), in one linear pass. The body skips
    whole comments, so a `}` inside one does not end the list. A list or comment that runs to the end of
    the file ends the scan: nothing after it can close, and a rescan per later `export {` would be quadratic."""
    pos = 0
    while True:
        start = EXPORT_LIST_START_RE.search(text, pos)
        if start is None:
            return
        pos = start.end()
        body_start = i = pos
        while True:
            stop = _LIST_STOP_RE.search(text, i)
            if stop is None:
                return
            i = stop.start()
            if text[i] == "}":
                yield text[body_start:i]
                pos = i + 1
                break
            if text.startswith("/*", i):
                end = text.find("*/", i + 2)
                if end < 0:
                    return
                i = end + 2
            elif text.startswith("//", i):
                end = text.find("\n", i)
                if end < 0:
                    return
                i = end
            else:
                i += 1


def next_methods(text: str) -> list[str]:
    """HTTP methods a Next route file exports: declared (function/const/let/var) or listed in
    `export { GET, X as POST, h as "PUT" }` (with or without `from`; the name after `as` is the
    exported one; `type` specifiers are not values)."""
    found = [m.group(2) for m in NEXT_METHOD_RE.finditer(text)]
    for names in _export_lists(text):
        for part in LIST_COMMENT_RE.sub(" ", names).split(","):  # comments only inside the list body
            part = part.strip()
            words = part.split()
            # `type X` and `type X as Y` are type-only; `type as Y` exports a value named `type`,
            # and `type as as Y` is type-only again
            if len(words) > 1 and words[0] == "type" and (words[1] != "as" or len(words) in (2, 4)):
                continue
            name = re.split(r"\s+as\s+", part)[-1].strip("'\"")
            if name in HTTP_METHODS:
                found.append(name)
    return list(dict.fromkeys(found))


def normalize(path: str) -> str:
    path = path if path.startswith("/") else "/" + path
    p = re.sub(r"/(?:\([^/)]*\)|@[^/]+)(?=/|$)", "", path)     # Next (group) and @slot segments
    p = re.sub(r"\[\.\.\.(\w+)\]", r"{\1}", p)      # [...slug]
    p = re.sub(r"\[(\w+)\]", r"{\1}", p)                # [id]
    p = re.sub(r"<(?:\w+:)?(\w+)>", r"{\1}", p)         # <int:id>
    p = re.sub(r"(?<![{\w]):(\w+)", r"{\1}", p)         # :id
    if not p.startswith("/"):
        p = "/" + p
    return p.rstrip("/") or "/"


def local_host(host: str) -> bool:
    if host == "localhost" or host.endswith((".local", ".localhost", ".test", ".internal")):
        return True
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return False
    return (ip.is_loopback or ip.is_private) and not ip.is_link_local  # 169.254.x.x is cloud metadata


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **kw):  # a redirect could leave the hosts checked above
        return None


def fetch_spec(url: str) -> dict:
    host = urlparse(url).hostname or ""
    if not local_host(host):
        raise ValueError(f"refusing to fetch {url}: {host!r} is not a local/test host; dump the spec to a file instead")
    with urllib.request.build_opener(_NoRedirect).open(url, timeout=10) as r:
        return _as_spec(json.loads(r.read()), url)


def _as_spec(data: Any, where: Any) -> dict:
    if not isinstance(data, dict):
        raise ValueError(f"{where} is not an OpenAPI document (top level is {type(data).__name__}, expected an object)")
    return data


def load_spec(path: Path, findings: list[dict]) -> dict | None:
    if path.is_dir():
        raise ValueError(f"{path} is a directory; pass a spec file or URL (dump a runtime-built spec with curl)")
    text = path.read_text(errors="replace")
    if path.suffix == ".json":
        return _as_spec(json.loads(text), path)
    try:
        import yaml  # type: ignore
    except ImportError:
        findings.append({"kind": "yaml-spec-unreadable", "file": str(path),
                         "detail": "YAML spec found but PyYAML is not installed; "
                                   "export it to JSON or `pip install pyyaml`"})
        return None
    return _as_spec(yaml.safe_load(text), path)


def scan_spec(spec: dict, source: str, findings: list[dict]) -> list[dict]:
    ops: list[dict] = []
    global_security = spec.get("security")
    for raw_path, item in (spec.get("paths") or {}).items():
        for method in METHODS:
            op = (item or {}).get(method)
            if not isinstance(op, dict):
                continue
            sec = op["security"] if "security" in op else global_security
            scopes = sorted({s for req in (sec or []) for v in req.values() for s in (v or [])})
            declared = sec is not None
            public = declared and (sec == [] or any(req == {} for req in sec))  # `{}` alternative = anonymous allowed
            entry = {
                "surface": "rest", "source": "openapi", "file": source,
                "method": method.upper(), "path": normalize(raw_path),
                "operation_id": op.get("operationId"),
                "summary": op.get("summary") or op.get("description"),
                "security_declared": declared, "explicitly_public": public,
                "security_schemes": sorted({k for req in (sec or []) for k in req}),
                "scopes": scopes,
            }
            ops.append(entry)
            if not declared:
                findings.append({"kind": "no-security-declared", "id": f"{entry['method']} {entry['path']}",
                                 "detail": "no operation-level or global security; confirm this is intentionally public"})
    return ops


MUTATING_RE = re.compile(r"^(delete|send|create|update|remove|drop|set|add|merge|publish|unpublish|verify|connect|reset|revoke)[_-]")
MCP_DETAIL = {
    "mcp-no-description": "tools without a description; agents choose tools by it",
    "mcp-no-annotations": "no readOnlyHint/destructiveHint; clients cannot tell safe from destructive. Matters most for mutating_tools",
    "mcp-no-output-schema": "no outputSchema (low priority)",
}


def scan_mcp(path: Path, findings: list[dict]) -> list[dict]:
    data = json.loads(path.read_text())
    tools = data.get("tools") if isinstance(data, dict) else data
    out = []
    missing: dict[str, list[str]] = {k: [] for k in MCP_DETAIL}
    for t in tools or []:
        ann = t.get("annotations") or {}
        entry = {"surface": "mcp", "source": "tools/list", "file": str(path), "tool": t.get("name"),
                 "description": t.get("description"), "annotations": ann,
                 "has_input_schema": bool(t.get("inputSchema")),
                 "has_output_schema": bool(t.get("outputSchema"))}
        out.append(entry)
        if not t.get("description"):
            missing["mcp-no-description"].append(t.get("name"))
        if not any(k in ann for k in ("readOnlyHint", "destructiveHint")):
            missing["mcp-no-annotations"].append(t.get("name"))
        if not t.get("outputSchema"):
            missing["mcp-no-output-schema"].append(t.get("name"))
    for kind, names in missing.items():
        if names:
            mutating = [n for n in names if MUTATING_RE.match(n or "")]
            findings.append({"kind": kind, "id": f"{len(names)} tool(s)", "tools": names,
                             "mutating_tools": mutating, "detail": MCP_DETAIL[kind]})
    return out


def iter_code_files(root: Path, nested_repos: list[str]):
    """Walk root, pruning dependency/build dirs and any nested checkout (a dir with its own
    .git, e.g. a worktree or stale copy) so one route is not counted once per checkout.
    A directory merely *named* test is real code; only test files and root-level tests/ are skipped."""
    for dirpath, dirnames, filenames in os.walk(root):
        here = Path(dirpath)
        keep = []
        for d in sorted(dirnames):
            if d in SKIP_DIRS or (here == root and d in ("test", "tests")):
                continue
            if (here / d / ".git").exists():
                nested_repos.append((here / d).relative_to(root).as_posix())
                continue
            keep.append(d)
        dirnames[:] = keep
        for f in sorted(filenames):
            p = here / f
            if p.suffix in (".ts", ".tsx", ".js", ".mjs", ".py") and not TEST_FILE_RE.search(f):
                yield p


def scan_code(root: Path, nested_repos: list[str], findings: list[dict] | None = None) -> list[dict]:
    routes: list[dict] = []
    findings = [] if findings is None else findings
    for p in iter_code_files(root, nested_repos):
        rel = p.relative_to(root).as_posix()
        try:
            text = p.read_text(encoding="utf-8-sig", errors="replace")  # a BOM would hide a first-line export
        except OSError:
            continue  # unreadable file in a best-effort scan; the spec/tools sources still apply
        m = re.search(r"(?:^|/)app/(.*)/route\.(?:ts|js)$", rel) or re.search(r"(?:^|/)pages/(api/.*)\.(?:ts|js)$", rel)
        if m and p.suffix in (".ts", ".js"):
            path = normalize(m.group(1).removesuffix("/index"))
            methods = next_methods(text) or (["GET"] if "pages/api" in rel else [])
            for meth in methods:
                routes.append({"method": meth, "path": path, "file": rel, "framework": "next"})
            continue
        for meth, path in (express_routes(text, findings, rel) if p.suffix != ".py" else []):
            if meth.lower() not in METHODS:
                continue
            routes.append({"method": meth.upper(), "path": normalize(path), "file": rel, "framework": "express-style"})
        if p.suffix == ".py":
            for meth, path in PY_RE.findall(text):
                routes.append({"method": meth.upper(), "path": normalize(path), "file": rel, "framework": "fastapi-style"})
            for path, methods in FLASK_RE.findall(text):
                for meth in re.findall(r"[A-Za-z]+", methods or "") or ["GET"]:
                    routes.append({"method": meth.upper(), "path": normalize(path), "file": rel, "framework": "flask"})
    # one registration, one entry. Express/FastAPI/Flask paths are router-relative (mount prefixes are not
    # resolved), so the same (method, path) in two files can be two different routes; only a repeat within one
    # file is a duplicate, whatever its parameters are called (matching ignores names too; normalize() also drops a
    # Flask converter, so `<int:a>` and `<uuid:b>` in one file are one route here, a known limit). A Next path is the file's location, so the same path from two files (a re-export) is one route.
    seen: dict[tuple[str, str, str], dict] = {}
    for r in routes:
        if r["method"] != "OPTIONS":  # CORS preflight, never documented
            seen.setdefault((r["method"], canon(r["path"]), "" if r["framework"] == "next" else r["file"]), r)
    return list(seen.values())


def canon(path: str) -> str:
    return re.sub(r"\{[^}]*\}", "{}", path)  # {id} and {userId} are the same route


def _tails(spec_canon: str, code_canon: str) -> bool:
    return spec_canon == code_canon or (code_canon != "/" and spec_canon.endswith(code_canon))


def same_route(spec_path: str, code_path: str) -> bool:
    """Code paths often omit a mount prefix, so accept a suffix match on segment boundaries."""
    return _tails(canon(spec_path), canon(code_path))


def reacher(ops: list[dict]):
    """A `reaches(route)` for a fixed operation list: does any operation have the route's method and end with its
    path. Routers sharing a path share one answer, so each distinct (method, path) scans the operations once."""
    canon_ops = [(o["method"], canon(o["path"])) for o in ops]
    memo: dict[tuple[str, str], bool] = {}

    def reaches(r: dict) -> bool:
        key = (r["method"], canon(r["path"]))
        if key not in memo:
            memo[key] = any(m == key[0] and _tails(p, key[1]) for m, p in canon_ops)
        return memo[key]
    return reaches


def match_routes(spec_ops: list[dict], code_routes: list[dict], private: set[int] = frozenset(), first_private_op: int = 0) -> tuple[set[int], dict[int, int], list[tuple[list[int], int]]]:
    """Pair spec operations with code routes. Returns (documented route indexes, route index -> the operation that
    documents it, unresolved groups). A route whose path equals an operation's is documented by it.
    A route that only suffix-matches (it omits a mount prefix) is documented only if it holds an operation of its
    own: two routers that both say `/items` cannot both be the one documented `/v1/hello/a/items`, and the scan
    cannot tell which mount is which. An unresolved group is the routes sharing one router-relative path that
    more routes than operations reach, with how many operations reach it; it is reported as one finding.
    Operations are deduped by (method, path), so the same endpoint in openapi.json and swagger.json is one.
    Routes in `private` (their own path is excluded) can be taken only by operations from index `first_private_op` on."""
    groups: dict[tuple[str, str], list[int]] = {}
    for i, r in enumerate(code_routes):
        groups.setdefault((r["method"], canon(r["path"])), []).append(i)
    ops: dict[tuple[str, str], int] = {}
    for k, o in enumerate(spec_ops):
        ops.setdefault((o["method"], canon(o["path"])), k)
    owner: dict[int, int] = {i: k for key, k in ops.items() if key in groups for i in groups[key]}
    documented = set(owner)
    free = {key: [i for i in reversed(idx) if i not in documented] for key, idx in groups.items()}  # popped from the end: lowest index first, no list shift
    reach: dict[tuple[str, str], int] = {}
    private_groups = {key for key, idx in groups.items() if idx[0] in private}  # a path is excluded or not, so a group is private whole
    for (meth, path), k in ops.items():
        if (meth, path) in groups:
            continue
        # the groups this operation's path ends with, longest first. Greedy is optimal without `private`: anything a
        # shorter group gives this operation is also a tail of every other path that reaches that group, so taking the
        # longest free group never costs a later operation a match (no augmenting path, no recursion). A private
        # group only some operations may take breaks that argument; the last-resort rule below covers the common case
        # and the rest is a heuristic limit until mounts are resolved.
        ends = [(meth, path[i:]) for i in range(1, len(path) - 1) if path[i] == "/" and (meth, path[i:]) in groups
                and (k >= first_private_op or (meth, path[i:]) not in private_groups)]
        for g in ends:
            reach[g] = reach.get(g, 0) + 1
        g = next((g for g in ends if free[g]), None)
        if g in private_groups:  # a handler excluded by its own path is the last resort when a free router is also reached by another operation: that operation documents it
            g = next((h for h in ends if free[h] and h not in private_groups and reach[h] > 1), g)
        if g:
            owner[free[g].pop()] = k
    documented |= set(owner)
    unresolved = [(groups[g], n) for g, n in reach.items() if free[g]]
    return documented, owner, unresolved


def drift(spec_ops: list[dict], code_routes: list[dict], findings: list[dict], held: list[dict] = ()) -> None:
    if code_routes and not spec_ops:
        findings.append({"kind": "spec-missing", "id": "*",
                         "detail": f"{len(code_routes)} code routes found but no OpenAPI operations were discovered; "
                                   "pass the spec via --openapi <file|url> or document the routes."})
        return
    if not spec_ops or not code_routes:
        return
    if not any(o["method"] == r["method"] and same_route(o["path"], r["path"]) for o in spec_ops for r in code_routes):
        findings.append({"kind": "spec-code-mismatch", "id": "*",
                         "detail": f"none of {len(code_routes)} code routes match any of {len(spec_ops)} spec operations; "
                                   "this is probably the wrong spec (a runtime-built spec? a legacy file?) or the wrong scope. "
                                   "Pass the real spec via --openapi <file|url> and/or scope with --prefix. Per-route drift suppressed."})
        return
    documented, _, unresolved = match_routes(spec_ops, code_routes)
    report_undocumented(code_routes, documented, {i for idx, _ in unresolved for i in idx}, held, findings)  # reached: routes whose path some operation ends with
    for o in spec_ops:
        if not any(o["method"] == r["method"] and same_route(o["path"], r["path"]) for r in code_routes):
            findings.append({"kind": "spec-without-route", "id": f"{o['method']} {o['path']}",
                             "detail": "in the spec but no matching route found by the code scan (the scan is heuristic; verify)"})


def report_undocumented(code_routes: list[dict], documented: set[int], reached: set[int], held: list[dict], findings: list[dict]) -> None:
    by_path: dict[tuple[str, str], list[int]] = {}
    for i, r in enumerate(code_routes):
        by_path.setdefault((r["method"], canon(r["path"])), []).append(i)
    held_by_path: dict[tuple[str, str], list[dict]] = {}
    for r in held:
        held_by_path.setdefault((r["method"], canon(r["path"])), []).append(r)
    found: list[tuple[tuple[str, str], dict]] = []  # (file, path) of the group's first member, finding
    for key, idx in by_path.items():
        if all(i in documented for i in idx):
            continue
        # routers sharing a path are one finding: the scan cannot say which of them lacks documentation. `held`
        # routes were paired with an excluded operation, so they are members of the group and count as covered.
        members = [code_routes[i] for i in idx] + held_by_path.get(key, [])
        covered = len(members) - sum(1 for i in idx if i not in documented)
        members.sort(key=lambda m: (m["file"], m["path"]))  # one order and one id however --exclude split the group
        files, first = [m["file"] for m in members], members[0]
        if len(members) == 1 and idx[0] not in reached:
            found.append(((first["file"], first["path"]), {"kind": "undocumented-route", "id": f"{first['method']} {first['path']}", "file": first["file"],
                                                           "detail": "route exists in code but not in the OpenAPI spec"}))
            continue
        why = (f"{len(members)} routes share this router-relative path but the spec operations ending with it cover only {covered}"
               if len(members) > 1 else "the spec operations ending with this path are already taken by other routes")
        found.append(((first["file"], first["path"]), {"kind": "undocumented-route", "id": f"{first['method']} {first['path']}", "file": files[0],
                       **({"files": files} if len(files) > 1 else {}),
                       "detail": f"{why}; mount prefixes are not resolved, so the scan cannot tell which router is undocumented. "
                                 "Document every mount path in the spec"
                                 + (", or mark an internal router's route line with an `// api-scan-ignore` comment"
                                    if any(m["framework"] == "express-style" for m in members) else "")}))
    findings += [f for _, f in sorted(found, key=lambda t: t[0])]  # group order must not depend on which routes --exclude removed


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--root", default=".")
    ap.add_argument("--openapi", action="append", default=[], help="spec path (repeatable); default: auto-discover")
    ap.add_argument("--mcp-tools", action="append", default=[], help="tools/list JSON dump (repeatable)")
    ap.add_argument("--prefix", action="append", default=[], help="only compare routes under this path prefix (repeatable)")
    ap.add_argument("--exclude", action="append", default=[],
                    help="path prefix intentionally absent from the spec (repeatable), e.g. a JSON-RPC MCP transport")
    ap.add_argument("--no-code-scan", action="store_true")
    ap.add_argument("--fail-on-findings", action="store_true")
    args = ap.parse_args(argv)
    if any(not e.strip().rstrip("/") for e in args.exclude):
        ap.error("--exclude needs a path prefix such as /api/v1/mcp; '/' or '' would hide every route")
    root = Path(args.root).resolve()

    findings: list[dict] = []
    sources = args.openapi or [str(root / n) for n in SPEC_NAMES if (root / n).is_file()]
    spec_ops: list[dict] = []
    try:
        for src in sources:
            if src.startswith(("http://", "https://")):
                spec, label = fetch_spec(src), src
            else:
                sp = Path(src)
                spec = load_spec(sp, findings)
                label = str(sp.relative_to(root)) if sp.is_relative_to(root) else src
            if spec:
                spec_ops += scan_spec(spec, label, findings)
        mcp_tools = [t for mp in args.mcp_tools for t in scan_mcp(Path(mp), findings)]
    except (OSError, ValueError) as exc:  # JSONDecodeError is a ValueError
        print(f"scan-api-surfaces: cannot read a source file: {exc}", file=sys.stderr)
        return 1

    nested: list[str] = []
    code_routes = [] if args.no_code_scan else scan_code(root, nested, findings)
    def covered_by(values: list[str]):
        """A test for 'path equals or sits under one of these prefixes': the canonical prefixes go in a set once, and a
        path is checked at each of its own segment cuts, so the cost does not grow with the number of flags.
        Parameter names never decide a match."""
        prefixes = {canon(v.rstrip("/")) for v in values}

        def test(path: str) -> bool:
            c = canon(path)
            return c in prefixes or any(c[:i] in prefixes for i, ch in enumerate(c) if ch == "/")
        return test
    excluded = covered_by(args.exclude)
    if args.prefix:
        under = covered_by(args.prefix)
        had_spec = bool(spec_ops)
        spec_ops = [o for o in spec_ops if under(o["path"])]
        code_routes = [r for r in code_routes if under(r["path"])]
        findings = [f for f in findings if f["kind"] != "no-security-declared" or under(f["id"].split(" ", 1)[1])]
        if had_spec and not spec_ops:  # no spec at all is drift()'s spec-missing
            findings.append({"kind": "spec-code-mismatch", "id": "*",
                             "detail": f"no spec operation under {args.prefix}; the spec found does not cover the scoped surface"})
    compared = [o for o in spec_ops if not excluded(o["path"])]  # excluded operations stay in the inventory but never drive drift
    excluded_ops = [o for o in spec_ops if excluded(o["path"])]  # code often omits the mount prefix, so match excluded ops by suffix too
    # a route paired with an excluded operation belongs to that operation: one route per excluded operation, so an
    # extra router that merely ends the same way stays and is reported. Drift and the exclusion read the same pairing.
    literal = lambda path: any(seg and not seg.startswith("{") for seg in path.split("/"))  # a bare /{id} suffix-matches nearly anything
    # one pairing over every route, the ones whose own path is excluded included (an excluded operation may take them,
    # a kept one may not): each operation takes the longest tail it can, so a short excluded handler (`/items`) cannot take an operation a longer router (`/sub/items`)
    # should get, and a handler that is the longest tail owns the operation and leaves a shorter router reported
    _, owner, _ = match_routes(compared + excluded_ops, code_routes, {i for i, r in enumerate(code_routes) if excluded(r["path"])}, len(compared))
    paired = lambda i, r: owner.get(i, -1) >= len(compared) and literal(r["path"]) and not excluded(r["path"])
    held = [r for i, r in enumerate(code_routes) if paired(i, r)]  # drift still lists them as members of a shared-path group
    # code mounts under a prefix the spec omits (/mcp for --exclude /api/v1/mcp): a router that is a tail of an
    # --exclude value is dropped unless an excluded operation under that value reaches it, because that operation
    # has its own pairing above and a second router that merely ends the same way is reported
    excluded_under: dict[str, list[dict]] = {canon(e.rstrip("/")): [] for e in args.exclude}  # each excluded operation goes to every --exclude value that covers it
    for o in excluded_ops:
        p = canon(o["path"])
        for cut in [i for i, c in enumerate(p) if c == "/" and i > 0] + [len(p)]:
            if p[:cut] in excluded_under:
                excluded_under[p[:cut]].append(o)
    reaches_under = {ce: reacher(ops) for ce, ops in excluded_under.items()}
    reaches_compared = reacher(compared)
    tail_values: dict[str, list[str]] = {}  # each tail of an --exclude value (cut at every '/') -> the values ending with it
    for ce in excluded_under:
        for i, ch in enumerate(ce):
            if ch == "/":
                tail_values.setdefault(ce[i:], []).append(ce)
    mount_memo: dict[tuple[str, str], bool] = {}  # routers sharing a path share the verdict, so it is not recomputed per router

    def mount_of(r: dict) -> bool:
        key = (r["method"], canon(r["path"]))
        if key not in mount_memo:
            mount_memo[key] = literal(r["path"]) and any(not reaches_under[ce](r) for ce in tail_values.get(canon(r["path"].rstrip("/")), ()))
        return mount_memo[key]
    code_routes = [r for i, r in enumerate(code_routes)
                   if not (excluded(r["path"]) or paired(i, r) or mount_of(r) and not reaches_compared(r))]  # a route a kept op documents stays, even under an excluded mount
    if spec_ops and not compared:  # every spec operation is excluded: remaining code routes are undocumented, not "no spec"
        report_undocumented(code_routes, set(), set(), held, findings)
    else:
        drift(compared, code_routes, findings, held)
    findings = [f for f in findings if f["kind"] not in ("spec-without-route", "no-security-declared") or not excluded(f["id"].split(" ", 1)[1])]
    print(json.dumps({"scanned_root": str(root), "skipped_nested_repos": nested, "operations": spec_ops, "code_routes": code_routes, "mcp_tools": mcp_tools,
                      "findings": findings}, indent=2))
    return 2 if (args.fail_on_findings and findings) else 0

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
    except Exception as exc:
        fb_log("hook:api-verification-writer/avw-scan-on-edit", "medium", f"scan-api-surfaces crashed: {type(exc).__name__}")
        raise
