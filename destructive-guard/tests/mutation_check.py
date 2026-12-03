#!/usr/bin/env python3
"""Mutation check: disable each rule predicate in turn and prove that rule's own test file fails.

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
}


def failing_files(predicate):
    env = dict(os.environ, GUARD_MUTATE=predicate)
    out = subprocess.run([os.environ.get("PYTEST", "pytest"), "-q", "--tb=no", "-rf", "-p", "no:cacheprovider", HERE],
                         capture_output=True, text=True, env=env).stdout
    return sorted({os.path.basename(m) for m in re.findall(r"^FAILED (\S+?)::", out, re.M)})


def table(rows):
    lines = ["# Mutation check", "",
             "Each rule's predicate is disabled in turn (replaced by one that returns None) and the suite is run.",
             "Every predicate's own test file must fail. Regenerate with "
             "`python3 destructive-guard/tests/mutation_check.py --write`.", "",
             "| predicate | own test file | failing test files |", "|---|---|---|"]
    lines += [f"| `{p}` | `{own}` | {', '.join(f'`{f}`' for f in files) or '(none)'} |" for p, own, files in rows]
    return "\n".join(lines) + "\n"


def main(argv):
    if set(OWN_FILE) != set(G.PREDICATES):
        print(f"OWN_FILE does not cover exactly G.PREDICATES: {sorted(set(OWN_FILE) ^ set(G.PREDICATES))}")
        return 1
    rows, bad = [], []
    for p in G.PREDICATES:
        files = failing_files(p)
        rows.append((p, OWN_FILE[p], files))
        if OWN_FILE[p] not in files:
            bad.append(f"disabling {p} did not fail {OWN_FILE[p]} (failed: {files or 'nothing'})")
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
