#!/usr/bin/env python3
"""Review Gate Refresh: re-run a green Review Gate whose vendored skill fell behind upstream.

A green "Review Gate" on a head SHA is read once; a later upstream release does not change it. Daily, the
review-gate-refresh.yml workflow runs this from the default branch. For each open non-draft PR whose newest
completed Review Gate run succeeded, it runs check-vendored-skill.py's check_head on the PR head; when that
reports FAIL (behind upstream, or drifted installed copies) it re-runs that gate run, which then fails with the Fix
line. A run GitHub refuses to re-run (over 30 days old or 50 attempts) is restarted by toggling the review:refresh
label with the App token (NUDGE_TOKEN); without one, that PR is listed and the job fails. An UNVERIFIED result
(upstream or the head unreadable) re-runs nothing and fails the job: the merge guard and the next run still decide.

Env: REPO (owner/name), GH_TOKEN (actions: write), optional NUDGE_TOKEN. Exit 0 all current or re-fired, 1 a PR
could not be re-fired or verified, 2 the helpers or the PR list could not be read.
"""
import importlib.util
import os
import subprocess
import sys
from pathlib import Path


def _load(name, filename):
    spec = importlib.util.spec_from_file_location(name, Path(__file__).with_name(filename))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def refresh(w, scan, vendored, repo, nudge_token):
    failed = []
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
        why = scan._rerun(w, repo, pr, head, False)
        if why and nudge_token:
            why = scan._nudge(repo, pr, nudge_token)
        elif why:
            why += "; no App token (GATE_REFRESH_APP_ID/GATE_REFRESH_APP_PRIVATE_KEY) to start a fresh run"
        if why:
            failed.append(f"PR #{pr}: {why}")
    for line in failed:
        print(f"::error::review gate refresh: {line}; push, close and reopen, or toggle a label on that PR",
              file=sys.stderr)
    return 1 if failed else 0


def main():
    repo = os.environ.get("REPO", "")
    if not repo:
        print("::error::review gate refresh: REPO is required", file=sys.stderr)
        return 2
    try:
        w = _load("check_forged_review_gate", "check-forged-review-gate.py")
        scan = _load("check_security_scan", "check-security-scan.py")
        vendored = _load("check_vendored_skill", "check-vendored-skill.py")
    except (OSError, ImportError, SyntaxError) as exc:
        print(f"::error::review gate refresh: could not load its helpers, failing closed: {exc}", file=sys.stderr)
        return 2
    try:
        return refresh(w, scan, vendored, repo, os.environ.get("NUDGE_TOKEN", ""))
    except (ValueError, KeyError, TypeError, AttributeError, subprocess.CalledProcessError, w.Ambiguous) as exc:
        print(f"::error::review gate refresh: could not finish, failing closed: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
