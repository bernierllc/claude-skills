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
  undocumented-route    route in code, absent from the spec
  spec-without-route    spec operation with no matching route in code
  no-security-declared  spec operation with no security at all (confirm it is public)
  mcp-no-description / mcp-no-annotations / mcp-no-output-schema

Output: JSON on stdout {operations, mcp_tools, findings}. Exit 0 always unless a
source file is unreadable (exit 1); --fail-on-findings exits 2 on any finding.
"""

from __future__ import annotations

import argparse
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
PY_RE = re.compile(r"""@\s*\w+\s*\.\s*(get|post|put|patch|delete)\s*\(\s*['"]([^'"]+)['"]""")
FLASK_RE = re.compile(r"""@\s*\w+\s*\.route\s*\(\s*['"]([^'"]+)['"](?:[^)]*methods\s*=\s*\[([^\]]*)\])?""")
# Both anchor at a line start or right after a `;`, a `}` or a closed `*/` on the same line, so a `//` line
# or `export` text after other code earlier on a line cannot match, and no lexer is needed.
# shortcut: an `export` at a line start inside a multi-line string or block comment still matches, an `export`
# after a `;` or `}` is dropped when an odd number of quotes (after removing escapes and closed block comments)
# precedes it on its line, so a quote in a regex literal can hide a real one, and a same-line `export` after a
# \u2028 separator is missed; upgrade to a tokenizer if seen
_EXPORT_START = r"(?:^|(?<=[;}])|(?<=\*/))[^\S\n]*(export)"
NEXT_METHOD_RE = re.compile(
    _EXPORT_START + r"\s+(?:async\s+)?(?:function|const|let|var)\s+(GET|POST|PUT|PATCH|DELETE|HEAD|OPTIONS)\b", re.M)
EXPORT_LIST_START_RE = re.compile(_EXPORT_START + r"\s*\{", re.M)
_LIST_STOP_RE = re.compile(r"[}/]")
LIST_COMMENT_RE = re.compile(r"/\*.*?\*/|//[^\n]*", re.S)
_QUOTE_PREFIX_NOISE_RE = re.compile(r"\\.|/\*.*?\*/", re.S)
HTTP_METHODS = {"GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS"}


def _inside_string_on_line(text: str, pos: int) -> bool:
    """True when `pos` follows an unclosed quote earlier on its own line, so an `export` there is
    string text. Escapes and closed block comments are dropped first. A quote inside a `//` comment
    cannot precede a match, because the comment runs to the line end."""
    prefix = _QUOTE_PREFIX_NOISE_RE.sub("", text[text.rfind("\n", 0, pos) + 1:pos])
    return any(prefix.count(q) % 2 for q in "\"'`")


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
        if _inside_string_on_line(text, start.start(1)):
            continue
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
    found = [m.group(2) for m in NEXT_METHOD_RE.finditer(text) if not _inside_string_on_line(text, m.start(1))]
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


def scan_code(root: Path, nested_repos: list[str]) -> list[dict]:
    routes: list[dict] = []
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
        for meth, path in EXPRESS_RE.findall(text) if p.suffix != ".py" else []:
            routes.append({"method": meth.upper(), "path": normalize(path), "file": rel, "framework": "express-style"})
        if p.suffix == ".py":
            for meth, path in PY_RE.findall(text):
                routes.append({"method": meth.upper(), "path": normalize(path), "file": rel, "framework": "fastapi-style"})
            for path, methods in FLASK_RE.findall(text):
                for meth in re.findall(r"[A-Za-z]+", methods or "") or ["GET"]:
                    routes.append({"method": meth.upper(), "path": normalize(path), "file": rel, "framework": "flask"})
    # one route, one entry: the same (method, path) can be registered from several files
    seen: dict[tuple[str, str], dict] = {}
    for r in routes:
        if r["method"] != "OPTIONS":  # CORS preflight, never documented
            seen.setdefault((r["method"], r["path"]), r)
    return list(seen.values())


def canon(path: str) -> str:
    return re.sub(r"\{[^}]*\}", "{}", path)  # {id} and {userId} are the same route


def same_route(spec_path: str, code_path: str) -> bool:
    """Code paths often omit a mount prefix, so accept a suffix match on segment boundaries."""
    spec_path, code_path = canon(spec_path), canon(code_path)
    return spec_path == code_path or (code_path != "/" and spec_path.endswith(code_path))


def drift(spec_ops: list[dict], code_routes: list[dict], findings: list[dict]) -> None:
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
    for r in code_routes:
        if not any(o["method"] == r["method"] and same_route(o["path"], r["path"]) for o in spec_ops):
            findings.append({"kind": "undocumented-route", "id": f"{r['method']} {r['path']}", "file": r["file"],
                             "detail": "route exists in code but not in the OpenAPI spec"})
    for o in spec_ops:
        if not any(o["method"] == r["method"] and same_route(o["path"], r["path"]) for r in code_routes):
            findings.append({"kind": "spec-without-route", "id": f"{o['method']} {o['path']}",
                             "detail": "in the spec but no matching route found by the code scan (the scan is heuristic; verify)"})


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
    code_routes = [] if args.no_code_scan else scan_code(root, nested)
    excluded = lambda path: any(path == e.rstrip("/") or path.startswith(e.rstrip("/") + "/") for e in args.exclude)
    code_routes = [r for r in code_routes if not excluded(r["path"])]
    if args.prefix:
        under = lambda path: any(path == p.rstrip("/") or path.startswith(p.rstrip("/") + "/") for p in args.prefix)
        had_spec = bool(spec_ops)
        spec_ops = [o for o in spec_ops if under(o["path"])]
        code_routes = [r for r in code_routes if under(r["path"])]
        findings = [f for f in findings if f["kind"] != "no-security-declared" or under(f["id"].split(" ", 1)[1])]
        if had_spec and not spec_ops:  # no spec at all is drift()'s spec-missing
            findings.append({"kind": "spec-code-mismatch", "id": "*",
                             "detail": f"no spec operation under {args.prefix}; the spec found does not cover the scoped surface"})
    compared = [o for o in spec_ops if not excluded(o["path"])]  # excluded operations stay in the inventory but never drive drift
    excluded_ops = [o for o in spec_ops if excluded(o["path"])]  # code often omits the mount prefix, so match excluded ops by suffix too
    literal = lambda path: any(seg and not seg.startswith("{") for seg in path.split("/"))  # a bare /{id} suffix-matches nearly anything
    mount_of = lambda path: literal(path) and any(e.rstrip("/").endswith(path.rstrip("/")) for e in args.exclude)  # code mounts under a prefix the spec omits: /mcp for --exclude /api/v1/mcp
    code_routes = [r for r in code_routes if not (mount_of(r["path"]) or literal(r["path"]) and any(o["method"] == r["method"] and same_route(o["path"], r["path"]) for o in excluded_ops))
                   or any(o["method"] == r["method"] and same_route(o["path"], r["path"]) for o in compared)]  # a route a kept op documents stays, even under an excluded mount
    if spec_ops and not compared:  # every spec operation is excluded: remaining code routes are undocumented, not "no spec"
        findings += [{"kind": "undocumented-route", "id": f"{r['method']} {r['path']}", "file": r["file"],
                      "detail": "route exists in code but not in the OpenAPI spec"} for r in code_routes]
    else:
        drift(compared, code_routes, findings)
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
