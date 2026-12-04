#!/usr/bin/env python3
"""Review Gate Refresh: re-run a green Review Gate whose vendored skill fell behind upstream.

A green "Review Gate" on a head SHA is read once; a later upstream release does not change it. Daily, the
review-gate-refresh.yml workflow runs this from the default branch. For each open non-draft PR whose newest
completed Review Gate run succeeded, it runs check-vendored-skill.py's check_head on the PR head; when that
reports FAIL (behind upstream, or drifted installed copies) it starts a gate run that fails with the Fix line.

A re-run replays the workflow file of the original run, and a run made before review-gate.yml learned to call the
vendored check would pass again. So with the App token (NUDGE_TOKEN) it always toggles the review:refresh label,
which starts a fresh run on the default branch's current review-gate.yml. Without one it re-runs only a run created
after the default branch's last review-gate.yml commit; an older run, or one GitHub refuses to re-run (over 30 days
old or 50 attempts), is listed and the job fails. An UNVERIFIED result (upstream or the head unreadable) re-runs
nothing and fails the job: the merge guard and the next run still decide.

Env: REPO (owner/name), DEFAULT_BRANCH, GH_TOKEN (actions: write), optional NUDGE_TOKEN. Exit 0 all current or
re-fired, 1 a PR could not be re-fired or verified, 2 the helpers or the PR list could not be read.
"""
import importlib.util
import os
import subprocess
import sys
from datetime import datetime
from pathlib import Path

GATE_WORKFLOW = ".github/workflows/review-gate.yml"
NO_APP = "no App token (GATE_REFRESH_APP_ID/GATE_REFRESH_APP_PRIVATE_KEY) to start a fresh run"


def _load(name, filename):
    spec = importlib.util.spec_from_file_location(name, Path(__file__).with_name(filename))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _when(stamp):
    return datetime.fromisoformat(str(stamp).replace("Z", "+00:00"))


def _gate_changed(w, repo, default_branch):
    """When the default branch's review-gate.yml last changed (its newest commit's committer date)."""
    commits = w._api_json(f"repos/{repo}/commits?path={GATE_WORKFLOW}&sha={default_branch}&per_page=1")
    if not isinstance(commits, list) or not commits:
        raise ValueError(f"no commit touches {GATE_WORKFLOW} on {default_branch}")
    return _when(commits[0]["commit"]["committer"]["date"])


def refresh(w, scan, vendored, repo, nudge_token, default_branch):
    failed, gate_changed = [], None
    for pull in scan._pages(w, f"repos/{repo}/pulls?state=open&per_page=100"):
        pr, head = str(pull["number"]), w._text(pull, "head", "sha")
        if pull.get("draft") is True:  # marking it ready starts a fresh gate run
            continue
        run = scan._gate_run(w, repo, pr, head)
        if run is None or run.get("status") != "completed" or run.get("conclusion") != "success":
            continue  # red or running gates already block, or read the current upstream when they finish
        try:
            lines = vendored.check_head(repo, head)
        except vendored.Unverified as exc:  # a detector blob read
            lines = [f"UNVERIFIED head: {exc}"]
        if not lines:
            continue
        if any(line.startswith("UNVERIFIED") for line in lines):
            failed.append(f"PR #{pr}: could not verify its vendored skill ({lines[0]})")
            continue
        print(f"review gate refresh: PR #{pr} @ {head[:12]} is green but {lines[0]}")
        if nudge_token:  # a fresh event runs the current review-gate.yml; a re-run would replay the run's own
            why = scan._nudge(repo, pr, nudge_token)
        else:
            gate_changed = gate_changed or _gate_changed(w, repo, default_branch)
            # shortcut: trusts the commit's committer date; a backdated commit would let an old run be re-run green
            # (the merge guard still refuses the merge live). Set the App secrets to take the nudge path instead.
            if _when(run.get("created_at")) < gate_changed:
                why = (f"its Review Gate run predates the default branch's {GATE_WORKFLOW}, so a re-run would "
                       f"replay the old one; {NO_APP}")
            else:
                why = scan._rerun(w, repo, pr, head, False)
                if why:
                    why += f"; {NO_APP}"
        if why:
            failed.append(f"PR #{pr}: {why}")
    for line in failed:
        print(f"::error::review gate refresh: {line}; push, close and reopen, or toggle a label on that PR",
              file=sys.stderr)
    return 1 if failed else 0


def main():
    repo, default_branch = os.environ.get("REPO", ""), os.environ.get("DEFAULT_BRANCH", "")
    if not repo or not default_branch:
        print("::error::review gate refresh: REPO and DEFAULT_BRANCH are required", file=sys.stderr)
        return 2
    try:
        w = _load("check_forged_review_gate", "check-forged-review-gate.py")
        scan = _load("check_security_scan", "check-security-scan.py")
        vendored = _load("check_vendored_skill", "check-vendored-skill.py")
    except (OSError, ImportError, SyntaxError) as exc:
        print(f"::error::review gate refresh: could not load its helpers, failing closed: {exc}", file=sys.stderr)
        return 2
    try:
        return refresh(w, scan, vendored, repo, os.environ.get("NUDGE_TOKEN", ""), default_branch)
    except (ValueError, KeyError, TypeError, AttributeError, subprocess.CalledProcessError, w.Ambiguous) as exc:
        print(f"::error::review gate refresh: could not finish, failing closed: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
