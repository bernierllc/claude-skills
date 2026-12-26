#!/usr/bin/env python3
"""Mutation check: disable each rule predicate in turn (guardlib.mutant) and prove that rule's own test file fails.

Usage:
  python3 mutation_check.py           run it; exit 1 if any predicate's own file still passes
  python3 mutation_check.py --write   also regenerate ../MUTATION.md
  python3 mutation_check.py --check   also fail when ../MUTATION.md differs from the computed table

pytest comes from $PYTEST (default: `pytest` on PATH).
"""
import os
import re
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from guardlib import G  # noqa: E402

MUTATION_MD = os.path.join(HERE, "..", "MUTATION.md")
TIMEOUT = 60  # seconds per predicate; one own file takes well under a second locally
# predicate -> the test file that owns its rule
OWN_FILE = {
    "rm_blocks": "test_rule_rm.py", "git_reset_blocks": "test_rule_git_reset.py",
    "git_push_blocks": "test_rule_git_push.py", "git_clean_blocks": "test_rule_git_clean.py",
    "git_stash_blocks": "test_rule_git_stash.py", "git_branch_D_blocks": "test_rule_git_branch_D.py",
    "worktree_data_blocks": "test_rule_git_worktree_data.py", "supabase_blocks": "test_rule_supabase.py",
    "railway_blocks": "test_rule_railway.py", "curl_writes": "test_rule_curl_writes.py",
    "railway_run_readonly": "test_readonly_exemptions.py", "nested_blocks": "test_rule_recursion.py",
    "shell_string_blocks": "test_rule_recursion.py", "curl_blocks": "test_rule_curl_writes.py",
    "unresolved_blocks": "test_rule_recursion.py", "glob_blocks": "test_rule_rm.py",
    "doppler_child": "test_doppler.py", "is_allowed_form": "test_doppler.py",
}


def failed_count(predicate):
    """Run only the predicate's own test file with the predicate disabled; return (failed count, error or None).

    Only the own file is run: the requirement is that it fails, and running the whole suite once per predicate
    outgrew the CI job's time budget. Only pytest exit 1 (tests ran, some failed) is a completed run;
    any other exit, or a run over TIMEOUT seconds, is an error so a crash can never pass."""
    env = dict(os.environ, GUARD_MUTATE=predicate)
    try:
        r = subprocess.run([os.environ.get("PYTEST", "pytest"), "-q", "--tb=no", "-rf", "-p", "no:cacheprovider",
                            os.path.join(HERE, OWN_FILE[predicate])], capture_output=True, text=True, env=env,
                           timeout=TIMEOUT)
    except subprocess.TimeoutExpired:
        return 0, f"pytest ran over {TIMEOUT}s"
    if r.returncode != 1:
        return 0, f"pytest exited {r.returncode} (only 1, tests ran and failed, counts): {r.stderr.strip()[-300:]}"
    return len(re.findall(r"^FAILED ", r.stdout, re.M)), None


def table(rows):
    lines = ["# Mutation check", "",
             "Each rule's predicate is disabled in turn (replaced by one that returns None) and its own test file is run. "
             "`is_allowed_form` allows, so it is broadened instead: a configured command with anything behind it is allowed.",
             "Every predicate's own test file must fail. Regenerate with "
             "`python3 destructive-guard/tests/mutation_check.py --write`.", "",
             "| predicate | own test file | failing tests |", "|---|---|---|"]
    lines += [f"| `{p}` | `{own}` | {n} |" for p, own, n in rows]
    return "\n".join(lines) + "\n"


def main(argv):
    if set(OWN_FILE) != set(G.PREDICATES):
        print(f"OWN_FILE does not cover exactly G.PREDICATES: {sorted(set(OWN_FILE) ^ set(G.PREDICATES))}")
        return 1
    rows, bad = [], []
    for p in G.PREDICATES:
        n, err = failed_count(p)
        rows.append((p, OWN_FILE[p], n))
        if err:
            bad.append(f"disabling {p}: {err}")
        elif not n:
            bad.append(f"disabling {p} did not fail {OWN_FILE[p]}")
    md = table(rows)
    if "--write" in argv:
        with open(MUTATION_MD, "w") as f:
            f.write(md)
    if "--check" in argv:
        with open(MUTATION_MD) as f:
            if f.read() != md:
                bad.append("MUTATION.md is stale: run mutation_check.py --write")
    print(md)
    print("\n".join(bad) or f"ok: {len(rows)} predicates, each fails its own test file")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
