# Mutation check

Each rule's predicate is disabled in turn (replaced by one that returns None) and the suite is run.
Every predicate's own test file must fail. Regenerate with `python3 destructive-guard/tests/mutation_check.py --write`.

| predicate | own test file | failing test files |
|---|---|---|
| `glob_blocks` | `test_rule_rm.py` | `test_rule_git_reset.py`, `test_rule_recursion.py`, `test_rule_rm.py`, `test_rule_supabase.py` |
| `rm_blocks` | `test_rule_rm.py` | `test_rule_recursion.py`, `test_rule_rm.py` |
| `git_reset_blocks` | `test_rule_git_reset.py` | `test_no_override.py`, `test_rule_git_reset.py`, `test_rule_railway.py`, `test_rule_recursion.py` |
| `git_push_blocks` | `test_rule_git_push.py` | `test_no_override.py`, `test_rule_git_push.py`, `test_rule_recursion.py` |
| `git_clean_blocks` | `test_rule_git_clean.py` | `test_rule_git_clean.py` |
| `git_stash_blocks` | `test_rule_git_stash.py` | `test_rule_git_stash.py`, `test_rule_recursion.py` |
| `git_branch_D_blocks` | `test_rule_git_branch_D.py` | `test_guard_checks.py`, `test_no_override.py`, `test_rule_git_branch_D.py` |
| `worktree_data_blocks` | `test_rule_git_worktree_data.py` | `test_rule_git_worktree_data.py` |
| `supabase_blocks` | `test_rule_supabase.py` | `test_no_override.py`, `test_rule_supabase.py` |
| `railway_blocks` | `test_rule_railway.py` | `test_no_override.py`, `test_readonly_exemptions.py`, `test_rule_curl_writes.py`, `test_rule_railway.py`, `test_rule_recursion.py` |
| `curl_writes` | `test_rule_curl_writes.py` | `test_rule_curl_writes.py` |
| `railway_run_readonly` | `test_readonly_exemptions.py` | `test_no_override.py`, `test_readonly_exemptions.py` |
| `nested_blocks` | `test_rule_recursion.py` | `test_rule_git_reset.py`, `test_rule_recursion.py`, `test_rule_rm.py` |
| `shell_string_blocks` | `test_rule_recursion.py` | `test_rule_curl_writes.py`, `test_rule_git_reset.py`, `test_rule_railway.py`, `test_rule_recursion.py`, `test_rule_rm.py`, `test_rule_supabase.py` |
| `curl_blocks` | `test_rule_curl_writes.py` | `test_rule_curl_writes.py` |
| `unresolved_blocks` | `test_rule_recursion.py` | `test_rule_git_reset.py`, `test_rule_git_stash.py`, `test_rule_railway.py`, `test_rule_recursion.py`, `test_rule_supabase.py` |
