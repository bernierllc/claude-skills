#!/usr/bin/env python3
"""Check that every plan file carries a valid label, an owner, and a ROADMAP link.

Usage:
  check-plan-labels.py            check the whole working tree (CI runs this)
  check-plan-labels.py --staged   check the tree the commit will produce, read from the git index (pre-commit)
  check-plan-labels.py --report   print counts per rule and exit 0 (sweeps use it to measure)
  check-plan-labels.py --enable   write the enforce marker that makes the pre-commit hook block, only when the
                                  whole tree checks clean; commit the marker it names

Exit codes: 0 clean, 1 violations, 2 the check itself failed (unreadable file, bad flag, git error), so a crash
never reads as clean. Python 3.9+, stdlib only. Run from the repo root.
"""
from __future__ import annotations

import os
import posixpath
import re
import stat
import subprocess
import sys
from collections import Counter

RULES = ("status", "owner", "done", "listed", "label-location", "pseudo-label", "allow-reason")
STATUSES = ("approved", "future", "backlog", "done", "superseded")
REFERENCE_SUFFIXES = ("-spec.md", "-inventory.md", "-notes.md")
NOT_PLANS = ("ROADMAP.md", "README.md")

# CommonMark fences, matching tools' planning-graph linesOf (notion-sync-check): open at a run of 3+ backticks or
# tildes (a backtick fence's info string has no backtick); close only at a run of the same character, at least as
# long, with nothing after it.
OPEN_FENCE = re.compile(r"^\s*(`{3,}|~{3,})(.*)$")
CLOSE_FENCE = re.compile(r"^\s*(`{3,}|~{3,})[ \t]*$")
ENFORCE_MARKER = ".claude/skills/plan-labels/enforce"  # committed opt-in: the pre-commit hook blocks only when present
SKIP_DIRS = ("archive", "completed", "node_modules")  # archived plans are out of scope; node_modules is never a plan
HEADING = re.compile(r"^\s{0,3}(#{1,6})\s+(.*?)\s*#*\s*$")
OPEN_TASK = re.compile(r"^\s*([-*+]|\d+[.)])\s+\[ \]")
LIST_ITEM = re.compile(r"^\s*(?:[-*+]|\d+[.)])\s+(.*)$")
LINK = re.compile(r"\]\(\s*<?([^)\s>]+)>?(?:\s+\"[^\"]*\")?\s*\)")
STATUS_LINE = re.compile(r"^\s*(?:[-*+]\s+)?(?:\*\*|__)?(Status|Priority)(?:\*\*|__)?\s*:(.*)$", re.IGNORECASE)
W0, W1 = r"(?<![A-Za-z0-9])", r"(?![A-Za-z0-9])"  # like \b, but `_` is a boundary: `__Backlog__` is bold markdown
PARK_WORD = re.compile(W0 + r"(future|backlog)" + W1, re.IGNORECASE)
PARK_SUFFIX = re.compile(r"\((future|backlog)\)", re.IGNORECASE)
BOLD_PARK = re.compile(r"^\s*(?:#{1,6}\s+|(?:[-*+]|\d+[.)])\s+)?(?:\*\*|__)\s*(future|backlog)" + W1, re.IGNORECASE)
PSEUDO = re.compile(W0 + r"(?:later|tier\s*\d+|scheduling\s+pending|ready\s+to\s+begin)" + W1, re.IGNORECASE)
ALLOW = re.compile(r"<!--\s*plan-labels:\s*allow\b(.*?)-->", re.IGNORECASE)
LEAD_SEP = re.compile(r":\s|\s[—–-]\s")


class CheckError(Exception):
    """The check could not run (exit 2)."""


# ---------- trees: where file contents come from ----------

class WorkTree:
    """The working tree under the current directory: the files Git tracks or would track (untracked but not ignored),
    minus tracked files deleted from disk. Ignored build output such as a generated docs/**/dist is never a plan."""

    def __init__(self, root: str):
        self.root = root
        roots = ("plans", ".plans", "docs", "packages")
        # Excluding the skipped dirs in the pathspec keeps git from opening them, so an unreadable node_modules is no
        # error while any other unreadable directory is (strict).
        skip = [f":(exclude,glob)**/{d}/**" for d in SKIP_DIRS]
        listed = names(git("ls-files", "-z", "--cached", "--others", "--exclude-standard", "--", *roots, *skip, strict=True))
        self.files = set()
        linked: dict[str, bool] = {}
        for p in listed:
            parts = p.split("/")
            if any(d in SKIP_DIRS for d in parts[:-1]):
                continue
            try:
                # A cached path under a directory replaced by a symlink would read outside the checkout: skip it, as a
                # walk that never follows directory links does.
                if any(self._is_link("/".join(parts[:i]), linked) for i in range(1, len(parts))):
                    continue
                if stat.S_ISDIR(os.lstat(os.path.join(root, p)).st_mode):
                    continue  # a tracked file replaced by a directory: the listing has its contents instead
            except (FileNotFoundError, NotADirectoryError):
                continue  # tracked but deleted from disk
            except OSError as e:  # git's own --deleted reads EACCES as deleted; an unreadable plan must never pass clean
                raise CheckError(f"cannot list {p}: {e.strerror}") from e
            self.files.add(p)

    def _is_link(self, d: str, seen: dict[str, bool]) -> bool:
        if d not in seen:
            seen[d] = os.path.islink(os.path.join(self.root, d))
        return seen[d]

    def exists(self, path: str) -> bool:
        return path in self.files or os.path.isfile(os.path.join(self.root, path))

    def read(self, path: str) -> str:
        try:
            with open(os.path.join(self.root, path), encoding="utf-8") as f:
                return f.read()
        except (OSError, UnicodeDecodeError) as e:
            raise CheckError(f"cannot read {path}: {e}") from e


# The hook unsets the same pathspec variables, so the exclude magic below means what it says.
GIT_ENV = {k: v for k, v in os.environ.items() if k not in ("GIT_LITERAL_PATHSPECS", "GIT_GLOB_PATHSPECS", "GIT_NOGLOB_PATHSPECS", "GIT_ICASE_PATHSPECS")}
GIT_ENV["GIT_NO_REPLACE_OBJECTS"] = "1"
# Untranslated diagnostics: the partial-listing check below matches git's English warning.
GIT_ENV["LC_ALL"] = "C"


def git(*args: str, input: bytes | None = None, strict: bool = False) -> bytes:
    try:
        # Replace refs would let a local ref swap what is read; the hook sets the same variable for its own calls.
        p = subprocess.run(["git", *args], input=input, capture_output=True, env=GIT_ENV)
    except OSError as e:
        raise CheckError(f"cannot run git: {e}") from e
    if p.returncode != 0:
        raise CheckError(f"git {' '.join(args)} failed: {p.stderr.decode(errors='replace').strip()}")
    err = p.stderr.decode(errors="replace")
    if strict and any(line.startswith("warning: could not open directory ") for line in err.splitlines()):
        # ls-files exits 0 after skipping an unreadable directory: a partial listing must never pass clean. Other stderr
        # (GIT_TRACE output, a refused .gitignore symlink) leaves the listing complete, so it is not an error.
        raise CheckError(f"cannot list everything: git {' '.join(args)}: {err.strip()}")
    return p.stdout


def names(out: bytes) -> set[str]:
    """NUL-separated git paths. A path git stores as raw bytes that are not UTF-8 is kept (surrogateescape), never an
    error: a repo may hold such a file anywhere, so it must not stop a commit that touches no plan. A name under a
    scan root is still checked like any other path."""
    return {p for p in out.decode("utf-8", errors="surrogateescape").split("\0") if p}


class IndexTree:
    """The tree the next commit will produce, as one tree id from `git write-tree` (an intent-to-add entry is not in
    it). Paths, contents and the set of touched paths all come from that id and the HEAD tree id resolved beside it, so
    an index change while the check runs cannot make them disagree."""

    def __init__(self):
        self.tree = git("write-tree").decode().strip()
        self.base = head_tree()
        self.files = names(git("ls-tree", "-r", "-z", "--name-only", self.tree))
        self._cache: dict[str, str] = {}

    def exists(self, path: str) -> bool:
        return path in self.files

    def read(self, path: str) -> str:
        if path not in self._cache:
            self._cache[path] = blob(f"{self.tree}:{path}")
        return self._cache[path]

    def changed(self) -> set[str]:
        """Paths that differ between the HEAD tree and this tree."""
        return names(git("diff-tree", "-r", "--name-only", "--no-renames", "-z", self.base, self.tree))

    def base_version(self, path: str) -> str | None:
        """The HEAD tree's copy of `path`, or None when it has none. A git failure raises, so a read error never looks
        like an absent file."""
        if path not in names(git("ls-tree", "--name-only", "-z", self.base, "--", path)):
            return None
        return universal_newlines(git("show", f"{self.base}:{path}").decode("utf-8", errors="replace"))


def universal_newlines(text: str) -> str:
    """CRLF and lone CR as LF: what open() already does for working-tree reads, so --staged parses the same."""
    return text.replace("\r\n", "\n").replace("\r", "\n")


def blob(spec: str) -> str:
    try:
        return universal_newlines(git("show", spec).decode("utf-8"))
    except UnicodeDecodeError as e:
        raise CheckError(f"cannot read {spec}: {e}") from e


def head_tree() -> str:
    """The id of HEAD's tree, or of the empty tree when HEAD is a genuinely unborn branch. A HEAD that does not resolve
    for any other reason raises, so a read error is never treated as an empty history."""
    try:
        unborn = subprocess.run(["git", "rev-parse", "-q", "--verify", "HEAD"], capture_output=True)
    except OSError as e:
        raise CheckError(f"cannot run git: {e}") from e
    if unborn.returncode == 1:
        # `rev-parse -q --verify` also exits 1 for a ref it cannot read, so unborn is proven, not assumed: HEAD names a
        # branch that no ref store lists and that has no file either.
        sym = subprocess.run(["git", "symbolic-ref", "-q", "HEAD"], capture_output=True)
        name = sym.stdout.decode().strip()
        if sym.returncode == 0 and name and not git("for-each-ref", "--format=%(refname)", name).strip():
            ref_path = git("rev-parse", "--git-path", name).decode().strip()
            if not os.path.lexists(ref_path):
                return git("hash-object", "-t", "tree", "--stdin", input=b"").decode().strip()
        raise CheckError("HEAD does not resolve to a commit, but it is not an unborn branch either; refusing to treat it as empty")
    if unborn.returncode != 0:
        raise CheckError(f"git rev-parse HEAD failed: {unborn.stderr.decode(errors='replace').strip()}")
    return git("rev-parse", "HEAD^{tree}").decode().strip()


# ---------- classification ----------

def plans_root(path: str) -> str | None:
    """The scan-root directory holding `path`, or None when the path is outside every scan root or archived."""
    parts = path.split("/")
    if any(d in SKIP_DIRS for d in parts[:-1]):
        return None
    if len(parts) >= 2 and parts[0] in ("plans", ".plans"):
        return parts[0]
    if len(parts) >= 4 and parts[0] == "packages" and parts[2] == "plans":
        return "/".join(parts[:3])
    if parts[0] == "docs" and "plans" in parts[1:-1]:
        return "/".join(parts[: parts.index("plans", 1) + 1])
    return None


def frontmatter(text: str) -> tuple[dict[str, object] | None, int]:
    """(fields, body start line index). The small subset the incumbents read: `key: scalar` and `key: [a, b]`."""
    lines = text.lstrip("﻿").split("\n")
    if not lines or lines[0].strip() != "---":
        return None, 0
    fields: dict[str, object] = {}
    for i in range(1, len(lines)):
        line = lines[i]
        if line.strip() == "---":
            return fields, i + 1
        m = re.match(r"^([A-Za-z0-9_-]+)\s*:\s*(.*?)\s*$", line)
        if not m:
            continue
        key, val = m.group(1), m.group(2)
        if val.startswith("[") and val.endswith("]"):
            fields[key] = [unquote(v) for v in val[1:-1].split(",") if v.strip()]
        else:
            fields[key] = unquote(val)
    return None, 0  # unterminated: no frontmatter


def unquote(v: str) -> str:
    v = re.sub(r"\s+#.*$", "", ALLOW.sub("", v).strip())
    return v[1:-1] if len(v) >= 2 and v[0] == v[-1] and v[0] in "'\"" else v


def kind(path: str, text: str) -> str:
    """'roadmap', 'readme', 'reference' or 'plan'."""
    name = path.rsplit("/", 1)[-1]
    if name == "ROADMAP.md":
        return "roadmap"
    if name == "README.md":
        return "readme"
    if name.endswith(REFERENCE_SUFFIXES):
        return "reference"
    fm, _ = frontmatter(text)
    if fm is not None and str(fm.get("kind", "")).lower() == "reference":
        return "reference"
    return "plan"


def body_lines(text: str):
    """(line number, line) for every line after the frontmatter that is outside a fenced code block."""
    _, start = frontmatter(text)
    lines = text.lstrip("﻿").split("\n")
    fence = None  # the opening run, e.g. "````"
    for i in range(start, len(lines)):
        line = lines[i]
        if fence:
            m = CLOSE_FENCE.match(line)
            if m and m.group(1)[0] == fence[0] and len(m.group(1)) >= len(fence):
                fence = None
            continue
        m = OPEN_FENCE.match(line)
        if m and not (m.group(1)[0] == "`" and "`" in m.group(2)):
            fence = m.group(1)
            continue
        yield i + 1, line


def links(text: str, src: str) -> list[tuple[int, str]]:
    """(line, repo-relative target) for every relative .md link outside fences."""
    out = []
    base = posixpath.dirname(src)
    for n, line in body_lines(text):
        for m in LINK.finditer(line):
            target = m.group(1).split("#", 1)[0]
            if not target or "://" in target or target.startswith(("/", "mailto:")) or not target.endswith(".md"):
                continue
            out.append((n, posixpath.normpath(posixpath.join(base, target))))
    return out


# ---------- the check ----------

class Result:
    def __init__(self):
        self.violations: list[tuple[str, int, str, str, frozenset]] = []  # path, line, rule, message, subjects
        self.allowed: list[str] = []

    def add(self, path: str, line: int, rule: str, msg: str, *subjects: str) -> None:
        self.violations.append((path, line, rule, msg, frozenset((path, *subjects))))


def allow_state(line: str, path: str, n: int, res: Result) -> bool:
    """True when the line carries a valid allow comment (it is exempt). An allow with no reason is a violation."""
    m = ALLOW.search(line)
    if not m:
        return False
    reason = m.group(1).strip()
    if not reason:
        res.add(path, n, "allow-reason", "`plan-labels: allow` needs a reason. Fix: write "
                "`<!-- plan-labels: allow <why this line is not a label> -->`")
        return False
    res.allowed.append(f"{path}:{n}: {reason}")
    return True


def check_pseudo(path: str, n: int, where: str, text: str, res: Result) -> None:
    m = PSEUDO.search(text)
    if m:
        res.add(path, n, "pseudo-label", f"'{m.group(0)}' in a {where} is not a label. Fix: use `status: future` or "
                "`status: backlog` in the frontmatter, or a `(Future)`/`(Backlog)` heading suffix")


def list_lead(item: str) -> str:
    """The lead text of a list item: up to the first ': ' or ' — ' separator, link text kept, link URLs dropped."""
    text = LINK.sub("]", item)
    start = text.index("]") + 1 if text.startswith("[") and "]" in text else 0
    m = LEAD_SEP.search(text, start)
    return text[: m.start()] if m else text


def check_doc(tree, path: str, text: str, k: str, res: Result) -> None:
    fm, _ = frontmatter(text)
    if k == "plan":
        status = str(fm.get("status", "")).strip() if fm is not None else ""
        if fm is None:
            res.add(path, 1, "status", "no YAML frontmatter. Fix: open the file with `---` / `status: <"
                    + "|".join(STATUSES) + ">` / `owner: <role or team>` / `---`")
        elif status not in STATUSES:
            res.add(path, 1, "status", f"`status: {status or '(missing)'}` is not one of {', '.join(STATUSES)}. Fix: set "
                    "one; `future` or `backlog` parks the whole plan")
        owner = fm.get("owner", "") if fm is not None else ""
        if not any(str(o).strip() for o in (owner if isinstance(owner, list) else [owner])):
            res.add(path, 1, "owner", "no `owner:` in the frontmatter. Fix: name the owning role or team")
        if status in ("done", "superseded"):
            for n, line in body_lines(text):
                if OPEN_TASK.match(line):
                    res.add(path, n, "done", f"`status: {status}` but this task is still open. Fix: check it off, "
                            "drop it, or set the status back to `approved`")
        if status == "superseded":
            by = str(fm.get("superseded_by", "")).strip()
            cands = (posixpath.normpath(posixpath.join(posixpath.dirname(path), by)), posixpath.normpath(by))
            if not by or not any(tree.exists(c) for c in cands):
                res.add(path, 1, "done", f"`status: superseded` needs `superseded_by:` naming a file that exists "
                        f"(got '{by or '(missing)'}'). Fix: point it at the successor plan")
    if fm is not None and k in ("plan", "roadmap"):
        _, end = frontmatter(text)
        for n, line in enumerate(text.lstrip("\ufeff").split("\n")[1:end - 1], start=2):
            m = re.match(r"^([A-Za-z0-9_-]+)\s*:(.*)$", line)
            if m and not allow_state(line, path, n, res):
                check_pseudo(path, n, f"frontmatter value (`{m.group(1)}`)", m.group(2), res)
    if k not in ("plan", "roadmap"):
        return
    for n, line in body_lines(text):
        if allow_state(line, path, n, res):
            continue
        h = HEADING.match(line)
        if h:
            heading = ALLOW.sub("", h.group(2)).strip()
            if k == "plan":
                suffix = re.search(r"\((future|backlog)\)\s*$", heading, re.IGNORECASE)
                mid = PARK_SUFFIX.search(heading[: suffix.start()] if suffix else heading)
                if mid:
                    res.add(path, n, "label-location", f"'{mid.group(0)}' mid-heading. Fix: move it to the end of "
                            "the step heading")
            check_pseudo(path, n, "heading", heading, res)
        s = STATUS_LINE.match(line)
        if s:
            if k == "plan" and s.group(1).lower() == "status" and PARK_WORD.search(s.group(2)):
                res.add(path, n, "label-location", "a Future/Backlog label in a body `Status:` line. Fix: park the "
                        "plan with `status:` in the frontmatter, or a step with a `(Future)`/`(Backlog)` heading suffix")
            check_pseudo(path, n, f"`{s.group(1)}:` line", s.group(2), res)
        if k == "plan" and BOLD_PARK.match(line):
            res.add(path, n, "label-location", "a bold Future/Backlog prefix. Fix: park the step with a "
                    "`(Future)`/`(Backlog)` suffix on its heading, or the plan with `status:` in the frontmatter")
        if k == "roadmap":
            li = LIST_ITEM.match(line)
            if li and not h:
                check_pseudo(path, n, "ROADMAP list item's lead text", list_lead(li.group(1)), res)


def check_roadmap(tree, path: str, text: str, docs: dict[str, tuple[str, str]], res: Result) -> None:
    """Rule 4 (every relative .md link resolves) and rule 5 (a Future/Backlog section lists only plans that say so)."""
    section: set[str] = set()
    stack: list[tuple[int, set[str]]] = []  # (heading level, park words); a deeper heading stays inside its parent
    line_of: dict[int, list[str]] = {}
    for n, t in links(text, path):
        line_of.setdefault(n, []).append(t)
    for n, line in body_lines(text):
        h = HEADING.match(line)
        if h:
            level = len(h.group(1))
            while stack and stack[-1][0] >= level:
                stack.pop()
            stack.append((level, {w.lower() for w in PARK_WORD.findall(h.group(2))}))
            section = set().union(*(s for _, s in stack))
            continue
        for target in line_of.get(n, []):
            if not tree.exists(target):
                res.add(path, n, "listed", f"link to {target} does not resolve. Fix: correct the link or remove the "
                        "entry", target)
                continue
            if section and target in docs and docs[target][0] == "plan":
                fm, _ = frontmatter(docs[target][1])
                status = str((fm or {}).get("status", "")).strip()
                if status not in section and not ALLOW.search(line):
                    res.add(path, n, "label-location", f"{target} sits under a {'/'.join(sorted(section)).title()} "
                            f"section but its frontmatter says `status: {status or '(missing)'}`. Fix: the ROADMAP "
                            "follows the plan file: move the entry, or change the plan's status", target)


def run(tree, staged: bool) -> Result:
    res = Result()
    docs: dict[str, tuple[str, str]] = {}  # path -> (kind, text)
    for path in sorted(tree.files):
        if path.endswith(".md") and plans_root(path):
            text = tree.read(path)
            docs[path] = (kind(path, text), text)
    roadmaps = [p for p, (k, _) in docs.items() if k == "roadmap"]
    linked_by_roadmap: dict[str, set[str]] = {}
    linked_by_plan: set[str] = set()
    for p, (k, text) in docs.items():
        for _, t in links(text, p):
            if k == "roadmap":
                linked_by_roadmap.setdefault(t, set()).add(p)
            elif k == "plan":
                linked_by_plan.add(t)
    for p, (k, text) in docs.items():
        check_doc(tree, p, text, k, res)
        if k == "plan":
            own = plans_root(p) + "/ROADMAP.md"
            cands = [own] if own in docs else [r for r in ("plans/ROADMAP.md", ".plans/ROADMAP.md") if r in docs]
            if not cands:
                res.add(p, 1, "listed", f"no ROADMAP.md for this plan. Fix: create {own} and link the plan from it")
            elif not linked_by_roadmap.get(p, set()) & set(cands):
                res.add(p, 1, "listed", f"not linked from {' or '.join(cands)}. Fix: add a link to it there", *cands)
        elif k == "reference" and p not in linked_by_roadmap and p not in linked_by_plan:
            res.add(p, 1, "listed", "reference document is linked from no plan or ROADMAP. Fix: link it from the "
                    "plan it supports")
    for r in roadmaps:
        check_roadmap(tree, r, docs[r][1], docs, res)
    if staged:
        scope = staged_scope(docs, tree)
        res.violations = [v for v in res.violations if v[4] & scope]
        res.allowed = [a for a in res.allowed if a.split(":", 1)[0] in scope]
    return res


def staged_scope(docs: dict[str, tuple[str, str]], tree: IndexTree) -> set[str]:
    """Paths the commit touches, plus every doc linked from the HEAD or commit-tree version of a touched ROADMAP or
    plan: a ROADMAP-only commit that drops an unchanged plan's only link is still caught."""
    changed = tree.changed()
    scope = set(changed)
    for p in changed:
        if not (p.endswith(".md") and plans_root(p)):
            continue
        for text in (docs.get(p, ("", None))[1], tree.base_version(p)):
            if text is not None and kind(p, text) in ("roadmap", "plan"):
                scope.update(t for _, t in links(text, p))
    return scope


def touches_scan_root(tree: IndexTree) -> bool:
    return any(plans_root(p) for p in tree.changed())


def enable(res: Result) -> int:
    """Write the enforce marker, but only on a clean whole tree: enforcing over an unclean baseline blocks every
    commit that touches a plan."""
    if res.violations:
        for path, n, rule, msg, _ in sorted(res.violations):
            print(f"{path}:{n}: [{rule}] {msg}")
        print(f"plan-labels: not enabled: {len(res.violations)} violation(s). Fix them until --report reads 0, "
              "then rerun --enable.", file=sys.stderr)
        return 1
    try:
        ign = subprocess.run(["git", "check-ignore", "-q", "--no-index", ENFORCE_MARKER], capture_output=True)
        if ign.returncode not in (0, 1):
            raise CheckError(f"git check-ignore failed: {ign.stderr.decode(errors='replace').strip()}")
        if ign.returncode == 0:
            raise CheckError(f"{ENFORCE_MARKER} is ignored by git, so it could not be committed. "
                             f"`git check-ignore -v --no-index {ENFORCE_MARKER}` names the rule")
        os.makedirs(os.path.dirname(ENFORCE_MARKER), exist_ok=True)
        with open(ENFORCE_MARKER, "w", encoding="utf-8") as f:
            f.write("plan-labels: the pre-commit hook blocks plan-label violations while this file is committed.\n")
    except (CheckError, OSError) as e:
        print(f"check-plan-labels: error: {e}", file=sys.stderr)
        return 2
    print(f"plan-labels: enabled. Commit {ENFORCE_MARKER}; from then on the pre-commit hook blocks violations.")
    return 0


def main(argv: list[str]) -> int:
    flags = set(argv)
    unknown = flags - {"--staged", "--report", "--enable"}
    if unknown or len(argv) != len(flags) or ("--enable" in flags and len(flags) > 1):
        print(f"check-plan-labels: unknown or repeated argument(s): {' '.join(sorted(unknown) or argv)}\n{__doc__}",
              file=sys.stderr)
        return 2
    staged = "--staged" in flags
    try:
        # --show-toplevel fails inside .git and in a bare repo, and names the worktree even when GIT_DIR/GIT_WORK_TREE
        # point elsewhere, where --show-prefix would be empty.
        # Only git's final newline is removed: a directory name may end in a space.
        top = git("rev-parse", "--show-toplevel").decode().removesuffix("\n")
        # The same question with GIT_DIR/GIT_WORK_TREE/GIT_COMMON_DIR cleared: a lone GIT_DIR makes the cwd the "worktree"
        # of some other repository, and the two answers then differ.
        clean = {k: v for k, v in os.environ.items() if k not in ("GIT_DIR", "GIT_WORK_TREE", "GIT_COMMON_DIR")}
        def ask(env: dict[str, str], opt: str) -> str | None:
            r = subprocess.run(["git", "rev-parse", opt], capture_output=True, env=env)
            return r.stdout.decode().removesuffix("\n") if r.returncode == 0 else None
        gdir = git("rev-parse", "--absolute-git-dir").decode().removesuffix("\n")
        if not top or ask(clean, "--show-toplevel") != top or ask(clean, "--absolute-git-dir") != gdir \
                or os.path.realpath(top) != os.path.realpath(os.getcwd()):
            raise CheckError("run this from the repository root: from anywhere else it would see only part of the tree "
                             "or another tree (and --enable would write the marker in the wrong place)")
        if staged:
            tree = IndexTree()
            if not touches_scan_root(tree):
                return 0
        else:
            tree = WorkTree(os.getcwd())
        res = run(tree, staged)
    except CheckError as e:
        print(f"check-plan-labels: error: {e}", file=sys.stderr)
        return 2
    plans = sum(1 for p in tree.files if p.endswith(".md") and plans_root(p))
    if "--enable" in flags:
        return enable(res)
    if "--report" in flags:
        counts = Counter(v[2] for v in res.violations)
        print(f"plan-labels report: {plans} markdown files under scan roots, {len(res.violations)} violations")
        for rule in RULES:
            print(f"  {rule}: {counts.get(rule, 0)}")
        for a in res.allowed:
            print(f"  allowed: {a}")
        return 0
    for path, n, rule, msg, _ in sorted(res.violations):
        print(f"{path}:{n}: [{rule}] {msg}")
    for a in res.allowed:
        print(f"allowed: {a}")
    if res.violations:
        print(f"plan-labels: {len(res.violations)} violation(s). Rules: see the plan-labels skill's SKILL.md.",
              file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
