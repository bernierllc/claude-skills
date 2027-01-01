#!/usr/bin/env python3
"""A guard's gh call is retried once, on a primary rate limit only, and every other outcome is returned unchanged."""
import importlib.util
import subprocess
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def load(name, rel):
    spec = importlib.util.spec_from_file_location(name, ROOT / rel)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


gate = load("gate", "review-gate/scripts/check-review-gate.py")
guard = load("guard", "pr-merge-flow/scripts/pr-guard.py")
gate.RATE_LIMIT_BACKOFF_S = guard.RATE_LIMIT_BACKOFF_S = 0.01

OK = (0, "")
LIMITED = (1, "GraphQL: API rate limit already exceeded for user ID 1.")
SECONDARY = (1, "gh: You have exceeded a secondary rate limit (HTTP 403)")
OTHER = (1, "gh: Not Found (HTTP 404)")

real_run = subprocess.run


def via_gate(left):
    token = gate._GH_DEADLINE.set(time.monotonic() + left)
    try:
        return gate.run_by_deadline(["gh", "api", "x"])
    finally:
        gate._GH_DEADLINE.reset(token)


def via_guard(left):
    return guard._gh(["gh", "api", "x"], time.monotonic() + left, 8, ".")


def check(call, outcomes, left, want_rc, want_calls):
    calls = []

    def fake(cmd, **kw):
        rc, err = outcomes[min(len(calls), len(outcomes) - 1)]
        calls.append(cmd)
        return subprocess.CompletedProcess(cmd, rc, "", err)

    subprocess.run = fake
    try:
        out = call(left)
    finally:
        subprocess.run = real_run
    assert (out.returncode, len(calls)) == (want_rc, want_calls), (call.__name__, outcomes, left, out, calls)
    if want_rc:
        assert out.stderr == outcomes[min(want_calls, len(outcomes)) - 1][1]  # same blocking message as before


merge = load("merge", "review-gate/scripts/merge-guard.py")
merge.gate.RATE_LIMIT_BACKOFF_S = 0.01


def via_budgeted(left, argv=("gh", "api", "x")):
    token = merge.gate._GH_DEADLINE.set(time.monotonic() + left)
    try:
        return merge._budgeted_run()(list(argv))
    finally:
        merge.gate._GH_DEADLINE.reset(token)


def via_script(left):
    return via_budgeted(left, ("python3", "check.py"))


check(via_script, [LIMITED, OK], 10, 1, 1)  # a check script is never re-run

for call in (via_gate, via_guard, via_budgeted):
    check(call, [LIMITED, OK], 10, 0, 2)
    check(call, [SECONDARY, OK], 10, 1, 1)
    check(call, [LIMITED, LIMITED, OK], 10, 1, 2)
    check(call, [OTHER, OK], 10, 1, 1)
    check(call, [LIMITED, OK], 1.005, 1, 1)  # no room for the backoff and a second call

for call, spent in ((via_gate, subprocess.TimeoutExpired), (via_guard, guard.OutOfTime)):
    try:
        check(call, [OK], -1, 0, 0)
    except spent:
        subprocess.run = real_run
    else:
        raise AssertionError(f"{call.__name__}: a spent budget must raise")
print("OK")
