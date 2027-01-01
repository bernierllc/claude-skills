#!/usr/bin/env python3
"""Open one re-vendor PR in each repo whose vendored review-gate is behind upstream. Dry run unless --apply.

usage: python3 scripts/sweep-review-gate.py (--owner ORG | OWNER/NAME ...) [--apply]

The re-vendor itself is review-gate/scripts/install-workflow.py --force, run from THIS checkout in a fresh clone; this
script only finds the repos and opens the PRs. It never merges, never force-pushes, and is safe to re-run: a repo is
left alone when it is current, has an open vendor PR (by branch, title or files; reported as needing a person when that
PR would not pass), or had this release's PR closed. Only a PR into the target branch counts. This release's branch with
no PR gets one only when it is one commit holding exactly what a fresh re-vendor of its parent gives; otherwise it needs
a person. Current and open PRs are checked again just before the push.

A repo with a `staging` branch promotes through it: staging is what is checked and what the PR targets, not main.

Under GitHub Actions the log may be public: only counts are printed, plus lines for repos confirmed public.

Lives here and not in review-gate/ on purpose: any file added to the skill changes its digest and puts every vendoring
repo behind again.

Exit 0 when nothing needs a person, 1 when a repo errored, could not be read (unverified) or needs a manual fix, 2 on a usage error or when this
checkout is not the published review-gate.
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
from collections import Counter
from pathlib import Path

sys.dont_write_bytecode = True  # nothing new inside review-gate/, whose digest is checked below

SKILL_ROOT = Path(__file__).resolve().parents[1] / "review-gate"


def _load(name: str):
    spec = importlib.util.spec_from_file_location(name.replace("-", "_"), SKILL_ROOT / "scripts" / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


vendored = _load("check-vendored-skill")
linter = _load("lint-review-body")

BODY = """## Summary
Re-vendors review-gate {version}. The Review Gate fails every PR here while the committed copy is older than the
published one.

Written by install-workflow.py --force from the published skill; no file was edited by hand.

## Review
Generated re-vendor of the published review-gate {version}. The committed skill was compared with the published content
digest before the push. No review has run on this pull request yet.
"""


class Failed(Exception):
    pass


# what one repo can throw without the rest of the fleet being skipped
ERRORS = (Failed, subprocess.SubprocessError, OSError, json.JSONDecodeError, KeyError)


def run(args: list[str], cwd: Path | None = None) -> str:
    proc = subprocess.run(args, cwd=cwd, capture_output=True, text=True, timeout=300)
    if proc.returncode != 0:
        raise Failed(f"{' '.join(args[:3])}: {proc.stderr.strip()[-300:] or 'failed'}")
    return proc.stdout


def lines(path: str, jq: str) -> list:
    """Every item of a paginated REST list (REST only: this must work while GraphQL is rate limited)."""
    return [json.loads(line) for line in run(["gh", "api", path, "--paginate", "--jq", jq]).splitlines()]


def discover(owner: str) -> list[str]:
    repos = lines(f"orgs/{owner}/repos?type=all&per_page=100",
                  ".[] | select((.archived or .fork) | not) | .full_name | @json")
    return sorted(repos)


def covering_prs(repo: str, base: str):
    """(number, head sha) of each open same-repo vendor PR into `base`: named or titled as one, or changing the vendored skill."""
    for pr in lines(f"repos/{repo}/pulls?state=open&per_page=100",
                    ".[] | {number, title, base: .base.ref, ref: .head.ref, sha: .head.sha, head: .head.repo.full_name}"):
        if pr["head"] != repo or pr["base"] != base:
            continue  # a fork's PR must not switch the sweep off; a PR into another branch leaves `base` behind
        title = pr["title"].lower()
        if pr["ref"].startswith("chore/review-gate") or ("review-gate" in title and "vendor" in title):
            yield pr["number"], pr["sha"]
            continue
        touched = lines(f"repos/{repo}/pulls/{pr['number']}/files?per_page=100", ".[].filename | @json")
        # `.claude/skills` itself is the submodule form
        if any(f == ".claude/skills" or f.startswith(vendored.VENDORED_SKILL + "/") for f in touched):
            yield pr["number"], pr["sha"]


def handled(repo: str, base: str) -> tuple[str, str] | None:
    """Why `repo` needs no new PR right now (read live), else None."""
    problems = vendored.check_head(repo, base)
    if not problems:
        return "current", ""
    if any(p.startswith("UNVERIFIED") for p in problems):
        return "unverified", problems[0]
    covering = list(covering_prs(repo, base))
    unread = []
    for number, sha in covering:
        found = vendored.check_head(repo, sha)
        if not found:
            return "open-pr", f"#{number} is current; it needs a merge"
        unread += [p for p in found if p.startswith("UNVERIFIED")]
    if unread:
        return "unverified", unread[0]
    if covering:
        numbers = ", ".join(f"#{number}" for number, _ in covering)
        return "manual", f"open vendor PR {numbers} would not pass; update or close it"
    return None


def revendor(repo: str, base: str, branch: str, version: str, want: str, pushed: bool) -> tuple[str, str] | None:
    """Clone `repo`, run the installer in it, and push one commit on a new `branch`.

    With `pushed`, the branch is already there: nothing is pushed, and its tip must equal the installer's result on the
    tip's parent. Returns why no PR should be opened (someone else dealt with the repo, or the branch differs), else
    None."""
    with tempfile.TemporaryDirectory() as tmp:
        clone = Path(tmp) / "repo"
        run(["gh", "repo", "clone", repo, str(clone), "--", "--depth", "1", "--branch", base])
        if pushed:
            run(["git", "fetch", "--depth", "2", "origin", f"refs/heads/{branch}"], clone)
            # a merge tip can match its first parent's re-vendor and still delete what the base has since added
            header = run(["git", "cat-file", "-p", "FETCH_HEAD"], clone).split("\n\n")[0]
            if sum(line.startswith("parent ") for line in header.splitlines()) != 1:
                return "manual", f"branch {branch} does not end in a single-parent commit; read it, then delete it and re-run"
            run(["git", "checkout", "--detach", "FETCH_HEAD^"], clone)
        else:
            run(["git", "checkout", "-b", branch], clone)
        written = run([sys.executable, "-I", str(SKILL_ROOT / "scripts" / "install-workflow.py"), "--force",
                       "--print-written"], clone).split()
        if late := handled(repo, base):
            return late
        # -f: a repo that ignores .claude/ would silently drop a file new in this release
        run(["git", "add", "-A", "-f", "--", vendored.VENDORED_SKILL, *written], clone)
        if vendored.tracked_digest(clone / vendored.VENDORED_SKILL) != want:
            raise Failed("the installer left the vendored skill different from upstream; re-vendor by hand")
        if pushed:
            if run(["git", "write-tree"], clone) != run(["git", "rev-parse", "FETCH_HEAD^{tree}"], clone):
                return "manual", f"branch {branch} differs from a fresh re-vendor; read it, then delete it and re-run"
            return None
        run(["git", "commit", "-m", f"chore(review-gate): update vendored skill to {version}"], clone)
        run(["git", "push", "origin", f"HEAD:refs/heads/{branch}"], clone)  # no force: an existing branch rejects
    return None


def open_pr(repo: str, base: str, branch: str, version: str) -> str:
    body = BODY.format(version=version)
    problems = linter.lint(body)
    if problems:
        raise Failed(f"the PR body fails the gate's own lint: {problems[0]}")
    return run(["gh", "api", f"repos/{repo}/pulls", "-f", f"title=chore(review-gate): update vendored skill to {version}",
                "-f", f"head={branch}", "-f", f"base={base}", "-f", f"body={body}", "--jq", ".html_url"]).strip()


def sweep(repo: str, version: str, want: str, apply: bool, public: set[str]) -> tuple[str, str] | None:
    """(status, detail) for one repo; None when it has no review-gate workflow to keep current.

    Adds `repo` to `public` once GitHub confirms it is."""
    if repo.lower() == vendored.UPSTREAM_REPO:
        return None
    asked = repo
    meta = json.loads(run(["gh", "api", f"repos/{repo}"]))
    if meta.get("private") is False:
        public.add(asked)
    repo, default = meta["full_name"], meta["default_branch"]
    try:
        entries = vendored._tree(repo, default)
    except vendored.Unverified as e:
        if "Git Repository is empty" in str(e):
            return None
        raise
    if not any(e.get("path") == ".github/workflows/review-gate.yml" for e in entries):
        return None
    staging = lines(f"repos/{repo}/git/matching-refs/heads/staging", ".[].ref | @json")
    base = "staging" if "refs/heads/staging" in staging else default
    skill, _, gitlink = vendored.head_ids(repo, base)
    if skill is None:
        return "not-vendored", f"no committed copy on {base}; a first install is not this sweep's job"
    if done := handled(repo, base):
        return done
    if gitlink:
        return "manual", f"submodule {gitlink}; moving it changes other skills too"
    branch = f"chore/review-gate-{version}"
    owner = repo.split("/")[0]
    if lines(f"repos/{repo}/pulls?state=closed&head={owner}:{branch}&per_page=100", ".[].number"):
        return "manual", f"a PR from {branch} was already closed and {base} is still behind"
    pushed = f"refs/heads/{branch}" in lines(f"repos/{repo}/git/matching-refs/heads/{branch}", ".[].ref | @json")
    if pushed:  # an earlier run pushed and then could not open the PR, or it is someone else's
        if lines(f"repos/{repo}/compare/{base}...{branch}", ".ahead_by") != [1]:
            return "manual", f"branch {branch} is not one commit ahead of {base}; read it, then delete it and re-run"
        if stop := revendor(repo, base, branch, version, want, pushed):
            return stop
    if not apply:
        return "would-open", f"{base} <- {branch}"
    if not pushed and (late := revendor(repo, base, branch, version, want, pushed)):
        return late
    return "opened", open_pr(repo, base, branch, version)


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("repos", nargs="*", metavar="OWNER/NAME")
    parser.add_argument("--owner", help="sweep every unarchived, non-fork repo of this organization")
    parser.add_argument("--apply", action="store_true", help="push branches and open PRs (default: report only)")
    args = parser.parse_args(argv)
    if bool(args.repos) == bool(args.owner):
        parser.error("give either --owner or a list of repos")
    in_actions = bool(os.environ.get("GITHUB_ACTIONS"))
    try:
        version, want = vendored.read_upstream()
        if vendored.dir_digest(SKILL_ROOT) != want:
            print(f"error: {SKILL_ROOT} is not the published review-gate {version}; run from a clean checkout of "
                  f"{vendored.UPSTREAM_REPO} {vendored.UPSTREAM_REF}", file=sys.stderr)
            return 2
        repos = args.repos or discover(args.owner)
    except (vendored.Unverified, *ERRORS) as e:
        print(f"error: {type(e).__name__ if in_actions else e}", file=sys.stderr)
        return 2
    counts: Counter[str] = Counter()
    public: set[str] = set()
    for repo in repos:
        try:
            result = sweep(repo, version, want, args.apply, public)
        except vendored.Unverified as e:
            result = "unverified", str(e)
        except (UnicodeError, TypeError) as e:  # the message can quote repo content: the type only
            result = "error", type(e).__name__
        except ERRORS as e:
            result = "error", f"{type(e).__name__}: {e}"
        if result is None:
            continue
        counts[result[0]] += 1
        if not in_actions or repo in public:
            print(f"{result[0]:<12} {repo} {result[1]}".rstrip(), flush=True)
    print("totals: " + (", ".join(f"{n} {status}" for status, n in sorted(counts.items())) or "no repos"))
    if not args.apply:
        print("dry run: nothing was pushed or opened; pass --apply to open the would-open PRs")
    return 1 if counts["error"] or counts["manual"] or counts["unverified"] else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
