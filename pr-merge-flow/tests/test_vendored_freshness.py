"""Run: python3 pr-merge-flow/tests/test_vendored_freshness.py

Runs the vendored scripts/check-guard-freshness.py itself (test_pr_guard.py stubs it) through its CLI on saved
listings, offline: fresh, a newer attempt without its own App success, tied timestamps, incomplete pagination.
Exit codes: 0 fresh, 1 not fresh, 2 could not evaluate.
"""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "check-guard-freshness.py"
SHA = "a" * 40
PR = 7
APP = 6029937


def run_row(run_id, started, attempt=1):
    return {"id": run_id, "run_attempt": attempt, "run_started_at": started, "head_sha": SHA, "head_branch": "staging",
            "path": ".github/workflows/main-via-staging.yml@refs/heads/main", "event": "pull_request_target",
            "pull_requests": [{"number": PR, "head": {"ref": "staging"}}]}


def check_row(run_id, attempt=1, conclusion="success"):
    return {"name": "PRs into main must come from staging", "head_sha": SHA, "app": {"id": APP},
            "external_id": f"{run_id}-{attempt}", "status": "completed", "conclusion": conclusion}


def page(key, items, total=None):
    return json.dumps({"total_count": len(items) if total is None else total, key: items})


class VendoredFreshness(unittest.TestCase):
    def cli(self, checks, runs):
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "c.json").write_text(checks)
            (Path(d) / "r.json").write_text(runs)
            env = {k: v for k, v in os.environ.items() if k != "CHECKS_APP_ID"}
            return subprocess.run(
                [sys.executable, "-I", str(SCRIPT), "--pr", str(PR), "--head-sha", SHA,
                 "--check-runs", f"{d}/c.json", "--workflow-runs", f"{d}/r.json"],
                capture_output=True, text=True, env=env).returncode

    def test_fresh(self):
        self.assertEqual(0, self.cli(page("check_runs", [check_row(1)]),
                                     page("workflow_runs", [run_row(1, "2026-12-01T00:00:00Z")])))

    def test_newer_attempt_without_its_own_success_is_not_fresh(self):
        runs = [run_row(1, "2026-12-01T00:00:00Z"), run_row(2, "2026-12-01T01:00:00Z")]
        self.assertEqual(1, self.cli(page("check_runs", [check_row(1)]), page("workflow_runs", runs)))

    def test_tied_latest_timestamps_are_refused(self):
        runs = [run_row(1, "2026-12-01T00:00:00Z"), run_row(2, "2026-12-01T00:00:00Z")]
        self.assertEqual(1, self.cli(page("check_runs", [check_row(1), check_row(2)]), page("workflow_runs", runs)))

    def test_incomplete_pagination_fails_closed(self):
        self.assertEqual(2, self.cli(page("check_runs", [check_row(1)], total=2),
                                     page("workflow_runs", [run_row(1, "2026-12-01T00:00:00Z")])))


if __name__ == "__main__":
    sys.exit(0 if unittest.main(exit=False).result.wasSuccessful() else 1)
