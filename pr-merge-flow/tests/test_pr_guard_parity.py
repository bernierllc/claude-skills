"""Run: python3 pr-merge-flow/tests/test_pr_guard_parity.py  (exits non-zero on a lost block or a head crash).

Differential check (plans/pr-guard-shell-parsing-design.md, step 1): every command the previous release blocked,
this guard must still block. The baseline is the newest pr-merge-flow commit on origin/main whose SKILL.md version
is lower than this tree's. Inputs: every command the head and baseline test files pass to a guard function, plus
fixtures/pr_guard_inputs.txt. Each runs under sixteen stubs (base staging/main x checks green/red x the dir an
unpinned fork or not x the freshness check passing or not). The not_green stub fills in the PR view the way the
real one does, so a promotion into main reaches stale_guard; the run fails if no input ever reaches it.
"""
import importlib.util
import json
import os
import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
SKILL = HERE.parent
REPO = SKILL.parent
TMP = os.path.realpath(tempfile.gettempdir())
M = "@" + "codex"

# Delete this entry, the waiver_expired stub in stubbed() and the *_baseline_waiver_args catch-all in its not_green stub
# in the first pr-merge-flow release after 1.12.0: that release's baseline is 1.12.0, which has none of them.
# (cmd, cwd) pairs whose block the head may drop, cwd "<tmp>" for a test's temp dir. Each: reason, approval.
ALLOWED_FLIPS = {
    ("gh pr merge 5 --squash --match-head-commit aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa\n# not-green-ok: doctor-only aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa\n# not-green-ok: ask#463 8013193245 8016600761 aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa", "/r"):
        ("1.12.0 retires the override markers: two conflicting markers were ambiguous, now both are plain comments and an all-green merge passes (red checks still block)", "claude-skills#270"),
}

GUARD_FUNCS = ("check", "sync_calls", "merge_calls", "draft_violation", "comment_posts", "codex_mention_post",
               "body_file_block", "polls", "runs_async", "segments", "pr_create_dirs", "walk", "shell_comments",
               "has_override")
CONFIGS = [dict(base=b, green=gr, fork=f, fresh=fr) for b in ("staging", "main") for gr in (True, False)
           for f in (False, True) for fr in (True, False)]
STALE_CALLS = [0]


def git(*args):
    return subprocess.run(["git", "-C", str(REPO), *args], capture_output=True, text=True, check=True).stdout


def version(skill_md):
    m = re.search(r"^version:\s*(\S+)", skill_md, re.M)
    return tuple(int(x) for x in m.group(1).split(".")) if m else None


def baseline():
    """(sha, version) of the newest origin/main commit touching pr-merge-flow/ with a lower SKILL.md version."""
    head = version((SKILL / "SKILL.md").read_text())
    for sha in git("log", "--format=%H", "origin/main", "--", "pr-merge-flow/").split():
        try:
            v = version(git("show", f"{sha}:pr-merge-flow/SKILL.md"))
        except subprocess.CalledProcessError:
            continue
        if v and v < head:
            return sha, v
    sys.exit(f"FAIL: no commit on origin/main has a pr-merge-flow version below {head}")


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def stubbed(name, path, cfg):
    m = load(name, path)
    if hasattr(m, "waiver_expired"):  # parity must not depend on today's date: the baseline's waiver expires 2027-01-01
        m.waiver_expired = lambda today=None: False
    m.pr_state = lambda d, b=cfg["base"]: (b, "CLEAN")
    def not_green(ref, repo="", cwd=None, notes=None, seen=None, *_baseline_waiver_args, **_baseline_waiver_kw):  # the baseline still passes waive/admin/doctor
        if seen is not None:  # as the real one: the view and head that stale_guard reads next
            seen.update(view={"baseRefName": cfg["base"], "number": 5}, head=None)
        return "" if cfg["green"] else "red"

    def stale_guard(h, sha):
        STALE_CALLS[0] += 1
        return "" if cfg["fresh"] else "stale (stub)"
    m.not_green, m.stale_guard = not_green, stale_guard
    m.unpinned_fork = (lambda d: "o/r (fork of u/r)") if cfg["fork"] else (lambda d: None)
    m.draft_mode = lambda *a, **k: False
    m.fb_log = lambda *a, **k: None
    return m


def in_source_repo():
    """True only in a claude-skills checkout: the baseline is read from this repo's origin/main history, which a
    vendored copy (.claude/skills/pr-merge-flow inside another repo, or an install outside git) does not have."""
    top = subprocess.run(["git", "-C", str(REPO), "rev-parse", "--show-toplevel"], capture_output=True, text=True)
    return top.returncode == 0 and Path(top.stdout.strip()).resolve() == REPO.resolve() \
        and (REPO / "skills-manifest.json").is_file()


def main():
    if not in_source_repo():
        msg = f"SKIP: {REPO} is not the claude-skills repo root; parity reads that repo's origin/main history"
        if "pytest" in sys.modules:
            import pytest
            pytest.skip(msg)
        print(msg)
        return
    t0 = time.monotonic()
    sha, bver = baseline()
    print(f"baseline {sha[:12]} (pr-merge-flow {'.'.join(map(str, bver))})")
    work = Path(tempfile.mkdtemp())
    (work / "old.py").write_text(git("show", f"{sha}:pr-merge-flow/scripts/pr-guard.py"))
    (work / "old_test.py").write_text(git("show", f"{sha}:pr-merge-flow/tests/test_pr_guard.py"))
    # the baseline test reads its fixtures next to itself (1.6.0+), so they come from the baseline too
    (work / "fixtures").mkdir()
    for f in git("ls-tree", "-r", "--name-only", sha, "pr-merge-flow/tests/fixtures").split():
        (work / "fixtures" / Path(f).name).write_text(git("show", f"{sha}:{f}"))
    pairs = [(stubbed(f"old{i}", work / "old.py", c), stubbed(f"new{i}", SKILL / "scripts" / "pr-guard.py", c))
             for i, c in enumerate(CONFIGS)]
    seen, lost, crashed, gained, flipped = set(), [], [], 0, set()

    def compare(cmd, cwd):
        nonlocal gained
        if not isinstance(cmd, str) or (cmd, cwd) in seen:
            return
        seen.add((cmd, cwd))
        key = (cmd, "<tmp>" if os.path.realpath(cwd).startswith(TMP) else cwd)
        for (old, new), cfg in zip(pairs, CONFIGS):
            try:
                was = old.check(cmd, cwd) is not None
            except Exception:  # a baseline crash counts as a block: the head must block it (plan step 1)
                was = True
            try:
                now = new.check(cmd, cwd) is not None
            except Exception as e:
                crashed.append((cmd, cwd, cfg, repr(e)))
                continue
            if was and not now:
                (flipped.add(key) if key in ALLOWED_FLIPS else lost.append((cmd, cwd, cfg)))
            gained += now and not was

    def replay(test_file, guard):
        """Run a test file against `guard`, recording every command it hands a guard function (not the
        guard's own nested calls, whose second argument is not the cwd)."""
        src = test_file.read_text()
        hook = ("import os as _os\nfor _n in %r:\n"
                "    _f = getattr(g, _n, None)\n"
                "    if _f is None: continue\n"
                "    def _w(*a, _f=_f, **k):\n"
                "        cmd = a[0] if a else k.get('cmd')\n"
                "        cwd = a[1] if len(a) > 1 and isinstance(a[1], str) else _os.getcwd()\n"
                "        __depth[0] += 1\n"
                "        try:\n"
                "            if __depth[0] == 1: __compare(cmd, cwd)\n"
                "            return _f(*a, **k)\n"
                "        finally: __depth[0] -= 1\n"
                "    setattr(g, _n, _w)\n") % (GUARD_FUNCS,)
        anchor = "spec.loader.exec_module(g)\n"
        assert anchor in src, f"{test_file}: can't find where the guard is loaded"
        src = src.replace(anchor, anchor + hook, 1)
        src = src.replace('Path(__file__).parent.parent / "scripts" / "pr-guard.py"', repr(str(guard)))
        exec(compile(src, str(test_file), "exec"), {"__compare": compare, "__depth": [0], "__name__": "__main__", "__file__": str(test_file)})

    replay(HERE / "test_pr_guard.py", SKILL / "scripts" / "pr-guard.py")
    replay(work / "old_test.py", work / "old.py")  # a deleted test case still contributes its input
    for line in (HERE / "fixtures" / "pr_guard_inputs.txt").read_text().splitlines():
        if line.strip() and not line.startswith("#"):
            cwd, cmd = json.loads(line)
            compare(cmd, cwd)

    for cmd, cwd, cfg, err in crashed:
        print(f"CRASH head {cfg} cwd={cwd}: {cmd!r}: {err}")
    for cmd, cwd, cfg in lost:
        print(f"LOST block {cfg} cwd={cwd}: {cmd!r}")
    for key in ALLOWED_FLIPS.keys() - flipped:  # the list stays exact: an entry that no longer flips is removed
        print(f"STALE allowed flip (no input flips it): {key!r}")
    print(f"inputs={len(seen)} comparisons={len(seen) * len(CONFIGS)} lost={len(lost)} crashed={len(crashed)} "
          f"new_blocks={gained} allowed_flips={len(ALLOWED_FLIPS)} freshness_calls={STALE_CALLS[0]} "
          f"wall={time.monotonic() - t0:.1f}s")
    if not STALE_CALLS[0]:
        print("FAIL: no input reached stale_guard, so parity does not cover the freshness path")
    if lost or crashed or ALLOWED_FLIPS.keys() - flipped or not STALE_CALLS[0]:
        sys.exit(1)


def test_pr_guard_parity():
    """pytest entry point."""
    main()


if __name__ == "__main__":
    main()
