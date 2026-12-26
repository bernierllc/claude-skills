# Mutation check

Each rule's predicate is disabled in turn (replaced by one that returns None) and its own test file is run. `is_allowed_form` allows, so it is broadened instead: a configured command with anything behind it is allowed.
Every predicate's own test file must fail. Regenerate with `python3 destructive-guard/tests/mutation_check.py --write`.

| predicate | own test file | failing tests |
|---|---|---|
| `glob_blocks` | `test_rule_rm.py` | 5 |
| `rm_blocks` | `test_rule_rm.py` | 42 |
| `git_reset_blocks` | `test_rule_git_reset.py` | 12 |
| `git_push_blocks` | `test_rule_git_push.py` | 38 |
| `git_clean_blocks` | `test_rule_git_clean.py` | 12 |
| `git_stash_blocks` | `test_rule_git_stash.py` | 2 |
| `git_branch_D_blocks` | `test_rule_git_branch_D.py` | 5 |
| `worktree_data_blocks` | `test_rule_git_worktree_data.py` | 10 |
| `supabase_blocks` | `test_rule_supabase.py` | 21 |
| `railway_blocks` | `test_rule_railway.py` | 28 |
| `curl_writes` | `test_rule_curl_writes.py` | 1 |
| `railway_run_readonly` | `test_readonly_exemptions.py` | 4 |
| `nested_blocks` | `test_rule_recursion.py` | 22 |
| `shell_string_blocks` | `test_rule_recursion.py` | 41 |
| `curl_blocks` | `test_rule_curl_writes.py` | 11 |
| `unresolved_blocks` | `test_rule_recursion.py` | 19 |
| `doppler_child` | `test_doppler.py` | 352 |
| `is_allowed_form` | `test_doppler.py` | 27 |
