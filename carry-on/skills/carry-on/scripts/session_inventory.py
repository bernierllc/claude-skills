#!/usr/bin/env python3
"""
session_inventory.py: what is open RIGHT NOW in a project, measured, before a session hands off.

Part of the carry-on skill. Read-only: it runs git, optional ledger verifiers and an optional
review-status tool, and reports. It never stages, commits, pushes, deletes, prunes or edits
anything, and it always exits 0 unless it cannot run at all (no config, bad config). It is a
report, not a gate; the carry-on skill decides what to do with it.

WHAT IT MEASURES (each section runs only if the config enables it)
  1. git, main checkout: uncommitted files grouped by area, main vs the remote, stashes.
  2. git, every `git worktree list` entry: uncommitted files, HEAD on main or not, prunable.
  3. Branches with commits not on main, and whether the SERVER has them (`git ls-remote`,
     not cached remote refs).
  4. Build/test processes running on this machine (they may belong to another session).
  5. Review status: a status command's output, and items in a status file whose next owner
     is the agent or the human (format: "## Live items" sections with "### <item>" entries and
     "- **Next owner:** ..." lines; see README).
  6. Release gate: an unforget-style verifier (`verify_ledger.py`, JSON with ship_ready and
     this_open) on each gate ledger, plus extra checks that print a value to compare.
  7. Ledger rows changed today: each ledger against its baseline backup (see BASELINE).
  8. Coverage hints: for each worktree or branch with open work, whether its name appears in
     the newest plan, the newest continuation block, or any configured source file.

WHAT IT DOES NOT MEASURE (say so in a handoff; silence reads as clean)
  - Whose a running process is: names say "a build is running", not which session started it.
  - Half-written files: only the session that was writing them knows.
  - Coverage hints are NAME MENTIONS, not proof that the work is described there.
  - Gitignored files never show in `git status`.
  - Whether a detached worktree's HEAD is on the server (it is checked against local main and
    cached remote refs only; branches ARE checked against the server).

BASELINE for "rows changed today"
  Ledgers are often gitignored, so there may be no history to diff. The convention this
  assumes: a session copies `<ledger>.bak-<something>` before editing. The baseline is the
  EARLIEST backup made today (by file time, or a YYYY-MM-DD / YYYYMMDD date in its name): the
  ledger as it stood before today's first recorded edit. With no backup today, the newest
  earlier backup is used and the report says so. An edit made today BEFORE the first backup is
  invisible. `--baseline newest` compares against the newest backup instead.

CONFIG (JSON; see config.example.json). Found in this order:
  --config PATH, then $CARRY_ON_CONFIG, then the first `.carry-on.json` or `.claude/carry-on.json`
  walking up from the current directory. Relative paths in the config resolve against the
  config file's own folder.

USAGE
  python3 session_inventory.py                  # human summary
  python3 session_inventory.py --json           # machine-readable
  python3 session_inventory.py --baseline newest
  python3 session_inventory.py --no-gate        # skip the gate checks (fast)
  python3 session_inventory.py --untracked-list WORKTREE --out LIST [--keep FOLDER ...]
      # the NUL-separated list of a worktree's new files to save, filtered by the SAME noise
      # pattern the report uses, and a summary of every file left out, by folder. Exit 1 if git
      # cannot list the worktree. The carry-on skill's step 3 builds its saved copy from this.
"""

import argparse
import datetime as dt
import glob as globmod
import json
import os
import re
import subprocess
import sys
from pathlib import Path

TODAY = dt.date.today()

DEFAULT_NOISE = r"(^|/)(build|DerivedData|\.build|node_modules|\.claude|dist|\.venv)/$|\.log$|(^|/)\.DS_Store$"
DEFAULT_EXECS = ["xcodebuild", "xctest", "simctl", "devicectl", "xcresulttool", "pytest", "unittest", "jest", "vitest",
                 "gradle", "cargo"]
DEFAULT_AREA_DEPTH2 = ["Sources", "Tests", "src", "lib", "tests", "app", "packages"]
# Hand-off limits, measured from a takeover baseline.
# A session's baseline is its first get_usage reading after it has read what its brief or continuation
# says to read first. It hands off at an item boundary once its work since then passes the
# "after takeover" figure, and mid-item past the absolute hard ceiling, whichever comes first. The
# Crew Chief coordinator skill (named Orchestrator until 12/06/2026) uses the same keys and defaults.
DEFAULT_SUCCESSOR_AFTER_TAKEOVER_TOKENS = 250_000
DEFAULT_SUCCESSOR_HARD_CEILING_TOKENS = 650_000
DEFAULT_COORDINATOR_AFTER_TAKEOVER_TOKENS = 500_000
DEFAULT_COORDINATOR_HARD_CEILING_TOKENS = 850_000
# Before 11/25/2026 the soft limit was an absolute context size under this key. It is still read, as
# the "after takeover" figure, when the new key is absent.
DEPRECATED_SUCCESSOR_AT_CONTEXT_TOKENS = "successor_at_context_tokens"
HANDOFF_KEYS = (
    # (key, default, role, kind)
    ("successor_after_takeover_tokens", DEFAULT_SUCCESSOR_AFTER_TAKEOVER_TOKENS, "worker", "after_takeover"),
    ("successor_hard_ceiling_tokens", DEFAULT_SUCCESSOR_HARD_CEILING_TOKENS, "worker", "hard_ceiling"),
    ("coordinator_successor_after_takeover_tokens", DEFAULT_COORDINATOR_AFTER_TAKEOVER_TOKENS, "coordinator",
     "after_takeover"),
    ("coordinator_successor_hard_ceiling_tokens", DEFAULT_COORDINATOR_HARD_CEILING_TOKENS, "coordinator",
     "hard_ceiling"),
)
# A launched script's file extension, dropped before matching: `node …/vitest/vitest.mjs` is vitest.
SCRIPT_EXT_RE = re.compile(r"\.(m?js|cjs|py|rb)$")
SHELLS = {"zsh", "bash", "sh", "-zsh", "-bash", "fish"}
# Programs that run another program named in their arguments: `python3 -m pytest`, `npx jest`, `uv run pytest`.
LAUNCHER_RE = re.compile(r"^(python[\d.]*|Python|pypy[\d.]*|node|npx|pnpm|yarn|bun|bunx|uv|uvx|poetry|pipenv|hatch|env|ruby|bundle)$")
LAUNCHER_VERBS = {"run", "exec", "x", "dlx", "test"}


# ---------------------------------------------------------------- config

def _is_str_list(v):
    return isinstance(v, list) and all(isinstance(x, str) for x in v)


def _regex_problem(key, pattern, min_groups=0):
    try:
        rx = re.compile(pattern)
    except (re.error, TypeError) as e:
        return f"{key} is not a valid regex ({e})"
    if rx.groups < min_groups:
        return f"{key} needs a capture group: the value compared is group 1"
    return None


def _is_token_count(v):
    return v is None or (isinstance(v, int) and not isinstance(v, bool) and v > 0)


def handoff_limits(d):
    """({"worker": {...}, "coordinator": {...}}, notes). Each role's after-takeover figure and absolute
    hard ceiling in use, and the key each came from. The deprecated `successor_at_context_tokens` is
    read as the worker's after-takeover figure when `successor_after_takeover_tokens` is absent, with a
    note; the coordinator keys never fall back to the worker keys (their defaults are larger)."""
    limits = {"worker": {}, "coordinator": {}}
    notes = []
    for key, default, role, kind in HANDOFF_KEYS:
        value, source = d.get(key), key
        if value is None and key == "successor_after_takeover_tokens" \
                and d.get(DEPRECATED_SUCCESSOR_AT_CONTEXT_TOKENS) is not None:
            value, source = d[DEPRECATED_SUCCESSOR_AT_CONTEXT_TOKENS], DEPRECATED_SUCCESSOR_AT_CONTEXT_TOKENS
            notes.append(f"{DEPRECATED_SUCCESSOR_AT_CONTEXT_TOKENS} is deprecated: its {value:,} is now read as "
                         f"successor_after_takeover_tokens, counted from the session's takeover baseline "
                         f"instead of from zero. Rename the key to keep this value.")
        limits[role][kind] = default if value is None else value
        limits[role][f"{kind}_key"] = source if value is not None else f"{key} (default)"
    if d.get(DEPRECATED_SUCCESSOR_AT_CONTEXT_TOKENS) is not None and d.get("successor_after_takeover_tokens") is not None:
        notes.append(f"{DEPRECATED_SUCCESSOR_AT_CONTEXT_TOKENS} is deprecated and ignored: "
                     f"successor_after_takeover_tokens is set. Remove the old key.")
    return limits, notes


def break_even_lines(b, p):
    """The break-even report: one line, plus one more when --replies-left was given."""
    if p["baseline"] is None or p["context"] is None:
        return []
    caveat = ("Advice only: the hand-off points decide. Context growth is left out, and cached re-reads "
              "may count for less against usage limits (not measured), which would move this later")
    if b.get("replies_to_pay_back") is None:
        return [f"  break-even: none yet; context ({p['context']:,}) is not above the takeover cost "
                f"({p['baseline']:,}), so a fresh session saves nothing per reply. {caveat}"]
    L = [f"  break-even: a fresh session's takeover costs about {b['takeover']:,} (this session's baseline); "
         f"each reply here re-reads about {p['context']:,}, so starting fresh pays back after about "
         f"{b['replies_to_pay_back']:g} replies. {caveat}"]
    s = b.get("saving_with_replies_left")
    if s is not None:
        n = b["replies_left"]
        L.append(f"  with about {n} replies left: starting fresh "
                 + (f"saves about {s:,} tokens" if s > 0 else
                    f"costs about {-s:,} more tokens" if s < 0 else "costs the same"))
    return L


def handoff_point(limit, baseline=None, context=None):
    """Where a session hands off: at an item boundary once its
    context reaches baseline + after_takeover, mid-item at the hard ceiling, whichever comes first.
    Without a baseline the point is not computed (never estimated). With a context reading too, says
    which side of each line the session is on."""
    out = {"baseline": baseline, "context": context, "hand_off_at": None, "capped_by_ceiling": None,
           "work_since_baseline": None, "past_hand_off_point": None, "past_hard_ceiling": None}
    if baseline is not None:
        soft = baseline + limit["after_takeover"]
        out["hand_off_at"] = min(soft, limit["hard_ceiling"])
        out["capped_by_ceiling"] = soft >= limit["hard_ceiling"]
    if context is not None:
        out["past_hard_ceiling"] = context >= limit["hard_ceiling"]
        if baseline is not None:
            out["work_since_baseline"] = context - baseline
            out["past_hand_off_point"] = context >= out["hand_off_at"]
    return out


def break_even(baseline=None, context=None, replies_left=None):
    """Advice only: when starting a fresh session would cost less than continuing here.
    Every reply re-reads the whole context, so a reply here costs about `context` tokens and one in a
    fresh session about its takeover. The fresh session's takeover is estimated by this session's own
    baseline (measured, never guessed): it read about the same things to start. A fresh session pays
    back its takeover after takeover / (context - takeover) replies. Context growth is left out, which
    understates continuing's cost; cached re-reads may count for less against plan limits (not
    measured), which overstates it. The hand-off points still decide; this line only advises."""
    out = {"takeover": baseline, "replies_to_pay_back": None, "saving_with_replies_left": None,
           "replies_left": replies_left}
    if baseline is None or context is None or baseline <= 0:
        return out
    per_reply = context - baseline
    if per_reply <= 0:
        return out
    out["replies_to_pay_back"] = round(baseline / per_reply, 1)
    if replies_left is not None:
        out["saving_with_replies_left"] = replies_left * per_reply - baseline
    return out


def handoff_section(d, role, baseline=None, context=None, replies_left=None):
    limits, notes = handoff_limits(d)
    return {"role": role, "limits": limits, "notes": notes,
            "this_session": handoff_point(limits[role], baseline, context),
            "break_even": break_even(baseline, context, replies_left)}


def config_problems(d):
    """Mistakes in the optional sections that would otherwise crash a run partway (a traceback, exit 1)
    instead of being reported as a bad config (exit 2)."""
    p = []
    if "git_root" not in d:
        p.append('config needs "git_root"')
    if d.get("untracked_noise_regex") is not None:
        p.append(_regex_problem("untracked_noise_regex", d["untracked_noise_regex"]))
    led = d.get("ledgers") or {}
    if not isinstance(led, dict):
        p.append("ledgers must be an object")
        led = {}
    for k in ("gate", "diff"):
        if led.get(k) is not None and not _is_str_list(led[k]):
            p.append(f"ledgers.{k} must be a list of file names")
    if (led.get("verifier") and led.get("gate") or led.get("diff")) and not led.get("dir"):
        p.append("ledgers.dir is required when ledgers.verifier with ledgers.gate, or ledgers.diff, is set")
    extra = d.get("extra_gate_checks") or []
    if not isinstance(extra, list):
        p.append("extra_gate_checks must be a list")
        extra = []
    for i, c in enumerate(extra):
        where = f"extra_gate_checks[{i}]"
        if not isinstance(c, dict):
            p.append(f"{where} must be an object")
            continue
        if not isinstance(c.get("name"), str):
            p.append(f"{where}.name is required")
        if not (_is_str_list(c.get("command")) and c.get("command")):
            p.append(f"{where}.command must be a non-empty list of strings")
        if not isinstance(c.get("value_regex"), str):
            p.append(f"{where}.value_regex is required")
        else:
            p.append(_regex_problem(f"{where}.value_regex", c["value_regex"], min_groups=1))
        if c.get("show_lines_regex") is not None:
            p.append(_regex_problem(f"{where}.show_lines_regex", c["show_lines_regex"]))
    rev = d.get("reviews") or {}
    if rev.get("status_command") is not None and not (_is_str_list(rev["status_command"]) and rev["status_command"]):
        p.append("reviews.status_command must be a non-empty list of strings")
    for k in ("execs", "scripts", "ignore"):
        v = (d.get("processes") or {}).get(k)
        if v is not None and not _is_str_list(v):
            p.append(f"processes.{k} must be a list of strings")
    bad_counts = [k for k in [DEPRECATED_SUCCESSOR_AT_CONTEXT_TOKENS] + [k for k, *_ in HANDOFF_KEYS]
                  if d.get(k) is not None and not _is_token_count(d.get(k))]
    p.extend(f"{k} must be a whole number of tokens above 0" for k in bad_counts)
    if not bad_counts:
        limits, _ = handoff_limits(d)
        for role in ("worker", "coordinator"):
            lim = limits[role]
            if lim["hard_ceiling"] <= lim["after_takeover"]:
                p.append(f"{lim['hard_ceiling_key']} ({lim['hard_ceiling']:,}) must be above "
                         f"{lim['after_takeover_key']} ({lim['after_takeover']:,}): a session hands off at "
                         f"whichever comes first, so the ceiling would make every handoff a mid-item one")
    if d.get("coverage_sources") is not None and not isinstance(d["coverage_sources"], dict):
        p.append("coverage_sources must be an object of {label: path}")
    return [x for x in p if x]


class Config:
    def __init__(self, path):
        self.path = Path(path).resolve()
        self.base = self.path.parent
        self.d = json.loads(self.path.read_text(encoding="utf-8"))
        if not isinstance(self.d, dict):
            raise ValueError("config must be a JSON object")
        problems = config_problems(self.d)
        if problems:
            raise ValueError("; ".join(problems))

    def get(self, *keys, default=None):
        cur = self.d
        for k in keys:
            if not isinstance(cur, dict) or k not in cur:
                return default
            cur = cur[k]
        return cur

    def path_of(self, *keys):
        v = self.get(*keys)
        return self.resolve(v) if v else None

    def resolve(self, p):
        p = Path(os.path.expanduser(str(p)))
        return p if p.is_absolute() else (self.base / p).resolve()

    def command(self, *keys):
        """A command is a list of strings; elements that look like relative paths stay as given
        (they run in the command's cwd)."""
        return self.get(*keys)


def find_config(explicit):
    if explicit:
        return Path(explicit)
    env = os.environ.get("CARRY_ON_CONFIG")
    if env:
        return Path(env)
    here = Path.cwd().resolve()
    for d in [here, *here.parents]:
        for name in (".carry-on.json", ".claude/carry-on.json"):
            if (d / name).is_file():
                return d / name
    return None


# ---------------------------------------------------------------- helpers

def run(cmd, cwd=None, timeout=120, env=None):
    """Run a command; return (returncode, stdout, stderr). Never raises on failure."""
    try:
        p = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, timeout=timeout, env=env)
        return p.returncode, p.stdout, p.stderr
    except subprocess.TimeoutExpired:
        return 124, "", f"timed out after {timeout}s"
    except (FileNotFoundError, NotADirectoryError) as e:
        return 127, "", str(e)


def noise_folder(regex, path):
    """What makes `path` build or tool output, or None. The noise pattern is written for `git status`
    entries, where an untracked folder appears once with a trailing slash ("build/"); a file list names
    every file, so each folder above the file is tried the same way, then the file itself (for "\\.log$").
    Returns that folder ("Sources/build/") or "(by file name)"."""
    parts = path.rstrip("/").split("/")
    for i in range(1, len(parts) + (1 if path.endswith("/") else 0)):
        folder = "/".join(parts[:i]) + "/"
        if regex.search(folder):
            return folder
    if not path.endswith("/") and regex.search(path):
        return "(by file name)"
    return None


class Git:
    def __init__(self, cfg):
        self.root = cfg.resolve(cfg.get("git_root"))
        self.main = cfg.get("main_branch", default="main")
        self.remote = cfg.get("remote", default="origin")
        self.subdir = (cfg.get("subdir") or "").strip("/")
        self.depth2 = set(cfg.get("area_depth2", default=DEFAULT_AREA_DEPTH2))
        self.noise = re.compile(cfg.get("untracked_noise_regex", default=DEFAULT_NOISE))

    def __call__(self, *args, cwd=None, timeout=120):
        return run(["git", "-C", str(cwd or self.root), *args], timeout=timeout)

    def porcelain(self, cwd):
        # Default untracked mode: an untracked directory is ONE entry, not every file in it.
        rc, out, err = self("status", "--porcelain=v1", cwd=cwd, timeout=180)
        if rc != 0:
            return None, err.strip()
        files = []
        for line in out.splitlines():
            if len(line) < 4:
                continue
            code, path = line[:2], line[3:]
            if " -> " in path:
                path = path.split(" -> ", 1)[1]
            path = path.strip('"')
            files.append({"status": code.strip() or code, "path": path,
                          "noise": code == "??" and noise_folder(self.noise, path) is not None})
        return files, None

    def untracked(self, cwd, keep=()):
        """Every new (untracked, not ignored) file in a worktree, one entry per FILE, split into the files
        to save and the files left out as build or tool output. The same noise pattern the report uses
        decides; a `keep` folder overrides it. Returns (kept, left_out {folder: [paths]}, error)."""
        rc, out, err = self("ls-files", "--others", "--exclude-standard", "-z", cwd=cwd, timeout=180)
        if rc != 0:
            return None, None, (err.strip() or f"git ls-files exit {rc}")
        keep = [k.strip("/") for k in keep if k.strip("/")]
        kept, left = [], {}
        for p in (x for x in out.split("\0") if x):
            folder = noise_folder(self.noise, p)
            if folder is None or any(p == k or p.startswith(k + "/") for k in keep):
                kept.append(p)
            else:
                left.setdefault(folder, []).append(p)
        return kept, left, None


    def area(self, path):
        parts = path.split("/")
        if self.subdir and parts[0] == self.subdir and len(parts) > 1:
            parts = parts[1:]
        if len(parts) > 2 and parts[0] in self.depth2:
            return "/".join(parts[:2])
        return parts[0] if len(parts) > 1 else "(top level)"

    def is_ancestor(self, commit):
        rc, _, _ = self("merge-base", "--is-ancestor", commit, self.main)
        return rc == 0

    def count(self, rev_range):
        """Commits in a range, or None when git cannot answer (a missing ref, a typo'd branch name).
        Never 0 on failure: a failed count must read as UNKNOWN, not as nothing open."""
        rc, out, _ = self("rev-list", "--count", rev_range)
        try:
            return int(out.strip()) if rc == 0 else None
        except ValueError:
            return None

    def main_exists(self):
        rc, _, _ = self("rev-parse", "--verify", "--quiet", f"refs/heads/{self.main}")
        return rc == 0

    def on_cached_remote(self, ref):
        rc, out, _ = self("branch", "-r", "--contains", ref)
        return bool(out.strip()) if rc == 0 else False

    def server_heads(self):
        env = dict(os.environ, GIT_TERMINAL_PROMPT="0")
        rc, out, err = run(["git", "-C", str(self.root), "ls-remote", "--heads", self.remote], timeout=30, env=env)
        if rc != 0:
            return None, ((err.strip().splitlines() or [f"ls-remote exit {rc}"])[0])[:200]
        heads = {}
        for line in out.splitlines():
            sha, _, ref = line.partition("\t")
            heads[ref.replace("refs/heads/", "")] = sha
        return heads, None


def real(files):
    return [f for f in (files or []) if not f.get("noise")]


def group(git, files):
    g = {}
    for f in files:
        g.setdefault(git.area(f["path"]), []).append(f)
    return g


# ---------------------------------------------------------------- git

def worktrees(git):
    _, out, _ = git("worktree", "list", "--porcelain")
    items, cur = [], {}
    for line in out.splitlines() + [""]:
        if not line:
            if cur:
                items.append(cur)
            cur = {}
            continue
        key, _, val = line.partition(" ")
        if key == "worktree":
            cur["path"] = val
        elif key == "HEAD":
            cur["head"] = val
        elif key == "branch":
            cur["branch"] = val.replace("refs/heads/", "")
        elif key == "detached":
            cur["detached"] = True
        elif key in ("prunable", "locked"):
            cur[key] = val or True
    return items


def branches(git, heads):
    _, out, _ = git("for-each-ref", "--format=%(refname:short)\t%(upstream:short)\t%(objectname:short)\t%(subject)", "refs/heads")
    res = []
    for line in out.splitlines():
        name, upstream, sha, subject = (line.split("\t") + ["", "", "", ""])[:4]
        if name == git.main:
            continue
        ahead = git.count(f"{git.main}..{name}")
        unpushed = git.count(f"{upstream}..{name}") if upstream else None
        _, full, _ = git("rev-parse", name)
        server = None if heads is None else ("same commit" if heads.get(name) == full.strip()
                                             else ("different commit" if name in heads else "absent"))
        res.append({"branch": name, "sha": sha, "subject": subject, "ahead_of_main": ahead,
                    "upstream": upstream or None, "unpushed_to_upstream": unpushed,
                    "on_cached_remote": git.on_cached_remote(name) if ahead != 0 else None,
                    "on_server": server})
    return res


def git_section(git):
    files, err = git.porcelain(git.root)
    up = f"{git.remote}/{git.main}"
    ahead = git.count(f"{up}..{git.main}")
    behind = git.count(f"{git.main}..{up}")
    _, head, _ = git("log", "-1", "--format=%h %s", git.main)
    _, stash, _ = git("stash", "list")
    heads, herr = git.server_heads()
    _, main_full, _ = git("rev-parse", git.main)
    wts = []
    for w in worktrees(git):
        if Path(w["path"]).resolve() == git.root:
            continue
        entry = {"path": w["path"], "branch": w.get("branch"), "detached": bool(w.get("detached")),
                 "head": w.get("head", "")[:8], "prunable": w.get("prunable"), "locked": w.get("locked")}
        if not Path(w["path"]).exists():
            entry["missing"] = True
            wts.append(entry)
            continue
        wf, werr = git.porcelain(w["path"])
        entry["uncommitted"] = wf if wf is not None else []
        entry["error"] = werr
        head_full = w.get("head", "")
        entry["head_on_main"] = git.is_ancestor(head_full) if head_full else None
        if head_full and not entry["head_on_main"]:
            entry["commits_not_on_main"] = git.count(f"{git.main}..{head_full}")
            entry["head_on_cached_remote"] = git.on_cached_remote(head_full)
        wts.append(entry)
    return {
        "root": str(git.root),
        "main": git.main,
        "head": head.strip(),
        "main_unpushed_cached": ahead,
        "main_behind_cached": behind,
        "server_error": herr,
        "server_main_matches_local": (heads.get(git.main) == main_full.strip()) if heads else None,
        "main_uncommitted": files or [],
        "main_status_error": err,
        "stashes": [l for l in stash.splitlines() if l.strip()],
        "worktrees": wts,
        "branches": branches(git, heads),
    }


# ---------------------------------------------------------------- processes

def launched_program(words, execs=()):
    """For a launcher's argument words (after the launcher itself): the program it runs, or None.
    `-m pytest` -> pytest; `run pytest`, `x jest`, `jest --watch` -> pytest / jest; `/path/to/pytest` -> pytest.
    Options are skipped. A word right after an option is that option's value, and skipped too, when it
    is neither a program in `execs` nor a script file: `-W ignore -m pytest`, `uv run --with cov pytest`,
    `node --require ts-node/register …/jest.js`. Any other word is the program, so a plain argument
    (`npx some-tool jest`) is never taken for one."""
    i, after_option = 0, False
    while i < len(words):
        w = words[i]
        if w == "-m":
            return words[i + 1] if i + 1 < len(words) else None
        if w.startswith("-") or w in LAUNCHER_VERBS or "=" in w:
            after_option = w.startswith("-") and "=" not in w
            i += 1
            continue
        base = os.path.basename(w)
        name = SCRIPT_EXT_RE.sub("", base)
        if after_option and name not in execs and name == base:
            after_option = False
            i += 1
            continue
        return name
    return None


def process_match(cmd, execs, scripts):
    """Which configured exec or script a command line is, or None. The program is the first word, or for
    a launcher (`python3 -m unittest`, `npx jest`, `uv run pytest`) the program it launches. Arguments
    are never matched against execs, so `grep pytest notes.md` is not a test run."""
    words = cmd.split()
    if not words:
        return None
    exe = os.path.basename(words[0])
    if exe in execs:
        return exe
    if LAUNCHER_RE.match(exe):
        prog = launched_program(words[1:], execs)
        if prog in execs:
            return prog
    return next((s for s in scripts if s in cmd), None)


def processes(cfg):
    execs = set(cfg.get("processes", "execs", default=DEFAULT_EXECS))
    scripts = cfg.get("processes", "scripts", default=[])
    ignore = cfg.get("processes", "ignore", default=[])
    _, out, _ = run(["ps", "-axo", "pid=,etime=,command="])
    hits, me = [], os.getpid()
    for line in out.splitlines():
        parts = line.strip().split(None, 2)
        if len(parts) < 3:
            continue
        pid, etime, cmd = parts
        if int(pid) == me or "session_inventory.py" in cmd:
            continue
        exe = os.path.basename(cmd.split()[0])
        # Shell wrappers (`zsh -c "...build..."`) are skipped: the real child shows up on its own.
        if exe in SHELLS and " -c " in f" {cmd} ":
            continue
        if any(i in cmd for i in ignore):
            continue
        match = process_match(cmd, execs, scripts)
        if match:
            hits.append({"pid": int(pid), "elapsed": etime, "match": match, "command": cmd[:200]})
    return hits


# ---------------------------------------------------------------- reviews

def review_status(cfg):
    cmd = cfg.get("reviews", "status_command")
    if not cmd:
        return None
    cwd = cfg.path_of("reviews", "status_cwd") or cfg.base
    rc, out, err = run(cmd, cwd=cwd)
    res = {"returncode": rc, "raw": out.strip(), "error": err.strip() or None, "format": cfg.get("reviews", "status_format", default="raw")}
    if res["format"] == "collabo":
        res.update({"mode": None, "owed_reviews": None, "held_digests": None, "no_answer": [], "caps": []})
        section = None
        for line in out.splitlines():
            for key, pat in (("mode", r"- Mode: (\S+)"), ("owed_reviews", r"- Owed reviews: (\d+)"), ("held_digests", r"- Held digests: (\d+)")):
                m = re.match(pat, line)
                if m:
                    res[key] = int(m.group(1)) if m.group(1).isdigit() else m.group(1)
            if line.startswith("- No answer recorded"):
                section = "no_answer"
                continue
            if line.startswith("- Round caps"):
                section = "caps"
                continue
            if line.startswith("- "):
                section = None
                continue
            if section and line.startswith("  - "):
                res[section].append(line[4:].strip())
    return res


DATE_RE = re.compile(r"\b(\d{2})/(\d{2})/(20\d{2})\b|\b(20\d{2})-(\d{2})-(\d{2})\b")


def latest_date(text):
    best = None
    for m in DATE_RE.finditer(text):
        try:
            d = dt.date(int(m.group(3)), int(m.group(1)), int(m.group(2))) if m.group(1) else dt.date(int(m.group(4)), int(m.group(5)), int(m.group(6)))
        except ValueError:
            continue
        if d <= TODAY and (best is None or d > best):
            best = d
    return best


def classify_owner(text, names):
    t = re.sub(r"^\s*(\(\S[^)]*\))?\s*:?\s*\**\s*", "", text).strip()
    low = t.lower()
    if low.startswith(("none", "nobody", "no owner")):
        return "none"
    if low.startswith(("a later session", "later session", "next session", "a new session")):
        return names[0]
    first, pos = None, 10 ** 9
    for n in names:
        i = t.find(n)
        if 0 <= i < pos:
            first, pos = n, i
    return first or "unclear"


def status_items(cfg):
    f = cfg.path_of("reviews", "status_file")
    if not f:
        return None
    agent = cfg.get("agent_name", default="Claude")
    human = cfg.get("human_name", default="the user")
    names = [agent, human] + list(cfg.get("reviewer_names", default=[]))
    live = cfg.get("reviews", "live_section", default="## Live items")
    closed_prefixes = tuple(cfg.get("reviews", "closed_heading_prefixes", default=["✅", "(superseded)"]))
    if not f.exists():
        return {"error": f"missing: {f}", "items": [], "names": names}
    lines = f.read_text(encoding="utf-8", errors="replace").splitlines()
    try:
        start = next(i for i, l in enumerate(lines) if l.startswith(live))
    except StopIteration:
        return {"error": f"no '{live}' section", "items": [], "names": names}
    end = next((i for i in range(start + 1, len(lines)) if lines[i].startswith("## ")), len(lines))
    items, cur = [], None
    for i in range(start + 1, end):
        l = lines[i]
        if l.startswith("### "):
            if cur:
                items.append(cur)
            cur = {"line": i + 1, "heading": l[4:], "body": []}
        elif cur is not None:
            cur["body"].append(l)
    if cur:
        items.append(cur)
    out = []
    for it in items:
        h = it["heading"]
        if h.lower().startswith(tuple(p.lower() for p in closed_prefixes)):
            continue
        name = re.sub(r"^[^\w(]+", "", h).split(":")[0].split(" · ")[0].strip()[:60]
        heading_next = None
        for m in re.finditer(r"\bnext(?: owner)?(?: \([^)]*\))?:\s*(.+?)(?=;|·|\*\*|$)", h, re.IGNORECASE):
            heading_next = m.group(1).strip()
        body_next = None
        for l in it["body"]:
            m = re.match(r"\s*- \*\*Next owner[^*]*\*\*\s*(.*)", l)
            if m and not m.group(1).lstrip().startswith("~~"):
                body_next = m.group(1).strip()
        h_owner = classify_owner(heading_next, names) if heading_next else None
        b_owner = classify_owner(body_next, names) if body_next else None
        d = latest_date(h + "\n" + "\n".join(it["body"]))
        out.append({"item": name, "line": it["line"], "owner": h_owner or b_owner or "unknown",
                    "heading_next": heading_next, "body_next": body_next,
                    "owners_disagree": bool(h_owner and b_owner and h_owner != b_owner),
                    "last_date": d.isoformat() if d else None})
    out.sort(key=lambda x: x["last_date"] or "", reverse=True)
    return {"error": None, "items": out, "names": names, "file": str(f)}


# ---------------------------------------------------------------- gate

def gate(cfg):
    led_dir = cfg.path_of("ledgers", "dir")
    verifier = cfg.path_of("ledgers", "verifier")
    names = cfg.get("ledgers", "gate", default=[])
    extra = cfg.get("extra_gate_checks", default=[])
    if not (verifier and names) and not extra:
        return None
    res = {"verifier_version": None, "ledgers": {}, "checks": []}
    vf = cfg.path_of("ledgers", "verifier_version_file")
    if vf:
        try:
            res["verifier_version"] = json.loads(vf.read_text()).get("version")
        except Exception as e:
            res["verifier_version"] = f"unreadable: {e}"
    for name in names if verifier else []:
        f = led_dir / name
        rc, out, err = run([sys.executable, str(verifier), "--file", str(f), "--dir", str(led_dir)], cwd=led_dir, timeout=300)
        try:
            d = json.loads(out)
            res["ledgers"][name] = {k: d.get(k) for k in ("ship_ready", "this_open", "gate_pass", "error_count", "warn_count", "rows_checked")}
        except json.JSONDecodeError:
            res["ledgers"][name] = {"error": f"no JSON (exit {rc}): {(err or out)[:300]}"}
    for c in extra:
        cwd = cfg.resolve(c["cwd"]) if c.get("cwd") else cfg.base
        rc, out, err = run(c["command"], cwd=cwd)
        m = re.search(c["value_regex"], out)
        val = m.group(1) if m else None
        show = re.compile(c["show_lines_regex"]) if c.get("show_lines_regex") else None
        res["checks"].append({"name": c["name"], "value": val, "pass_value": c.get("pass_value"),
                              "passed": (val == str(c["pass_value"])) if (val is not None and "pass_value" in c) else None,
                              "lines": [l for l in out.splitlines() if show and show.search(l)],
                              "error": None if m else f"value not found (exit {rc}): {(err or out)[:300]}"})
    ready = [v.get("ship_ready") for v in res["ledgers"].values()] + [c["passed"] for c in res["checks"]]
    res["all_pass"] = all(r is True for r in ready) if ready and None not in ready else None
    return res


# ---------------------------------------------------------------- ledger diff

ROW_RE = re.compile(r"^\|\s*([A-Za-z][A-Za-z0-9]*(?:-[A-Za-z0-9]+)*)\s*\|")
STATUS_RE = re.compile(r"@status:\s*([a-z-]+)")
NAME_DATE_RE = re.compile(r"(20\d{2})-?(\d{2})-?(\d{2})")


def is_separator(line):
    """A Markdown table's separator row: `|---|:--:|`."""
    return line.lstrip().startswith("|") and "-" in line and set(line.replace("|", "").strip()) <= set("-: ")


def rows(path):
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    res = {}
    lines = text.splitlines()
    for i, line in enumerate(lines):
        m = ROW_RE.match(line)
        if not m or is_separator(line):
            continue
        if i + 1 < len(lines) and is_separator(lines[i + 1]):
            continue  # a table's header row (`| ID | Title |`), not a ledger row
        rid, key, n = m.group(1), m.group(1), 2
        while key in res:
            key = f"{rid}#{n}"
            n += 1
        s = STATUS_RE.search(line)
        res[key] = {"text": line, "status": s.group(1) if s else None}
    return res


def is_today(p):
    if dt.date.fromtimestamp(p.stat().st_mtime) == TODAY:
        return True
    m = NAME_DATE_RE.search(p.name.split(".bak", 1)[-1])
    if m:
        try:
            return dt.date(int(m.group(1)), int(m.group(2)), int(m.group(3))) == TODAY
        except ValueError:
            return False
    return False


def baseline_for(led_dir, name, mode):
    baks = [p for p in led_dir.glob(f"{name}.bak*") if p.is_file()]
    if not baks:
        return None, "no backups exist"
    key = lambda p: p.stat().st_mtime
    if mode == "newest":
        return max(baks, key=key), "newest backup"
    todays = [p for p in baks if is_today(p)]
    if todays:
        return min(todays, key=key), "earliest backup made today"
    return max(baks, key=key), "no backup today; newest earlier backup"


def ledger_changes(cfg, mode):
    led_dir = cfg.path_of("ledgers", "dir")
    names = cfg.get("ledgers", "diff", default=cfg.get("ledgers", "gate", default=[]))
    if not led_dir or not names:
        return None
    out = {}
    for name in names:
        cur = led_dir / name
        if not cur.exists():
            out[name] = {"error": "ledger file missing"}
            continue
        modified = dt.datetime.fromtimestamp(cur.stat().st_mtime)
        base, why = baseline_for(led_dir, name, mode)
        e = {"ledger_modified": modified.isoformat(timespec="minutes"), "modified_today": modified.date() == TODAY,
             "baseline": base.name if base else None, "baseline_reason": why,
             "baseline_time": dt.datetime.fromtimestamp(base.stat().st_mtime).isoformat(timespec="minutes") if base else None,
             "added": [], "removed": [], "changed": [], "status_changes": []}
        if base:
            new, old = rows(cur), rows(base)
            if new is not None and old is not None:
                e["added"] = [k for k in new if k not in old]
                e["removed"] = [k for k in old if k not in new]
                for k in new:
                    if k in old and new[k]["text"] != old[k]["text"]:
                        e["changed"].append(k)
                        if new[k]["status"] != old[k]["status"]:
                            e["status_changes"].append({"id": k, "from": old[k]["status"], "to": new[k]["status"]})
                for k in e["added"]:
                    e["status_changes"].append({"id": k, "from": None, "to": new[k]["status"]})
        out[name] = e
    return out


# ---------------------------------------------------------------- coverage

def newest(pattern):
    hits = [Path(p) for p in globmod.glob(os.path.expanduser(pattern))]
    return max(hits, key=lambda p: p.stat().st_mtime) if hits else None


def newest_block(path):
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""
    blocks = re.split(r"\n(?=## )", text)
    return blocks[1] if len(blocks) > 1 else text


def mentions(name, text):
    """Whether text names `name` as a whole word: `ui` is not mentioned by "build" or "guide", and
    `fix` is not mentioned by "fix-login". Path separators and punctuation count as boundaries."""
    return re.search(rf"(?<![\w-]){re.escape(name)}(?![\w-])", text) is not None


def coverage(cfg, gitinfo):
    sources = {}
    pg = cfg.get("plan_glob")
    plan = newest(str(cfg.resolve(pg))) if pg else None
    if plan:
        sources["plan"] = plan.read_text(encoding="utf-8", errors="replace")
    cont = cfg.path_of("continuation_file")
    if cont:
        sources["continuation (newest block)"] = newest_block(cont)
    for label, p in (cfg.get("coverage_sources", default={}) or {}).items():
        rp = cfg.resolve(p)
        if rp.exists():
            sources[label] = rp.read_text(encoding="utf-8", errors="replace")
    subjects = []
    for w in gitinfo["worktrees"]:
        if real(w.get("uncommitted")) or w.get("head_on_main") is False:
            subjects.append(("worktree", w["path"], [Path(w["path"]).name] + ([w["branch"]] if w.get("branch") else [])))
    for b in gitinfo["branches"]:
        if b["ahead_of_main"] != 0:  # None (unknown) counts as open
            subjects.append(("branch", b["branch"], [b["branch"], b["sha"]]))
    hints = []
    for kind, label, needles in subjects:
        found = sorted({src for src, text in sources.items() for n in needles if n and mentions(n, text)})
        hints.append({"kind": kind, "subject": label, "searched_for": needles, "mentioned_in": found})
    return {"plan": str(plan) if plan else None, "searched": sorted(sources), "hints": hints}


# ---------------------------------------------------------------- output

def n_or_unknown(n):
    return "UNKNOWN" if n is None else n


def split_branches(branches_):
    """(open, leftovers). A branch whose count failed (None) is open, never a leftover: leftovers are
    offered for deletion in the handoff, so only a measured 0 qualifies."""
    return ([b for b in branches_ if b["ahead_of_main"] != 0],
            [b for b in branches_ if b["ahead_of_main"] == 0])


def handoff_lines(h):
    """The report's hand-off lines: both roles' limits, then this session's point when a baseline was given."""
    L = []
    for role in ("worker", "coordinator"):
        lim = h["limits"][role]
        who = "side or plain session" if role == "worker" else "coordinator"
        L.append(f"  hand off ({who}): at an item boundary past baseline + {lim['after_takeover']:,} tokens, "
                 f"mid-item past {lim['hard_ceiling']:,} total, whichever comes first "
                 f"({lim['after_takeover_key']}; {lim['hard_ceiling_key']})")
    p, lim = h["this_session"], h["limits"][h["role"]]
    if p["baseline"] is None:
        L.append("  this session: baseline not given (pass --takeover-baseline <tokens>: the first get_usage "
                 "reading after the takeover reads, before the first change); hand-off point not computed")
    else:
        L.append(f"  this session ({h['role']}): baseline {p['baseline']:,}; "
                 + (f"hand off mid-item at {p['hand_off_at']:,}, the hard ceiling, which comes before "
                    f"baseline + {lim['after_takeover']:,}" if p["capped_by_ceiling"] else
                    f"hand off at an item boundary past {p['hand_off_at']:,} (baseline + "
                    f"{lim['after_takeover']:,}), mid-item past {lim['hard_ceiling']:,}"))
    if p["context"] is not None:
        state = ("PAST THE HARD CEILING: finish the current step and hand off mid-item" if p["past_hard_ceiling"]
                 else "past the hand-off point: hand off at the next item boundary" if p["past_hand_off_point"]
                 else "below the hand-off point" if p["past_hand_off_point"] is False
                 else "below the hard ceiling (no baseline, so the hand-off point is unknown)")
        work = "" if p["work_since_baseline"] is None else f", {p['work_since_baseline']:,} since baseline"
        L.append(f"  context now: {p['context']:,} total{work}; {state}")
    L.extend(break_even_lines(h.get("break_even") or {}, p))
    L.extend(f"  ! {n}" for n in h["notes"])
    return L


def human(r, git):
    L = []
    g = r["git"]
    L.append(f"SESSION INVENTORY  {r['project']}  {r['measured_at']}  (read-only; every line below was measured just now)")
    L.append(f"  config: {r['config']}")
    for rule in r["project_rules"]:
        L.append(f"  rule: {rule}")
    L.extend(handoff_lines(r["handoff"]))
    L.append("")
    L.append(f"GIT  {g['main']} HEAD {g['head']}")
    L.append(f"  {g['main']} vs remote (cached refs): {n_or_unknown(g['main_unpushed_cached'])} unpushed, {n_or_unknown(g['main_behind_cached'])} behind"
             + ("" if g["main_unpushed_cached"] is not None else f"  (no cached {git.remote}/{g['main']} ref)"))
    if g["server_error"]:
        L.append(f"  ! server not reachable ({g['server_error']}): 'server:' lines below are UNKNOWN")
    else:
        L.append(f"  server (ls-remote): remote {g['main']} {'matches' if g['server_main_matches_local'] else 'DIFFERS FROM'} local {g['main']}")
    mu = real(g["main_uncommitted"])
    extra = len(g["main_uncommitted"]) - len(mu)
    L.append(f"  main checkout: {len(mu)} uncommitted file(s)" + (f" (+{extra} untracked build/tool entries)" if extra else "")
             + (f"  [status error: {g['main_status_error']}]" if g["main_status_error"] else ""))
    for a, fs in sorted(group(git, mu).items()):
        L.append(f"    {a}: {len(fs)}  " + ", ".join(f"{f['status']} {Path(f['path']).name}" for f in fs[:6]) + (" ..." if len(fs) > 6 else ""))
    if g["stashes"]:
        L.append(f"  stashes: {len(g['stashes'])}")
        L.extend(f"    {s}" for s in g["stashes"])
    L.append("")
    L.append(f"WORKTREES  {len(g['worktrees'])} besides the main checkout")
    for w in g["worktrees"]:
        tag = w.get("branch") or f"detached {w['head']}"
        if w.get("missing"):
            L.append(f"  ! {w['path']}  [{tag}]  DIRECTORY MISSING (prunable: {w.get('prunable')})")
            continue
        rw = real(w.get("uncommitted"))
        noise = len(w.get("uncommitted") or []) - len(rw)
        flags = []
        if rw:
            flags.append(f"{len(rw)} uncommitted")
        if w.get("head_on_main") is False:
            flags.append(f"HEAD has {n_or_unknown(w.get('commits_not_on_main'))} commit(s) not on {g['main']}" + ("" if w.get("head_on_cached_remote") else ", no cached remote ref"))
        if w.get("prunable"):
            flags.append(f"prunable: {w['prunable']}")
        tail = ("; ".join(flags) if flags else f"clean, HEAD on {g['main']}") + (f"  (+{noise} untracked build/tool entries)" if noise else "")
        L.append(f"  {'!' if flags else ' '} {w['path']}  [{tag}]  {tail}")
        for a, fs in sorted(group(git, rw).items()):
            L.append(f"      {a}: {len(fs)}  " + ", ".join(f"{f['status']} {Path(f['path']).name}" for f in fs[:4]) + (" ..." if len(fs) > 4 else ""))
    L.append("")
    ahead, merged = split_branches(g["branches"])
    attached = {w.get("branch") for w in g["worktrees"] if w.get("branch")}
    L.append(f"BRANCHES  {len(ahead)} with commits not on {g['main']}; {len(merged)} fully on {g['main']} (leftovers)")
    for b in ahead:
        where = f"server: {b['on_server']}" if b["on_server"] else ("cached remote ref exists" if b["on_cached_remote"] else "no cached remote ref")
        up = f", {n_or_unknown(b['unpushed_to_upstream'])} unpushed to {b['upstream']}" if b["upstream"] else ""
        L.append(f"  ! {b['branch']}: {n_or_unknown(b['ahead_of_main'])} commit(s) not on {g['main']}, {where}{up}  ({b['sha']} {b['subject'][:70]})")
    if merged:
        L.append("    leftovers: " + ", ".join(b["branch"] + (" (worktree attached)" if b["branch"] in attached else "") for b in merged))
    L.append("")
    p = r["processes"]
    L.append(f"RUNNING  {len(p)} build/test process(es) on this machine (owner unknown: may be another session)")
    L.extend(f"  pid {x['pid']} ({x['elapsed']}) {x['command'][:120]}" for x in p[:12])
    L.append("")
    rs = r["review_status"]
    if rs is None:
        L.append("REVIEWS  status command not configured")
    else:
        if rs["format"] == "collabo":
            L.append(f"REVIEWS  mode {rs['mode']}; owed reviews {rs['owed_reviews']}; held digests {rs['held_digests']}; sends with no answer recorded {len(rs['no_answer'])}")
            L.extend(f"  - {x}" for x in rs["no_answer"])
        else:
            L.append("REVIEWS  status command output:")
            L.extend(f"  {l}" for l in rs["raw"].splitlines()[:15])
        if rs["returncode"] or rs["error"]:
            L.append(f"  ! status command exit {rs['returncode']}: {rs['error']}")
    si = r["status_items"]
    if si:
        if si["error"]:
            L.append(f"  ! status file: {si['error']}")
        for who in si["names"][:2]:
            its = [i for i in si["items"] if i["owner"] == who]
            L.append(f"  next owner {who}: {len(its)} item(s) (newest first; dated by the latest date in the entry)")
            for i in its[:15]:
                nxt = (i["heading_next"] or i["body_next"] or "")[:110]
                dis = "  [heading and body disagree]" if i["owners_disagree"] else ""
                L.append(f"    {i['last_date'] or '????-??-??'}  {i['item']} (line {i['line']}): {nxt}{dis}")
            if len(its) > 15:
                L.append(f"    ... {len(its) - 15} older (see --json)")
        unk = [i for i in si["items"] if i["owner"] in ("unknown", "unclear")]
        if unk:
            L.append(f"  owner not parseable: {len(unk)} item(s) (see --json)")
    L.append("")
    gt = r["gate"]
    if gt is None:
        L.append("GATE  " + ("skipped (--no-gate)" if r["gate_skipped"] else "not configured"))
    else:
        L.append(f"GATE  verifier {gt['verifier_version']}; everything passes: {gt['all_pass']}")
        for name, v in gt["ledgers"].items():
            if "error" in v:
                L.append(f"  ! {name}: {v['error']}")
            else:
                L.append(f"  {name}: ship_ready={v['ship_ready']} this_open={v['this_open']}  (gate_pass={v['gate_pass']}, errors={v['error_count']})")
        for c in gt["checks"]:
            L.append(f"  {c['name']}: {c['value']} (pass at {c['pass_value']})" + (f"  ! {c['error']}" if c["error"] else ""))
            L.extend(f"    {l.strip()}" for l in c["lines"])
    L.append("")
    lc = r["ledger_changes"]
    if lc is None:
        L.append("LEDGER ROWS CHANGED  not configured")
    else:
        L.append("LEDGER ROWS CHANGED  (baseline = a .bak copy)")
        for name, e in lc.items():
            if e.get("error"):
                L.append(f"  ! {name}: {e['error']}")
                continue
            if not e["baseline"]:
                L.append(f"  {name}: {e['baseline_reason']}; modified {e['ledger_modified']}")
                continue
            n = len(e["added"]) + len(e["removed"]) + len(e["changed"])
            L.append(f"  {name}: {n} row(s) vs {e['baseline']} ({e['baseline_reason']}, {e['baseline_time']}); file modified {e['ledger_modified']}")
            for k in ("added", "removed", "changed"):
                if e[k]:
                    L.append(f"    {k}: {', '.join(e[k])}")
            L.extend(f"    @status {sc['id']}: {sc['from']} -> {sc['to']}" for sc in e["status_changes"])
    L.append("")
    cv = r["coverage"]
    L.append(f"COVERAGE HINTS  (name mentions only; searched: {', '.join(cv['searched']) or 'nothing configured'})")
    if cv["plan"]:
        L.append(f"  plan: {cv['plan']}")
    for h in cv["hints"]:
        where = ", ".join(h["mentioned_in"]) if h["mentioned_in"] else "NOT MENTIONED ANYWHERE"
        L.append(f"  {'!' if not h['mentioned_in'] else ' '} {h['kind']} {h['subject']}: {where}")
    L.append("")
    L.append("NOT MEASURED: whose processes these are; half-written files; gitignored files; detached worktree HEADs on the server.")
    return "\n".join(L)


def untracked_report(git, worktree, out_path, keep, as_json):
    """--untracked-list: write the files to save, and say what was left out and why, so a saved copy can
    never drop real work silently (both counts in step 3 come from this one list)."""
    kept, left, err = git.untracked(worktree, keep)
    if err:
        print(f"carry-on: cannot list new files in {worktree}: {err}", file=sys.stderr)
        return 1
    Path(out_path).write_bytes(b"".join(p.encode("utf-8") + b"\0" for p in kept))
    n_left = sum(len(v) for v in left.values())
    if as_json:
        print(json.dumps({"worktree": worktree, "list": out_path, "kept": len(kept), "keep": keep,
                          "left_out": {k: {"count": len(v), "examples": v[:3]} for k, v in sorted(left.items())}},
                         indent=2))
        return 0
    L = [f"UNTRACKED  {worktree}",
         f"  to save: {len(kept)} new file(s), listed in {out_path}",
         f"  left out as build or tool output: {n_left} file(s)" + (":" if left else "")]
    for folder, paths in sorted(left.items(), key=lambda kv: (-len(kv[1]), kv[0])):
        L.append(f"    {folder}  {len(paths)}  (e.g. {', '.join(paths[:2])})")
    if left:
        L.append("  If a left-out folder holds work rather than build output or tool state, run again with "
                 "--keep <folder>.")
    print("\n".join(L))
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(description="Measure what is open before a session hands off (read-only).")
    ap.add_argument("--config", help="config JSON (default: $CARRY_ON_CONFIG, then .carry-on.json / .claude/carry-on.json walking up)")
    ap.add_argument("--json", action="store_true", help="print JSON instead of the summary")
    ap.add_argument("--baseline", choices=["today", "newest"], default="today",
                    help="ledger diff baseline: earliest backup made today (default) or the newest backup")
    ap.add_argument("--no-gate", action="store_true", help="skip the gate checks")
    ap.add_argument("--untracked-list", metavar="WORKTREE",
                    help="write WORKTREE's new files to save (NUL-separated) to --out, and report what was left out")
    ap.add_argument("--out", metavar="LIST", help="with --untracked-list: the list file to write")
    ap.add_argument("--keep", action="append", default=[], metavar="FOLDER",
                    help="with --untracked-list: save files under FOLDER (relative to the worktree) even if they "
                         "match the noise pattern; repeatable")
    ap.add_argument("--takeover-baseline", type=int, metavar="TOKENS",
                    help="this session's baseline: its first get_usage context reading after reading what its "
                         "brief or continuation said to read first; the report then computes the hand-off point")
    ap.add_argument("--context", type=int, metavar="TOKENS",
                    help="this session's context now (get_usage); the report says which side of each line it is on")
    ap.add_argument("--replies-left", type=int, metavar="N",
                    help="with --takeover-baseline and --context: about how many replies the work left needs; "
                         "the break-even line then says what starting fresh would save or cost")
    ap.add_argument("--coordinator", action="store_true",
                    help="this session coordinates a run (Crew Chief): use the coordinator hand-off keys")
    a = ap.parse_args(argv)
    if a.untracked_list and not a.out:
        ap.error("--untracked-list needs --out LIST")
    for flag, v in (("--takeover-baseline", a.takeover_baseline), ("--context", a.context),
                    ("--replies-left", a.replies_left)):
        if v is not None and v < 0:
            ap.error(f"{flag} must be 0 or more tokens")
    path = find_config(a.config)
    if not path or not path.is_file():
        print("carry-on: no config found. Pass --config, set CARRY_ON_CONFIG, or add .carry-on.json "
              "(or .claude/carry-on.json) at the project root. See config.example.json.", file=sys.stderr)
        return 2
    try:
        cfg = Config(path)
    except (ValueError, json.JSONDecodeError) as e:
        print(f"carry-on: bad config {path}: {e}", file=sys.stderr)
        return 2
    git = Git(cfg)
    if a.untracked_list:
        return untracked_report(git, a.untracked_list, a.out, a.keep, a.json)
    if not git.main_exists():
        print(f"carry-on: bad config {path}: no local branch \"{git.main}\" in {git.root} "
              f"(set \"main_branch\"; the default is \"main\"). Without it, every branch would "
              f"read as fully merged.", file=sys.stderr)
        return 2
    gitinfo = git_section(git)
    r = {
        "project": cfg.get("project", default=git.root.name),
        "config": str(cfg.path),
        "project_rules": cfg.get("project_rules", default=[]),
        "handoff": handoff_section(cfg.d, "coordinator" if a.coordinator else "worker",
                                   a.takeover_baseline, a.context, a.replies_left),
        "measured_at": dt.datetime.now().isoformat(timespec="seconds"),
        "git": gitinfo,
        "processes": processes(cfg),
        "review_status": review_status(cfg),
        "status_items": status_items(cfg),
        "gate": None if a.no_gate else gate(cfg),
        "gate_skipped": a.no_gate,
        "ledger_changes": ledger_changes(cfg, a.baseline),
        "coverage": coverage(cfg, gitinfo),
    }
    print(json.dumps(r, indent=2, default=str) if a.json else human(r, git))
    return 0


if __name__ == "__main__":
    sys.exit(main())
