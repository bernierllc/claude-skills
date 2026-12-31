"""Run: python3 pr-merge-flow/tests/test_pr_guard.py  (no framework; exits non-zero on failure)."""
import base64
import importlib.util
from pathlib import Path
from urllib.parse import quote

spec = importlib.util.spec_from_file_location("g", Path(__file__).parent.parent / "scripts" / "pr-guard.py")
g = importlib.util.module_from_spec(spec)
spec.loader.exec_module(g)

# Hermetic: selector_risk reads the ambient environment (an inherited GH_HOST, GH_CONFIG_DIR, ... that `env` could
# drop), and CI runners set some of them. Start from none so results do not depend on the host; the tests that
# need one set it themselves.
for _name in g.SELECTOR_ENV:
    g.os.environ.pop(_name, None)

calls = lambda c: list(g.sync_calls(c, "/r"))

# What agents actually ran on 2026-09-28 (email_demo #516/#518 rebuilt twice for nothing).
assert calls('for w in a b; do git -C .worktrees/$w merge -q --no-edit origin/staging; done') == \
    [(".worktrees/$w", "merge", ["origin/staging"])]
assert calls("cd /x/wt && git fetch -q origin staging && git merge origin/staging --no-edit") == \
    [("/x/wt", "merge", ["origin/staging"])]
assert calls("git pull --rebase origin staging") == [("/r", "pull", ["origin", "staging"])]
assert calls('git merge -m "sync staging" origin/staging') == [("/r", "merge", ["origin/staging"])]
assert calls("git -C sub rebase origin/main") == [("/r/sub", "rebase", ["origin/main"])]
# Not syncs: no ref named, control flags, other git commands.
assert calls("git pull") == []
assert calls("git merge --abort") == []
assert calls("git rebase --continue") == []
assert calls("git log origin/staging..HEAD") == []
assert calls("gh pr merge 5 --merge") == []

assert g.names_base(["origin", "staging"], "staging")
assert g.names_base(["origin/staging"], "staging")
assert not g.names_base(["origin/feat/x"], "staging")

# Unresolvable dir is refused before any network call; override lets it through.
assert "can't resolve" in g.check("for w in a; do git -C wt/$w merge origin/staging; done", "/r")
assert g.check("git -C wt/$w merge origin/staging  # sync-base: need fix abc123", "/r") is None

assert g.draft_violation("gh pr create --draft --title x")
assert g.draft_violation("git push && gh pr create -d")
assert g.draft_violation("gh pr ready 5 --undo")
assert not g.draft_violation("gh pr create --title 'no draft here'")
assert list(g.pr_create_dirs("git push && gh pr create --title x", "/r"))
assert not list(g.pr_create_dirs("gh pr create -R me/r --title x", "/r"))
assert not list(g.pr_create_dirs("gh pr create --repo=me/r", "/r"))
# Codex P2s on #37: quoting, continuation, other ref spellings, gh aliases/inherited -R.
assert calls('git merge -m "sync; base" origin/main') == [("/r", "merge", ["origin/main"])]
assert calls("git merge origin/staging # sync; not a command") == [("/r", "merge", ["origin/staging"])]
assert calls('git commit -m "" && git merge origin/staging') == [("/r", "merge", ["origin/staging"])]
assert calls("if true; then git -C wt rebase origin/main; fi") == [("/r/wt", "rebase", ["origin/main"])]
for ref in ["refs/heads/main", "refs/remotes/upstream/main", "company/main", "refs/remotes/origin/main"]:
    assert g.names_base([ref], "main"), ref
assert not g.names_base(["refs/heads/feat/main-fix", "a/b/main"], "main")
assert g.draft_violation("gh pr new --draft")
assert g.draft_violation("gh -R owner/repo pr create --draft")
assert not g.draft_violation('gh pr create --title "no --draft; here"')
assert not list(g.pr_create_dirs("gh -R me/r pr create --title x", "/r"))
assert list(g.pr_create_dirs("gh pr new --title x", "/r"))
# Codex on #38: a comment ends at the newline, and `#` inside a word or quotes isn't one.
assert g.draft_violation("echo ok # note\ngh pr create --draft")
assert g.draft_violation("echo x#not-a-comment; gh pr create --draft")
assert g.draft_violation('gh pr create --title "#12 fix" --draft')
assert g.draft_violation("gh pr create --title '# heading' --draft")
assert not g.draft_violation("gh pr create --title x  # later: --draft")
assert calls("git status # merge origin/main later\ngit merge origin/staging") == \
    [("/r", "merge", ["origin/staging"])]
# Heredoc bodies are data, not commands, and must not hide what follows.
assert g.draft_violation("cat <<'EOF'\n\"\nEOF\ngh pr create --draft")
assert g.draft_violation("cat <<-EOF > f\n\tit's\n\tEOF\ngh pr create --draft")
assert not g.draft_violation("cat <<EOF\ngh pr create --draft\nEOF")
# Codex round 2 on #38: slashed base names, quoted heredoc delimiters, attached -R.
for ref in ["release/v1", "origin/release/v1", "refs/remotes/origin/release/v1", "refs/heads/release/v1"]:
    assert g.names_base([ref], "release/v1"), ref
assert not g.names_base(["a/b/release/v1", "origin/release/v10"], "release/v1")
assert g.draft_violation("cat <<E\\OF\nx\nEOF\ngh pr create --draft")
assert g.draft_violation("cat <<'E'OF\nx\nEOF\ngh pr create --draft")
assert g.draft_violation('cat <<"EOF"\nx\nEOF\ngh pr create --draft')
# A heredoc whose terminator never appears drops nothing (fails toward checking).
assert g.draft_violation("cat <<EOF\nx\ngh pr create --draft")
assert not list(g.pr_create_dirs("gh -Rme/r pr create --title x", "/r"))
assert not list(g.pr_create_dirs("gh pr create -Rme/r", "/r"))
# Codex round 3 (post-merge on #38): subshell cd scope, fail-closed fallback, $'..' delimiters.
assert calls("(cd /tmp; :); git merge origin/main") == [("/r", "merge", ["origin/main"])]
assert calls("(cd /tmp && git merge origin/main)") == [("/tmp", "merge", ["origin/main"])]
assert calls("cd a && (cd b; git merge origin/x); git merge origin/y") == \
    [("/r/a/b", "merge", ["origin/x"]), ("/r/a", "merge", ["origin/y"])]
assert g.draft_violation("printf $'\\''; gh pr create --draft")
assert g.draft_violation("cat <<$'EOF'\nx\nEOF\ngh pr create --draft\n$EOF")
# Quoted or escaped operator characters are arguments, not shell syntax.
assert calls("printf '('; cd /tmp/repo; printf ')'; git merge origin/main") == \
    [("/tmp/repo", "merge", ["origin/main"])]
assert calls("echo \\( ; cd /x; echo \\) ; git merge origin/main") == [("/x", "merge", ["origin/main"])]
assert g.draft_violation("echo ';' && gh pr create --draft")
assert list(g.segments("echo ';' '|'")) == [["echo", ";", "|"]]
assert g.draft_violation("gh pr create --title '\n' --draft")
assert g.draft_violation('gh pr create --title "a\nb" --draft')
# Unparseable input still keeps line boundaries.
assert g.draft_violation("echo 'unterminated\ngh pr create --draft")

# pr_open_mode: only an explicit "draft" allows drafts; unset, ready and corrupt mean ready.
import json, re, tempfile
_prefs = Path(tempfile.mkdtemp()) / "preferences.json"
assert not g.draft_mode(_prefs)  # missing file
for body, want in [({}, False), ({"settings": {}}, False), ({"settings": {"pr_open_mode": "ready"}}, False),
                   ({"settings": {"pr_open_mode": "draft"}}, True), ({"settings": None}, False)]:
    _prefs.write_text(json.dumps(body))
    assert g.draft_mode(_prefs) is want, body
_prefs.write_text("{not json")
assert not g.draft_mode(_prefs)

# Ungated merge and polling. Mock the gh call the way a green/red rollup would come back.
class _R:
    def __init__(self, rc, out="", err=""):
        self.returncode, self.stdout, self.stderr = rc, out, err

HEAD_SHA = "a" * 40
# Every merge commit into main runs check-guard-freshness.py, which is not vendored yet: a stand-in file the stub
# answers for (`fresh`, default exit 0). These tests mock the script; they never run the released one.
_fresh_dir = Path(tempfile.mkdtemp())
_real_script, g.FRESHNESS_SCRIPT = g.FRESHNESS_SCRIPT, _fresh_dir / "check-guard-freshness.py"
g.FRESHNESS_SCRIPT.write_text("# stand-in: the stub answers for it\n")
def _jq(args, body, api_rc):
    """Apply the guard's own --jq expression to an API-shaped body with real jq, as gh does."""
    if api_rc:
        return _R(api_rc, "", "boom")
    out = _run(["jq", "-r", args[args.index("--jq") + 1]], input=json.dumps(body), capture_output=True, text=True)
    assert out.returncode == 0, out.stderr
    return _R(0, out.stdout)

def _gh_error(status, message):
    """What gh returns for an HTTP error: exit 1, GitHub's JSON error body on stdout, a summary on stderr."""
    body = {"message": message, "documentation_url": "https://docs.github.com/rest", "status": str(status)}
    return _R(1, json.dumps(body, separators=(",", ":")), f"gh: {message} (HTTP {status})")

NOT_FOUND, NOT_PROTECTED = _gh_error(404, "Not Found"), _gh_error(404, "Branch not protected")
ACTIONS_APP = 15368

def _gh(rc=0, rollup=None, err="", paths=None, api_rc=0, events=None, forged=(), owners=None, titles=None,
        branches=None, host="github.com", calls=None, check_runs=None, cr=None, policy=NOT_FOUND, rules=(),
        protection=NOT_PROTECTED, base="main", pulls=None, fresh=_R(0, "guard check fresh"),
        steps=None, annotations=None, head_ref="feat", extra_jobs=None, head_repo="o/r",
        classic=NOT_PROTECTED, bypass="pull_requests_only"):
    """`gh pr view` returns the rollup for PR o/r#5 (head branch feat); `gh api .../actions/runs` resolves
    each run id to its workflow file. By default a run's path follows its workflowName; `paths` overrides
    it per run id (None = the API does not list that run), `events` the event, `owners` its pull_requests
    numbers (default [5]), `titles` its display_title, `branches` its head branch. `.../runs/<id>/jobs`
    lists every rollup entry's job as real, except entries in `forged` (custom checks with a borrowed
    detailsUrl). Every gh api call must target the PR's own host and repo; `calls` collects them.

    `.../commits/<sha>/check-runs` lists one REST check run per named rollup entry, as GitHub does: an
    Actions job's id is its job id, a forged entry (borrowed detailsUrl) gets an id of its own, a check run
    without a job URL gets an id of its own; app is `_app` (default GitHub Actions for job URLs, 99 else).
    `check_runs` replaces that list, `cr` (a _R) fails the call. `policy` is the default branch's
    .github/required-checks.json: a dict (encoded as the contents API does), a str (raw file text), or a
    _R error (default 404). `rules` lists the base branch's rules, `protection` the classic
    required_status_checks body, each a _R to fail. `pulls` lists the PRs `.../commits/<sha>/pulls` returns
    (default: PR 5, open, on the head), a _R to fail. `fresh` is what the vendored check-guard-freshness.py
    returns (a _R, or an exception to raise); its runs land in `calls` as ("script", argv, env)."""
    def run(args, *a, **k):
        if args[:2] == ["gh", "api"]:
            assert args[args.index("--hostname") + 1] == host, args
            path = next(x for x in args if x.startswith("repos/"))
            assert path.startswith("repos/o/r/"), args
            if calls is not None:
                calls.append(args)
        if args[:2] == ["gh", "api"] and api_rc:
            return _R(api_rc, "", "boom")
        if args[:2] == ["gh", "api"] and path.startswith("repos/o/r/actions/jobs/"):  # a job's steps (billing waiver)
            return _jq(args, {"steps": [{"name": "s"}] * (steps or {}).get(path.rpartition("/")[2], 0)}, 0)
        if args[:2] == ["gh", "api"] and path.endswith("/annotations"):  # a check run's annotations (billing waiver)
            return _jq(args, [{"message": m} for m in (annotations or {}).get(path.split("/")[-2], [])], 0)
        if args[:2] == ["gh", "api"] and ("/check-runs" in path or "/check-suites" in path):
            app_q = path.partition("check-suites?app_id=")[2].partition("&")[0]
            assert path in (f"repos/o/r/commits/{HEAD_SHA}/check-runs?filter=all&per_page=100",
                            f"repos/o/r/commits/{HEAD_SHA}/check-suites?app_id={app_q}&per_page=100"), args
            if cr is not None:
                return cr
            runs = check_runs
            if runs is None:
                runs = []
                for k, e in enumerate(rollup or []):
                    if not e.get("name"):
                        continue  # a status context is not a check run
                    m = g.RUN_ID.search(e.get("detailsUrl") or "")
                    real = m and id(e) not in {id(f) for f in forged}
                    runs.append({"id": int(m.group(2)) if real else 900000 + k,
                                 "app": {"id": e.get("_app", ACTIONS_APP if m else 99)},
                                 "name": e["name"], "details_url": e.get("detailsUrl")})
            if app_q:  # one suite per App, filtered by the App that published it, as GitHub does
                n = sum(str(r["app"]["id"]) == app_q for r in runs)
                return _jq(args, {"check_suites": [{"id": 1, "app": {"id": int(app_q)}, "latest_check_runs_count": n}]
                                  if n else []}, 0)
            return _jq(args, {"check_runs": runs}, 0)
        if args[:2] == ["gh", "api"] and "/contents/" in path:
            assert path == "repos/o/r/contents/.github/required-checks.json", args  # no ref: the default branch
            if isinstance(policy, _R):
                return policy
            text = policy if isinstance(policy, str) else json.dumps(policy)
            return _jq(args, {"type": "file", "encoding": "base64", "content": base64.b64encode(text.encode()).decode()}, 0)
        if args[:2] == ["gh", "api"] and path.endswith("/protection"):  # classic protection, the --admin check
            assert path == f"repos/o/r/branches/{quote(base, safe='')}/protection", args
            return classic if isinstance(classic, _R) else _jq(args, classic, 0)
        if args[:2] == ["gh", "api"] and "/rulesets/" in path:  # one ruleset, the --admin check
            assert re.fullmatch(r"repos/o/r/rulesets/\d+", path), args  # the id comes from rules/branches (1.11.0)
            return bypass if isinstance(bypass, _R) else _jq(args, {"current_user_can_bypass": bypass}, 0)
        if args[:2] == ["gh", "api"] and "/rules/branches/" in path:
            assert path == f"repos/o/r/rules/branches/{quote(base, safe='')}?per_page=100", args
            return rules if isinstance(rules, _R) else _jq(args, list(rules), 0)
        if args[:2] == ["gh", "api"] and "/protection/required_status_checks" in path:
            assert path == f"repos/o/r/branches/{quote(base, safe='')}/protection/required_status_checks", args
            return protection if isinstance(protection, _R) else _jq(args, protection, 0)
        if args[:2] == ["gh", "api"] and "/pulls?" in path:
            assert path == "repos/o/r/pulls?state=open&per_page=100", args
            if isinstance(pulls, _R):
                return pulls
            return _jq(args, [{"number": 5, "state": "open", "head": {"sha": HEAD_SHA}}] if pulls is None else pulls, 0)
        if args[0] == g.sys.executable:
            assert args[1] == str(g.FRESHNESS_SCRIPT), args
            if calls is not None:
                calls.append(("script", args, k["env"], k["cwd"]))
            if isinstance(fresh, Exception):
                raise fresh
            return fresh
        if args[:2] == ["gh", "api"] and "/jobs?" in path:
            run_id = re.search(r"/runs/(\d+)/jobs", path).group(1)
            jobs = [{"id": int(m.group(2)), "name": e.get("name"), "conclusion": e.get("conclusion") or None,
                     "steps": [{"name": "s"}] * (steps or {}).get(m.group(2), 0)}
                    for e in rollup or [] if id(e) not in {id(f) for f in forged}
                    and (m := g.RUN_ID.search(e.get("detailsUrl") or "")) and m.group(1) == run_id]
            jobs += (extra_jobs or {}).get(run_id, [])  # earlier attempts of a job: {"id","name","conclusion","steps"}
            return _jq(args, {"jobs": jobs}, api_rc)
        if args[:2] == ["gh", "api"]:
            assert f"head_sha={HEAD_SHA}" in path, args
            rows = {}
            for e in rollup or []:
                m = g.RUN_ID.search(e.get("detailsUrl") or "")
                if m and e.get("workflowName"):
                    rows[m.group(1)] = f".github/workflows/{e['workflowName'].lower().replace(' ', '-')}.yml"
            rows.update(paths or {})
            out = [{"id": int(i) if i.isdigit() else i, "path": pth, "event": (events or {}).get(i, "pull_request"),
                    "pull_requests": [{"number": n} for n in (owners or {}).get(i, [5])],
                    "display_title": (titles or {}).get(i, "feat: x"), "head_branch": (branches or {}).get(i, head_ref),
                    "head_repository": {"full_name": "o/r"}} for i, pth in rows.items() if pth]
            return _jq(args, {"workflow_runs": out}, api_rc)
        return _R(rc, json.dumps({"statusCheckRollup": rollup, "headRefOid": HEAD_SHA, "number": 5,
                                  "url": f"https://{host}/o/r/pull/5", "headRefName": head_ref,
                                  "headRepository": {"nameWithOwner": head_repo}, "baseRefName": base}), err)
    return run

_run = g.subprocess.run
def merge(cmd, **kw):
    g.subprocess.run = _gh(**kw)
    try:
        return g.check(cmd, "/r")
    finally:
        g.subprocess.run = _run

ok = [{"name": "pytest", "conclusion": "SUCCESS"}, {"name": "lint", "conclusion": "skipped"},
      {"context": "ci/x", "state": "SUCCESS"}, {"name": "n", "conclusion": "NEUTRAL"}]
assert "--admin" in merge("gh pr merge 5 --admin --squash", rollup=ok)
assert "never bypass" in merge("gh pr merge 5 --admin --auto", rollup=ok)
assert "never `--auto`" in merge("gh pr merge 5 --auto --squash --match-head-commit aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa", rollup=ok)
assert "pin the reviewed head" in merge("gh pr merge 5 --squash", rollup=ok)
# Codex P1 on #82 (round 7): an unset $SHA expands to an empty value; a short SHA is not a pin either.
assert "pin the reviewed head" in merge('gh pr merge 5 --squash --match-head-commit ""', rollup=ok)
assert "pin the reviewed head" in merge("gh pr merge 5 --squash --match-head-commit=", rollup=ok)
assert "pin the reviewed head" in merge("gh pr merge 5 --squash --match-head-commit abc1234", rollup=ok)
# Codex P2 on #82: --disable-auto merges nothing, so it needs no head pin or green checks.
assert merge("gh pr merge 5 --disable-auto", rollup=[]) is None
assert merge("gh -R o/r pr merge 5 --disable-auto", rollup=[]) is None
assert "never `--auto`" in merge("gh pr merge 5 --disable-auto --auto", rollup=ok)
assert "never bypass" in merge("gh pr merge 5 --disable-auto --admin", rollup=ok)
# Codex P1 on #82 (round 6): `--disable-auto=false` leaves the option off, so it merges: full checks.
assert "pin the reviewed head" in merge("gh pr merge 5 --disable-auto=false --squash", rollup=ok)
assert merge("gh pr merge 5 --disable-auto=true", rollup=[]) is None
assert "pin the reviewed head" in merge("gh pr merge 5 --body --disable-auto --squash", rollup=ok)
# 1.4.3: pflag bool flags are last-wins. `--disable-auto --disable-auto=false` merges: full checks.
assert "pin the reviewed head" in merge("gh pr merge 5 --disable-auto --disable-auto=false --squash", rollup=ok)
assert merge("gh pr merge 5 --disable-auto=false --disable-auto", rollup=[]) is None
assert "never `--auto`" in merge("gh pr merge 5 --auto=false --auto --squash", rollup=ok)
assert "never bypass" in merge("gh pr merge 5 --admin=0 --admin=1 --squash", rollup=ok)
assert merge("gh pr merge 5 --squash --match-head-commit aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa", rollup=ok) is None
assert merge("gh pr merge 5 --squash --match-head-commit=aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa", rollup=ok) is None
# Codex P1 on #82: the status lookup must target the -R/--repo repo, not the cwd repo.
def _gh_repo(want):
    def run(args, *a, **k):
        i = args.index("-R") if "-R" in args else -1
        if i < 0 or args[i + 1] != want:  # gh resolved the PR in the cwd repo: the live failure
            return _R(1, "", "Could not resolve to a PullRequest")
        return _R(0, json.dumps({"statusCheckRollup": ok}))
    return run
for c in ["gh -R owner/target pr merge 5 --squash --match-head-commit aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
          "gh pr merge 5 -R owner/target --squash --match-head-commit aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
          "gh pr merge 5 --repo owner/target --squash --match-head-commit aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
          "gh --repo=owner/target pr merge 5 --squash --match-head-commit aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
          "gh pr merge 5 -Rowner/target --squash --match-head-commit aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
          # Codex P2 on #82: repeated repo flags, last wins (as gh does), in every spelling.
          "gh -R owner/safe pr merge 5 -R owner/target --squash --match-head-commit aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
          "gh --repo=owner/safe pr merge 5 --repo owner/target --squash --match-head-commit aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
          "gh -Rowner/safe pr merge 5 --repo=owner/target --squash --match-head-commit aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
          "gh --repo owner/safe pr merge 5 -Rowner/target --squash --match-head-commit aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
          # Codex P2 on #82 (round 6): a value flag consumes the next token, so a repo-looking
          # --body/-t value is text, not a repo, and a value-looking --disable-auto is not a flag.
          "gh -R owner/target pr merge 5 --body --repo=owner/green --squash --match-head-commit aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
          "gh -R owner/target pr merge 5 -t -Rowner/green --squash --match-head-commit aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
          "gh pr merge 5 -R owner/target --body -R --squash --match-head-commit aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"]:
    g.subprocess.run = _gh_repo("owner/target")
    try:
        assert g.check(c, "/r") is None, (c, g.check(c, "/r"))
    finally:
        g.subprocess.run = _run
# Codex P1 on #82 (round 3 of repo parsing): clustered short flags carrying R fail closed.
for c in ["gh pr merge 5 -dR owner/target --squash --match-head-commit aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
          "gh pr merge 5 -dRowner/target --squash --match-head-commit aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
          "gh pr merge 5 -Rd --squash --match-head-commit aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
          "gh pr merge 5 --squash --match-head-commit aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa -R"]:
    g.subprocess.run = _gh_repo("owner/target")
    try:
        assert "standalone `-R owner/repo`" in (g.check(c, "/r") or ""), c
    finally:
        g.subprocess.run = _run
g.subprocess.run = _gh_repo("owner/target")
try:
    assert "Could not resolve" in g.check("gh pr merge 5 --squash --match-head-commit aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa", "/r")
finally:
    g.subprocess.run = _run
# prevost#379 P2: `--admin=false` / `--auto=false` turn the option off, so the call takes the normal checks.
assert merge("gh pr merge 5 --admin=false --squash --match-head-commit aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa", rollup=ok) is None
assert merge("gh pr merge 5 --auto=false --squash --match-head-commit aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa", rollup=ok) is None
assert "never bypass" in merge("gh pr merge 5 --admin=true --squash --match-head-commit aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa", rollup=ok)
# prevost#379 P1: any short-flag cluster fails closed (`-st 5 6`: gh merges 6 with title 5).
for c in ["gh pr merge -st 5 6 --match-head-commit aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa", "gh pr merge 6 -sd --match-head-commit aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"]:
    assert "can't parse this merge" in merge(c, rollup=ok), c
# prevost#379 P1: the status lookup runs in the merge's dir. Since 1.7.0 a merge runs alone, so a `cd` or
# `env -C` in the merge command refuses (`cd a || cd b` picked the wrong clone) and the dir is the hook's cwd.
def _gh_cwd(want):
    def run(args, *a, cwd=None, **k):
        rollup = ok if cwd == want else [{"name": "pytest", "conclusion": "FAILURE"}]
        return _R(0, json.dumps({"statusCheckRollup": rollup}))
    return run
for c in ("cd /other && gh pr merge 5 --squash --match-head-commit aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
          "env -C /other gh pr merge 5 --squash --match-head-commit aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"):
    assert "run the merge on its own" in (merge(c, rollup=ok) or ""), c
for c, want in [("gh pr merge 5 --squash --match-head-commit aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa", "/r")]:
    g.subprocess.run = _gh_cwd(want)
    try:
        assert g.check(c, "/r") is None, (c, g.check(c, "/r"))
        g.subprocess.run = _gh_cwd("/r" if want != "/r" else "/x")
        assert "not all green" in (g.check(c, "/r") or ""), c
    finally:
        g.subprocess.run = _run
assert "run the merge on its own" in merge("cd $D && gh pr merge 5 --squash --match-head-commit aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa", rollup=ok)
# claude-skills#83 Codex: a cd in a background job / pipeline stage doesn't reach the merge: fail closed.
for c in ["cd /other & gh pr merge 5 --squash --match-head-commit aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
          "cd /other | gh pr merge 5 --squash --match-head-commit aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
          "cd /other |& gh pr merge 5 --squash --match-head-commit aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
          "cd /other &>/dev/null & gh pr merge 5 --squash --match-head-commit aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"]:
    assert "run the merge on its own" in (merge(c, rollup=ok) or ""), c
# Round 7: a redirection can hide a flag or a second command, so a merge takes none.
for c in ["gh pr merge 5 --squash --match-head-commit aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa 2>&1", "gh pr merge 5 --squash --match-head-commit aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa &>/dev/null", "gh pr merge 5 --squash --match-head-commit aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa >&2", "gh pr merge 5 --squash --match-head-commit aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa >/tmp/merge.log 2>&1"]:
    assert "run the merge on its own" in (merge(c, rollup=ok) or ""), c
# Quoted operators are not pipeline boundaries.
for c in ["gh pr merge 5 -b 'a | b & c' --squash --match-head-commit aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"]:
    assert merge(c, rollup=ok) is None, (c, merge(c, rollup=ok))
# Backtick dirs are as unresolved as $(…); an explicit -R makes the dir irrelevant.
assert "run the merge on its own" in merge("cd `pwd`/x && gh pr merge 5 --squash --match-head-commit aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa", rollup=ok)
g.subprocess.run = _gh_repo("owner/target")
try:
    for c in ['cd "$D" && gh pr merge 5 -R owner/target --squash --match-head-commit aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa',
              "cd `x` && gh pr merge 5 -R owner/target --squash --match-head-commit aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"]:
        assert "run the merge on its own" in (g.check(c, "/r") or ""), c
finally:
    g.subprocess.run = _run
assert merge("gh pr merge https://github.com/o/r/pull/5 -t 'x y' --merge --match-head-commit aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa", rollup=ok) is None
for bad, name in [({"name": "pytest", "conclusion": "CANCELLED"}, "pytest: CANCELLED"),
                  ({"name": "pytest", "conclusion": ""}, "pytest: PENDING"),
                  ({"name": "pytest", "conclusion": "FAILURE"}, "pytest: FAILURE"),
                  ({"context": "ci/x", "state": "PENDING"}, "ci/x: PENDING"),
                  ({"context": "ci/x", "state": "FAILURE"}, "ci/x: FAILURE")]:
    m = merge("gh pr merge 5 --squash --match-head-commit aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa", rollup=ok + [bad])
    assert m and name in m and "--watch --fail-fast" in m, (bad, m)
# Only the LATEST run per check name counts: a historical red Review Gate run must not block
# once a newer run of the same check is green (every new PR leaves one, nevar-design#7).
_run_ids = iter(range(1000, 10**6))
def run(name, concl, at, wf="Review Gate"):  # each call is its own workflow run, as gh reports it
    return {"name": name, "workflowName": wf, "conclusion": concl, "startedAt": at,
            "detailsUrl": "https://github.com/o/r/actions/runs/{0}/job/{0}".format(next(_run_ids))}
old_red = [run("Review Gate", "FAILURE", "2026-11-15T10:00:00Z"), run("Review Gate", "CANCELLED", "2026-11-15T10:05:00Z")]
latest_ok = run("Review Gate", "SUCCESS", "2026-11-15T10:10:00Z")
assert merge("gh pr merge 5 --squash --match-head-commit aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa", rollup=ok + old_red + [latest_ok]) is None
assert merge("gh pr merge 5 --squash --match-head-commit aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa", rollup=ok + [latest_ok] + old_red) is None  # order-independent
m = merge("gh pr merge 5 --squash --match-head-commit aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa", rollup=ok + [run("Review Gate", "SUCCESS", "2026-11-15T10:00:00Z"),
                                                   run("Review Gate", "FAILURE", "2026-11-15T10:10:00Z")])
assert m and "Review Gate: FAILURE" in m, m  # newest red still blocks
m = merge("gh pr merge 5 --squash --match-head-commit aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa", rollup=ok + [run("Review Gate", "SUCCESS", "2026-11-15T10:00:00Z"),
                                                   run("Review Gate", "", "2026-11-15T10:10:00Z")])
assert m and "Review Gate: PENDING" in m, m  # a re-run in flight blocks
m = merge("gh pr merge 5 --squash --match-head-commit aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa", rollup=ok + old_red + [latest_ok, run("pytest", "FAILURE", "2026-11-15T10:00:00Z", "CI")])
assert m and "pytest: FAILURE" in m and "Review Gate" not in m, m  # other checks stay independent
# a queued rerun has no startedAt: it still beats the older green run and blocks
m = merge("gh pr merge 5 --squash --match-head-commit aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa", rollup=ok + [latest_ok, {"name": "Review Gate", "workflowName": "Review Gate", "conclusion": "", "status": "QUEUED", "startedAt": None}])
assert m and "Review Gate: PENDING" in m, m
# 1.4.3: same-second reruns: a SUCCESS must not hide a FAILURE, in either list order
for pair in ([run("Review Gate", "FAILURE", "2026-11-15T10:10:00Z"), latest_ok],
             [latest_ok, run("Review Gate", "FAILURE", "2026-11-15T10:10:00Z")]):
    m = merge("gh pr merge 5 --squash --match-head-commit aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa", rollup=ok + pair)
    assert m and "Review Gate: FAILURE" in m, (pair, m)
# ...and ids do not order them either: same-run sibling jobs (higher job id) and different runs alike
def job_run(concl, run_id, job_id):
    return dict(run("Review Gate", concl, "2026-11-15T10:10:00Z"),
                detailsUrl=f"https://github.com/o/r/actions/runs/{run_id}/job/{job_id}")
for pair in ([job_run("FAILURE", 100, 1), job_run("SUCCESS", 100, 2)], [job_run("SUCCESS", 100, 2), job_run("FAILURE", 100, 1)],
             [job_run("FAILURE", 100, 1), job_run("SUCCESS", 101, 2)], [job_run("SUCCESS", 101, 2), job_run("FAILURE", 100, 1)]):
    m = merge("gh pr merge 5 --squash --match-head-commit aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa", rollup=ok + pair)
    assert m and "Review Gate: FAILURE" in m, (pair, m)
# 1.4.5 (nevar-fund #25 Codex P1): identity is the run id, not the name. A distinct same-named job
# in the SAME run (e.g. one with `needs:`) that starts later and is green must not hide a failed one.
def at_job(concl, run_id, job_id, at):
    return dict(run("Review Gate", concl, at), detailsUrl=f"https://github.com/o/r/actions/runs/{run_id}/job/{job_id}")
for pair in ([at_job("FAILURE", 100, 1, "2026-11-15T10:00:00Z"), at_job("SUCCESS", 100, 2, "2026-11-15T10:10:00Z")],
             [at_job("SUCCESS", 100, 2, "2026-11-15T10:10:00Z"), at_job("FAILURE", 100, 1, "2026-11-15T10:00:00Z")]):
    m = merge("gh pr merge 5 --squash --match-head-commit aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa", rollup=ok + pair)
    assert m and "Review Gate: FAILURE" in m, (pair, m)
# ...while a newer run of the workflow (a true rerun) still supersedes the older run's failure,
assert merge("gh pr merge 5 --squash --match-head-commit aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa", rollup=ok + [
    at_job("FAILURE", 100, 1, "2026-11-15T10:00:00Z"), at_job("SUCCESS", 101, 5, "2026-11-15T10:10:00Z")]) is None
# even when the old run's own later sibling job started after the new run did,
assert merge("gh pr merge 5 --squash --match-head-commit aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa", rollup=ok + [
    at_job("FAILURE", 100, 1, "2026-11-15T10:00:00Z"), at_job("SUCCESS", 100, 2, "2026-11-15T10:20:00Z"),
    at_job("SUCCESS", 101, 5, "2026-11-15T10:10:00Z")]) is None
# and every same-named job of that newest run must be green.
m = merge("gh pr merge 5 --squash --match-head-commit aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa", rollup=ok + [
    at_job("SUCCESS", 100, 1, "2026-11-15T10:00:00Z"), at_job("SUCCESS", 101, 5, "2026-11-15T10:10:00Z"),
    at_job("FAILURE", 101, 6, "2026-11-15T10:15:00Z")])
assert m and "Review Gate: FAILURE" in m, m
# #88 Codex P1 (r4582093085): a run's start spans ALL its jobs. Run 100 starts 10:00 (build) and its
# dependency-delayed `gate` goes green at 10:20; run 101 starts 10:10 and its `gate` fails at 10:15.
def wf_job(name, concl, run_id, job_id, at):
    return {"name": name, "workflowName": "CI", "conclusion": concl, "startedAt": at,
            "detailsUrl": f"https://github.com/o/r/actions/runs/{run_id}/job/{job_id}"}
m = merge("gh pr merge 5 --squash --match-head-commit aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa", rollup=ok + [
    wf_job("build", "SUCCESS", 100, 1, "2026-11-15T10:00:00Z"), wf_job("gate", "SUCCESS", 100, 2, "2026-11-15T10:20:00Z"),
    wf_job("build", "SUCCESS", 101, 3, "2026-11-15T10:10:00Z"), wf_job("gate", "FAILURE", 101, 4, "2026-11-15T10:15:00Z")])
assert m and "gate: FAILURE" in m, m
# #88 Codex P1 (r4582226134): without a parsable run id the run identity is unknown, so a later
# green job must not supersede an earlier failed one (missing or unrecognized detailsUrl alike).
for url in (None, "https://example.com/not-a-job"):
    m = merge("gh pr merge 5 --squash --match-head-commit aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa", rollup=ok + [
        {"name": "Review Gate", "workflowName": "Review Gate", "conclusion": "FAILURE", "startedAt": "2026-11-15T10:00:00Z", "detailsUrl": url},
        {"name": "Review Gate", "workflowName": "Review Gate", "conclusion": "SUCCESS", "startedAt": "2026-11-15T10:10:00Z", "detailsUrl": url}])
    assert m and "Review Gate: FAILURE" in m, (url, m)
# 1.4.6 (nevar-integrations#11 Codex P1 r4582423865): workflow identity is the run's file path, not
# its editable `name:`. A PR-added workflow also named `CI` with a later green `Foundation checks` job
# must not supersede the real CI run's failed `Foundation checks`.
real = wf_job("Foundation checks", "FAILURE", 200, 1, "2026-11-15T10:00:00Z")
fake = wf_job("Foundation checks", "SUCCESS", 201, 2, "2026-11-15T10:10:00Z")
for paths in ({"200": ".github/workflows/ci.yml", "201": ".github/workflows/sneaky.yml"},  # two paths, one name
              {"201": None},  # the API does not list the newer run: unresolved, supersedes nothing
              {"200": ".github/workflows/ci.yml", "201": ".github/workflows/ci.yml", "x": "y"}):
    pr_merge = "gh pr merge 5 --squash --match-head-commit aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
    g.subprocess.run = _gh(rollup=ok + [real, fake], paths=paths)
    try:
        m = g.check(pr_merge, "/r")
    finally:
        g.subprocess.run = _run
    if paths["201"] == ".github/workflows/ci.yml":
        assert m is None, (paths, m)  # a true rerun of the same workflow file still supersedes
    else:
        assert m and "Foundation checks: FAILURE" in m, (paths, m)
# One workflow file, two events: a newer green pull_request run never supersedes an older red
# pull_request_target run of the same file (identity is (path, event, job name)).
for events, blocked in (({"200": "pull_request_target", "201": "pull_request"}, True),
                        ({"200": "pull_request", "201": "pull_request"}, False)):
    g.subprocess.run = _gh(rollup=ok + [real, fake], paths={"200": ".github/workflows/ci.yml", "201": ".github/workflows/ci.yml"},
                           events=events)
    try:
        m = g.check("gh pr merge 5 --squash --match-head-commit aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa", "/r")
    finally:
        g.subprocess.run = _run
    assert bool(m) is blocked and (not blocked or "Foundation checks: FAILURE" in m), (events, m)
# #90 Codex P1 (r4582487271): a custom green check whose writable detailsUrl names a job in a newer
# legitimate run of the same workflow file is not that run's job, so it supersedes nothing.
newer_build = wf_job("build", "SUCCESS", 202, 7, "2026-11-15T10:10:00Z")
custom = wf_job("Foundation checks", "SUCCESS", 202, 7, "2026-11-15T10:11:00Z")  # borrows job 7's URL
for bad in (dict(custom), dict(custom, detailsUrl="https://github.com/o/r/actions/runs/202/job/99")):
    g.subprocess.run = _gh(rollup=ok + [real, newer_build, bad], forged=(bad,))
    try:
        m = g.check("gh pr merge 5 --squash --match-head-commit aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa", "/r")
    finally:
        g.subprocess.run = _run
    assert m and "Foundation checks: FAILURE" in m, (bad, m)
# 1.4.7 (nevar-fund#27 Codex P1 r4582757746): two PRs share a head sha (one branch into staging and
# main), so the rollup holds both PRs' runs. PR 6's newer green run must not supersede PR 5's failed run.
def guarded(**kw):
    g.subprocess.run = _gh(rollup=ok + [real, fake], paths={"200": ".github/workflows/ci.yml", "201": ".github/workflows/ci.yml"}, **kw)
    try:
        return g.check("gh pr merge 5 --squash --match-head-commit aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa", "/r")
    finally:
        g.subprocess.run = _run
for kw in ({"owners": {"201": [6]}},  # the other PR's run
           {"owners": {"201": [5, 6]}},  # GitHub lists both PRs: ambiguous
           {"owners": {"201": []}},  # no PR association (fork): unresolved
           {"branches": {"201": "other"}},  # another branch's run
           {"titles": {"201": "Review Gate - PR #6"}}):  # review-gate 3.2.6 run-name names PR 6
    m = guarded(**kw)
    assert m and "Foundation checks: FAILURE" in m, (kw, m)
assert guarded(titles={"201": "Review Gate - PR #5"}) is None  # this PR's own rerun still supersedes
# ...and an attributed older run of another PR does not get superseded by this PR's run either: it
# was never this PR's, so it stays in the rollup and must be green on its own.
m = guarded(owners={"200": [6]})
assert m and "Foundation checks: FAILURE" in m, m
# 1.4.7 (#90 Codex P2, Tracker 41a4efecc95a81c19402cec8c8b9606d): lookups return JSON, not @tsv, so a
# job name with a backslash or a tab matches its rollup entry and a newer run still supersedes.
odd = "build\\x\ty"
g.subprocess.run = _gh(rollup=ok + [wf_job(odd, "FAILURE", 210, 1, "2026-11-15T10:00:00Z"),
                                    wf_job(odd, "SUCCESS", 211, 2, "2026-11-15T10:10:00Z")])
try:
    assert g.check("gh pr merge 5 --squash --match-head-commit aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa", "/r") is None
finally:
    g.subprocess.run = _run
# 1.4.7 (#90 Codex P2, Tracker 41a4efecc95a811eb3d3f532769d9091): a URL selector or an Enterprise
# `-R HOST/OWNER/REPO` makes the lookups use the PR's own host and repo, never the cwd's.
for c in ["gh pr merge https://ghe.example.com/o/r/pull/5 --squash --match-head-commit aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
          "gh pr merge 5 -R ghe.example.com/o/r --squash --match-head-commit aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"]:
    _calls = []
    g.subprocess.run = _gh(rollup=ok + old_red + [latest_ok], host="ghe.example.com", calls=_calls)
    try:
        assert g.check(c, "/other-checkout") is None, (c, g.check(c, "/other-checkout"))
    finally:
        g.subprocess.run = _run
    assert _calls, c
# the Actions API failing resolves nothing, so nothing is superseded (fail closed)
m = merge("gh pr merge 5 --squash --match-head-commit aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa", rollup=ok + old_red + [latest_ok], api_rc=1)
assert m and "Review Gate: FAILURE" in m, m
# #90 Codex P2 (r4582534724): every gh call shares one deadline under the hook's 20 s timeout. Each
# call here "takes" 6 s, so the newer run's jobs lookup is past the 15 s budget: it is skipped, that
# run supersedes nothing (fail closed), and no call is ever given a timeout past the deadline.
_clock, _timeouts, _gh_slow = [0.0], [], _gh(rollup=ok + [real, fake], paths={"200": ".github/workflows/ci.yml", "201": ".github/workflows/ci.yml"})
def _slow(args, *a, **k):
    _timeouts.append((_clock[0], k["timeout"]))
    _clock[0] += 6
    return _gh_slow(args, *a, **k)
g.subprocess.run, _mono, g.time.monotonic = _slow, g.time.monotonic, lambda: _clock[0]
try:
    m = g.check("gh pr merge 5 --squash --match-head-commit aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa", "/r")
finally:
    g.subprocess.run, g.time.monotonic = _run, _mono
assert m and ("Foundation checks: FAILURE" in m or g.OUT_OF_TIME in m), m  # refused either way
# (the two runs to look up each add PER_RUN_EXTRA_S to the base budget)
assert len(_timeouts) == 3 and all(t0 + t <= g.GH_BUDGET_S + 2 * g.PER_RUN_EXTRA_S for t0, t in _timeouts), _timeouts
# 1.8.2 (nevar-mail#1304): a rollup of 38 entries, 30 of them SUCCESS jobs across ten runs, plus six Review Gate runs
# (five superseded red, one green). Each gh call "takes" 1.2 s. The old guard looked up all sixteen runs, spent
# the 15 s budget, left the red Review Gate runs unresolved and refused a green PR; now only the six Review Gate
# runs are looked up, the old red ones are superseded, and the merge goes through.
_big = [wf_job(f"job{i}", "SUCCESS", 300 + i // 3, 1000 + i, "2026-11-15T09:00:00Z") for i in range(30)]
_gates = [at_job("FAILURE", 400 + i, 2000 + i, f"2026-11-15T10:0{i}:00Z") for i in range(5)] + [at_job("SUCCESS", 405, 2005, "2026-11-15T10:09:00Z")]
_clock, _calls_big = [0.0], []
_gh_big = _gh(rollup=_big + _gates, calls=_calls_big)
def _slow_big(args, *a, **k):
    _clock[0] += 1.2
    return _gh_big(args, *a, **k)
g.subprocess.run, _mono, g.time.monotonic = _slow_big, g.time.monotonic, lambda: _clock[0]
try:
    m = g.check("gh pr merge 5 --squash --match-head-commit aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa", "/r")
finally:
    g.subprocess.run, g.time.monotonic = _run, _mono
assert m is None, m
_paths = [next(x for x in c if x.startswith("repos/")) for c in _calls_big]
_jobs_runs = {re.search(r"/runs/(\d+)/jobs", p).group(1) for p in _paths if "/jobs?" in p}
assert _jobs_runs == {str(400 + i) for i in range(6)}, _jobs_runs  # no jobs lookup for the all-SUCCESS runs
# Codex P2 (PR 225): same-named jobs in unrelated workflows do not pull their runs into the lookups: ten green
# `Review Gate` jobs of other workflows plus the six real runs still look up only the six.
_other = [dict(wf_job("Review Gate", "SUCCESS", 500 + i, 3000 + i, "2026-11-15T09:00:00Z"), workflowName=f"Other{i}") for i in range(10)]
_clock, _calls_big = [0.0], []
_gh_big = _gh(rollup=_other + _gates, calls=_calls_big)
g.subprocess.run, _mono, g.time.monotonic = _slow_big, g.time.monotonic, lambda: _clock[0]
try:
    m = g.check("gh pr merge 5 --squash --match-head-commit aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa", "/r")
finally:
    g.subprocess.run, g.time.monotonic = _run, _mono
assert m is None, m
_jobs_runs = {re.search(r"/runs/(\d+)/jobs", next(x for x in c if x.startswith("repos/"))).group(1)
              for c in _calls_big if "/jobs?" in next(x for x in c if x.startswith("repos/"))}
assert _jobs_runs == {str(400 + i) for i in range(6)}, _jobs_runs
# Codex P1 (PR 225, rounds 1 and 2): a lookup a time limit cut short never falls back to the all-green rule, whichever
# lookup it is. The mocks raise TimeoutExpired as gh does; the policy is valid and pins a check this head lacks.
_MERGE = "gh pr merge 5 --squash --match-head-commit aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
_SEC = {"schema": 1, "required": [{"name": "security scan", "workflow": ".github/workflows/sec.yml", "event": "pull_request"}]}
def _cut(rollup, hit, policy=NOT_FOUND, **kw):
    """Merge check where the gh api call whose path contains `hit` times out (TimeoutExpired); returns the verdict."""
    _inner = _gh(rollup=rollup, policy=policy, **kw)
    def _run_cut(args, *a, **k):
        if args[:2] == ["gh", "api"] and hit in next(x for x in args if x.startswith("repos/")):
            raise g.subprocess.TimeoutExpired(args, k.get("timeout", 15))
        return _inner(args, *a, **k)
    g.subprocess.run = _run_cut
    try:
        return g.check(_MERGE, "/r")
    finally:
        g.subprocess.run = _run
m = _cut(_gates, "/contents/", policy=_SEC)  # the policy lookup times out
assert m is not None and g.OUT_OF_TIME in m and g.CUT_SHORT, m
m = _cut(_gates, "/runs/405/jobs")  # a jobs lookup times out: run_jobs drops the reason, so only the record shows it
assert m is not None and g.OUT_OF_TIME in m and g.CUT_SHORT, m
# the same for a superseded older run whose jobs lookup is cut short: its SUCCESS jobs must not be taken as proof
m = _cut(_gates, "/runs/402/jobs")
assert m is not None and g.OUT_OF_TIME in m and g.CUT_SHORT, m
# Codex P2 (PR 225, round 2): a fast API error followed by a slow successful lookup is not a time-out; the all-green
# rule still applies for errors that are not time limits
_clock = [0.0]
_calls_slow = []
_gh_slow = _gh(rollup=[wf_job("Review Gate", "SUCCESS", 700, 5000, "2026-11-15T09:00:00Z")], rules=_R(1, "", "403"),
               policy={"schema": 1, "required": []}, calls=_calls_slow)
def _slow_ok(args, *a, **k):
    p_ = next((x for x in args if x.startswith("repos/")), "")
    _clock[0] += 13 if "/protection/" in p_ else 0.5
    return _gh_slow(args, *a, **k)
g.subprocess.run, _mono, g.time.monotonic = _slow_ok, g.time.monotonic, lambda: _clock[0]
try:
    m = g.check(_MERGE, "/r")
finally:
    g.subprocess.run, g.time.monotonic = _run, _mono
assert m is None, m
assert any("/rules/branches/" in next(x for x in c if x.startswith("repos/")) for c in _calls_slow), "fixture never reached the rules lookup"
assert any("/protection/" in next(x for x in c if x.startswith("repos/")) for c in _calls_slow), "fixture never reached protection"
# Codex P2 (PR 225, round 3): the budget extension is load-bearing. Every call takes 1.5 s; the lookups for six runs
# end past the plain 15 s budget but inside the extended one, and the merge goes through.
_clock = [0.0]
_gh_ext = _gh(rollup=_gates, policy={"schema": 1, "required": []})
def _ext(args, *a, **k):
    _clock[0] += 1.5
    return _gh_ext(args, *a, **k)
g.subprocess.run, _mono, g.time.monotonic = _ext, g.time.monotonic, lambda: _clock[0]
try:
    m = g.check(_MERGE, "/r")
finally:
    g.subprocess.run, g.time.monotonic = _run, _mono
assert m is None and _clock[0] > g.GH_BUDGET_S, (m, _clock[0])
# Codex P2 (PR 225): twelve runs to look up still extend the merge check's budget by at most RUN_EXTRA_MAX_S, and
# never past the hook's own budget (a promotion's freshness check keeps its time): once under the normal hook
# budget (the 5 s cap binds), once under a hook budget tighter than the extension (the hook clamp binds).
_reds = [at_job("FAILURE", 600 + i, 4000 + i, f"2026-11-15T10:{i:02d}:00Z") for i in range(12)]
for _hb_set, _ceiling in ((None, g.GH_BUDGET_S + g.RUN_EXTRA_MAX_S), (g.GH_BUDGET_S + 2, g.GH_BUDGET_S + 2)):
    _clock, _tos = [0.0], []
    _gh_cap = _gh(rollup=_reds)
    def _slow_cap(args, *a, **k):
        _tos.append(_clock[0] + k["timeout"])
        _clock[0] += 3
        return _gh_cap(args, *a, **k)
    g.subprocess.run, _mono, g.time.monotonic = _slow_cap, g.time.monotonic, lambda: _clock[0]
    _hb = g.HOOK_BUDGET_S
    if _hb_set:
        g.HOOK_BUDGET_S = _hb_set
    try:
        m = g.check(_MERGE, "/r")
    finally:
        g.subprocess.run, g.time.monotonic, g.HOOK_BUDGET_S = _run, _mono, _hb
    assert m is not None and max(_tos) <= _ceiling, (_hb_set, m, _tos)
# a red job in a run that also holds SUCCESS jobs still blocks, and a run is looked up with all its jobs
m = merge("gh pr merge 5 --squash --match-head-commit aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa", rollup=_big + [at_job("FAILURE", 400, 2000, "2026-11-15T10:00:00Z")])
assert m and "Review Gate: FAILURE" in m, m
# an older run still in progress does not outrank a newer green run
assert merge("gh pr merge 5 --squash --match-head-commit aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa", rollup=ok + [run("Review Gate", "", "2026-11-15T10:00:00Z"), latest_ok]) is None
# an undated completed rerun cannot be ordered, so it fails closed
m = merge("gh pr merge 5 --squash --match-head-commit aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa", rollup=ok + [latest_ok, {"name": "Review Gate", "workflowName": "Review Gate", "conclusion": "CANCELLED", "startedAt": None}])
assert m and "Review Gate: CANCELLED" in m, m
# gh emits the zero time, not null, for a missing startedAt
m = merge("gh pr merge 5 --squash --match-head-commit aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa", rollup=ok + [latest_ok, {"name": "Review Gate", "workflowName": "Review Gate", "conclusion": "CANCELLED", "startedAt": "0001-01-01T00:00:00Z"}])
assert m and "Review Gate: CANCELLED" in m, m
# same-named third-party check runs from different apps are never collapsed
m = merge("gh pr merge 5 --squash --match-head-commit aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa", rollup=ok + [{"__typename": "CheckRun", "name": "scan", "conclusion": "FAILURE", "startedAt": "2026-11-15T10:00:00Z"},
                                                   {"__typename": "CheckRun", "name": "scan", "conclusion": "SUCCESS", "startedAt": "2026-11-15T10:05:00Z"}])
assert m and "scan: FAILURE" in m, m
# a check run and a same-named status context are separate requirements
m = merge("gh pr merge 5 --squash --match-head-commit aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa", rollup=ok + [{"__typename": "CheckRun", "name": "deploy", "conclusion": "FAILURE", "startedAt": "2026-11-15T10:00:00Z"},
                                                   {"__typename": "StatusContext", "context": "deploy", "state": "SUCCESS"}])
assert m and "deploy: FAILURE" in m, m
assert "no checks" in merge("gh pr merge 5 --squash --match-head-commit aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa", rollup=[])
assert "no checks" in merge("gh pr merge 5 --match-head-commit aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa", rollup=None)
m = merge("gh pr merge 5 --match-head-commit aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa", rc=1, err="no pull requests found")
assert m and "no pull requests found" in m
assert merge("gh pr view 5 && echo done", rollup=[]) is None

for c in ["while true; do gh pr checks 12 | grep -q pending || break; sleep 30; done",
          "sleep 60 && gh pr view 12", "gh run watch 9; sleep 1", "until gh run list; do sleep 5; done",
          "for i in 1 2; do sleep 10\n gh pr status\n done", "while true; do GH pr checks 5; sleep 5; done"]:
    assert "never poll" in (g.check(c, "/r") or ""), c
for c in ["gh pr checks 12 --watch --fail-fast", "sleep 5", "gh pr view 12", "echo gh pr checks; sleep 5",
          "sleep 5 # gh pr checks 12", "cat <<EOF\ngh pr checks 12\nEOF\nsleep 5"]:
    assert g.check(c, "/r") is None, c
# A comment ending in a backslash is not continued: the merge on the next line is a real command (it was folded into the comment).
_adm = "gh pr merge 5 -R bernierllc/x --admin"
assert "--admin" in (g.check(_adm, "/r") or "")
assert "--admin" in (g.check("# note \\\n" + _adm, "/r") or "")
assert "--admin" in (g.check("echo hi # note \\\n" + _adm, "/r") or "")
assert g.join_continuations("# note \\\nls") == "# note \\\nls"
assert g.join_continuations("echo a\\\nb") == "echo ab"
# One sleep and one read after a merge is a verify; a loop or a repeated read after it is still a poll.
_sha = "a" * 40
_m = f"gh pr merge 5 -R bernierllc/x --squash --match-head-commit {_sha}"
_v = "gh pr view 5 -R bernierllc/x --json state"
assert "never poll" not in (g.check(f"{_m} && sleep 20 && {_v}", "/r") or "")
for c in (f"{_m} && for i in 1 2 3; do sleep 20; {_v}; done", f"{_m} && until {_v}; do sleep 5; done",
          f"{_m} && sleep 20 && {_v} && sleep 20 && {_v}", f"{_m} && sleep 20 && {_v} && {_v}"):
    assert "never poll" in (g.check(c, "/r") or ""), c
# The exemption is exactly merge, one sleep, one read: repeated execution of the read, and words inside an
# argument that look like a merge, never earn it (Codex on #189).
for c in (f"{_m}; sleep 20; seq 1 10 | xargs -I{{}} {_v}", f"{_m}; sleep 20; watch -n 5 gh pr view 5; gh pr view 5",
          "gh help pr merge; sleep 60; gh pr view 12", "gh pr view 5 --json state --jq '\"gh pr merge\"'; sleep 20",
          "gh api /x -f title=\"pr merge\"; sleep 20; gh pr view 5", f"{_m}; {_v}; sleep 20"):
    assert "never poll" in (g.check(c, "/r") or ""), c
# Calls that merge nothing never earn the verify exception: --disable-auto (also true-valued), --help (Codex P2 on #189).
_dis = "gh pr merge 5 -R bernierllc/x --disable-auto"
for c in (f"{_dis}; sleep 20; {_v}", f"{_dis}=true; sleep 20; {_v}", f"{_dis}=1 && sleep 20 && {_v}",
          "gh pr merge 5 -R bernierllc/x --help; sleep 20; " + _v, "gh pr merge -h; sleep 20; " + _v,
          # Any of the three among the tokens blocks, whatever the others say (no last-wins, Codex P2 on #189).
          f"{_dis}=false && sleep 20 && {_v}", f"{_dis} --help=false; sleep 20; {_v}",
          f"gh pr merge 5 -R bernierllc/x --help --disable-auto=false; sleep 20; {_v}"):
    assert "never poll" in (g.check(c, "/r") or ""), c
# The real merge's verify stays allowed.
assert "never poll" not in (g.check(f"{_m} && sleep 20 && {_v}", "/r") or "")
# A comment that follows a continued line is still a comment, and bash ends it at its newline (Codex P1 on #189).
for c in ("echo hi \\\n# note \\\n" + _adm, "echo hi \\\n# note\n" + _adm):
    assert "--admin" in (g.check(c, "/r") or ""), c
assert g.shell_comments("echo hi \\\n# note \\\nls") == ["# note \\"]
assert g.shell_comments("echo hi\\\n#x\nls") == []  # no space before the `#` once the continuation is joined: not a comment
# 1.5.0: a posted comment that mentions the Codex bot is blocked (Matt's quota); `# codex-review-ok: <reason>` allows it
import tempfile as _tf
import os
M = "@" + "codex"
_blocked = lambda c, cwd="/r": (g.check(c, cwd) or "").startswith("Blocked: this comment mentions the Codex bot")
for c in (f'gh pr comment 119 --body "{M} review"', f"gh pr comment 119 -b '{M} review'",
          f'gh issue comment 7 --body="{M.upper()} please review"', f'gh -R o/r pr comment 5 --body "{M} review"',
          f'gh pr review 5 --comment -b "{M} review"',
          f"gh api repos/o/r/issues/5/comments -f body='{M} review'",
          f"gh api -X POST repos/o/r/issues/5/comments --raw-field body='{M} review'",
          f"gh pr comment 5 --body-file - <<'EOF'\nplease\n{M} review\nEOF",
          f"cd wt && gh pr comment 5 --body '{M} review'"):
    assert _blocked(c), c
    assert g.check(c + f"  # codex-review-ok: Matt asked for a Codex pass on this head", "/r") is None, c
# the marker needs a reason and must be a shell comment, not quoted text
assert _blocked(f'gh pr comment 5 --body "{M} review"  # codex-review-ok:')
assert _blocked(f'gh pr comment 5 --body "{M} review codex-review-ok: x"')
# Codex P1 on #120: the marker inside the quoted body or a heredoc is sent text, not an override
for c in (f"gh pr comment 5 --body '{M} review # codex-review-ok: bypass'",
          f'gh pr comment 5 --body "{M} review  # codex-review-ok: bypass"',
          f"gh pr comment 5 --body-file - <<'EOF'\n{M} review\n# codex-review-ok: bypass\nEOF"):
    assert _blocked(c), c
assert g.check("git -C wt/$w merge origin/staging  # sync-base: real conflict in x.py", "/r") is None
assert g.check("git -C wt/$w merge origin/staging && echo '# sync-base: nope'", "/r") is not None
# Sonnet P1 on #120: a body file written in the same command, or a stdin alias, can't be read by the hook
for c in (f"cat > /tmp/b-{os.getpid()}.md <<'EOF'\n{M} review\nEOF\ngh pr comment 5 --body-file /tmp/b-{os.getpid()}.md",
          f"printf '%s' '{M} review' > b.md && gh pr comment 5 -F b.md",
          f"gh pr comment 5 -F /dev/stdin <<'EOF'\n{M} review\nEOF", f"gh pr comment 5 -F /dev/fd/0 <<'EOF'\n{M} review\nEOF"):
    assert _blocked(c), c
# the override's colon is optional; it still needs a reason
assert g.check(f'gh pr comment 5 --body "{M} review"  # codex-review-ok Matt asked', "/r") is None
assert _blocked(f'gh pr comment 5 --body "{M} review"  # codex-review-ok')
assert _blocked(f'gh pr comment 5 --body "{M} review"  # codex-review-okay x')
# an email address is not a mention
assert not _blocked("gh pr comment 5 --body 'mail bob@codex.io'")
# not a post, not the bot, or the phrase only in an unrelated heredoc / read
for c in (f"cat > notes.md <<'EOF'\n{M} review\nEOF", f"git commit -q -F - <<'EOF'\nno {M} review\nEOF",
          f'gh pr comment 5 --body "{M}-helper and {M}x are not the bot"', "gh pr comment 5 --body 'Codex review done'",
          f"gh api repos/o/r/issues/5/comments --jq '.[] | select(.body | contains(\"{M}\"))'",
          f'gh pr view 5 --json body -q .body | grep "{M}"',
          f"cat <<'EOF' > b.md\n{M} review\nEOF\ngh pr comment 5 --body 'see the notes'"):
    assert not _blocked(c), c
# a body read from a file is scanned (--body-file, -F, gh api -F body=@file, --input), relative to cd
with _tf.TemporaryDirectory() as d:
    Path(d, "sub").mkdir()
    Path(d, "sub", "bad.md").write_text(f"Round 2\n{M} review\n")
    Path(d, "sub", "ok.md").write_text("Round 2, fallback attested\n")
    for c in ("gh pr comment 5 --body-file sub/bad.md", "gh pr comment 5 -F sub/bad.md",
              "gh pr comment 5 --body-file=sub/bad.md",
              "gh api repos/o/r/issues/5/comments -F body=@sub/bad.md", "gh api repos/o/r/issues/5/comments --input sub/bad.md",
              # Codex P2 on #120: pflag shorthand with the value attached
              "gh pr comment 5 -Fsub/bad.md", "gh pr comment 5 -F=sub/bad.md", "gh api repos/o/r/issues/5/comments -Fbody=@sub/bad.md",
              f"gh api repos/o/r/issues/5/comments -fbody='{M} review'"):
        assert _blocked(c, d), c
    for c in ("gh pr comment 5 --body-file sub/ok.md", "gh api repos/o/r/issues/5/comments -F body=@sub/ok.md",
              "gh pr comment 5 --body-file sub/missing.md"):
        assert not _blocked(c, d), c
    # 1.5.1, Codex on nevar-content #14: a body path the shell expands ($VAR, `cmd`, or relative under such a
    # cd) can't be read here, so the check fails closed with a fix; an absolute path under such a cd still reads.
    _unread = lambda c: (g.check(c, d) or "").startswith("Blocked: can't read the comment body file")
    for c in ('gh pr comment 1 --body-file "$BODY"', "gh pr comment 1 -F $F", "gh pr comment 1 -F`mktemp`",
              'gh issue comment 1 --body-file="${TMP}/b.md"', 'gh api repos/o/r/issues/1/comments -F body=@"$B"',
              'gh api repos/o/r/issues/1/comments --input "$B"', 'cd "$WT" && gh pr comment 1 -F b.md'):
        assert _unread(c), c
        assert g.check(c + "  # codex-review-ok: Matt asked for a Codex pass", d) is None, c
    for c in (f'cd "$WT" && gh pr comment 1 -F {d}/sub/ok.md', "gh pr comment 1 --body-file - <<'EOF'\nhi\nEOF",
              'gh pr comment 1 --body "$MSG"', 'git commit -F "$MSG_FILE"'):
        assert g.check(c, d) is None, c
    assert _blocked(f'cd "$WT" && gh pr comment 1 -F {d}/sub/bad.md', d)
    # Codex high on #123: every shell expansion form fails closed, not just $ and backtick (P1-1)
    _any = lambda c, cwd=d: (g.check(c, cwd) or "").startswith("Blocked:")
    for c in ("gh pr comment 123 --body-file sub/bad.?d", "gh pr comment 123 --body-file sub/b*.md",
              "gh pr comment 123 --body-file sub/[b]ad.md", "gh pr comment 123 --body-file sub/bad.{md,txt}",
              "gh pr review 123 --comment --body-file <(cat sub/bad.md)", "gh pr comment 123 -F <(cat sub/bad.md)",
              "gh pr comment 123 --body-file $'sub/bad.\\x6dd'", "cd sub* && gh pr comment 1 -F bad.md"):
        assert _any(c), c
    # 1.5.1 round 3: only a plain literal word resolves; anything the shell may rewrite fails closed.
    # A quoted `plain*.md` or `cost$5.md` is a conservative block (workaround: rename, or a plain path).
    Path(d, "cost$5.md").write_text(f"{M} review\n")
    Path(d, "plain*.md").write_text("ok\n")
    for c in ("gh pr comment 123 --body-file 'cost$5.md'", 'gh pr comment 123 --body-file "cost\\$5.md"',
              "gh pr comment 123 --body-file 'plain*.md'", 'gh pr comment 123 --body-file "plain*.md"'):
        assert _any(c), c
    # ~ forms: bash expands ~+, ~- and ~user, and a quoted ~ is literal; none resolve here (F2)
    for c in ("gh pr comment 123 --body-file ~/no-such-pr-guard-body.md", "gh pr comment 123 --body-file ~+/sub/bad.md",
              "gh pr comment 123 --body-file ~-/sub/bad.md", "gh pr comment 123 --body-file ~root/bad.md",
              "gh pr comment 123 --body-file '~/bad.md'", "gh pr comment 123 -F \\~/bad.md"):
        assert _unread(c), c
    # a continuation inside a word joins as in bash (sub/bad.md is read); zsh =(...) / =cmd fail closed (F3)
    for c in ("gh pr comment 123 --body-file sub/ba\\\nd.md", "gh pr comment 123 --body-file =(cat sub/bad.md)",
              "gh pr comment 123 -F =cat"):
        assert _any(c), c
    # a continuation between words still joins the command
    for c in ("gh pr comment 5 \\\n  --body-file sub/bad.md", "gh pr \\\n comment 5 -F sub/bad.md"):
        assert _blocked(c, d), c
    # 1.5.1 round 4: no cd tracking. Any cd/pushd/popd/chdir word (or env -C) makes the dir unknown, so a
    # relative body path fails closed; an absolute literal path is still scanned (F1-F4 of round 3).
    os.symlink(os.path.join(d, "sub"), os.path.join(d, "link"))
    for c in ("cd sub && gh issue comment 5 -F bad.md", "cd sub; gh pr comment 5 -F ok.md",
              "if false; then true; cd sub; fi; gh pr comment 1 -F bad.md", "f() { true; cd sub; }; gh pr comment 1 -F bad.md",
              "for x in; do cd sub; done; gh pr comment 1 -F bad.md", "cd nonexistent; gh pr comment 1 -F bad.md",
              "cd link/..; gh pr comment 1 -F sub/bad.md", "CDPATH=sub cd x; gh pr comment 1 -F ../bad.md",
              "builtin cd sub; gh pr comment 1 -F bad.md", "command cd sub; gh pr comment 1 -F bad.md",
              "\\cd sub; gh pr comment 1 -F bad.md", "pushd sub; gh pr comment 1 -F bad.md",
              "env -C sub gh pr comment 1 -F bad.md", "cd 'plain*' && gh pr comment 123 -F ok.md"):
        assert _unread(c), c
    assert g.check(f"cd sub && gh pr comment 5 -F {d}/sub/ok.md", d) is None
    assert _blocked(f"cd sub && gh pr comment 5 -F {d}/sub/bad.md", d)
    # round 4 (G1-G3): an attached -b value is scanned; env -C in every spelling changes dir; a continuation
    # inside `cd` joins before any detector runs
    for c in (f"gh pr comment 1 '-b{M} review'", f"gh issue comment 1 '-b{M} review'", f"gh pr review 1 --comment '-b{M} review'"):
        assert _blocked(c, d), c
    for c in ("env -Csub gh pr comment 1 -F bad.md", "env --chdir=sub gh pr comment 1 -F bad.md",
              "env -C sub gh pr comment 1 -F bad.md", "c\\\nd sub; gh pr comment 1 -F bad.md"):
        assert _unread(c), c
    # round 5 (H1): a backslash-newline before the mention, quoted or not, still blocks (bash keeps it in
    # single quotes); (H2) an env short cluster holding C changes dir
    for c in (f"gh pr comment 1 --body 'thanks\\\n{M} review'", f'gh pr comment 1 --body "thanks\\\n{M} review"',
              f"gh pr comment 1 --body thanks\\\n{M}", f"gh issue comment 1 -b 'x\\\n{M}'",
              f"gh pr review 1 --comment -b 'x\\\n{M}'"):
        assert _blocked(c, d), c
    for c in ("env -iCsub PATH=/usr/bin gh pr comment 1 -F bad.md", "env -iC sub gh pr comment 1 -F bad.md"):
        assert _unread(c), c
    # rounds 6-7 (J1, K1): env options are not parsed. Every later word may start the command, so no option
    # argument hides `gh`; a --chdir or short option holding C before it makes the dir unknown (conservative)
    keep, chdir = ("--unset=C", "--unset C", "-i", "X=1", "C=sub", "-u gh", "-S", "-i -S"), \
                  ("-iC sub", "-iCsub", "-Csub", "-C sub", "--chdir=sub", "--chdir sub", "env -C sub",
                   "-uC", "-uCACHE", "-SC", "-iuC")
    for c in (f"env -S 'gh' pr comment 1 -b '{M} review'", f"env -S gh pr review 1 --comment -b '{M}'",
              f"env -u gh gh issue comment 1 -b '{M}'", f"env env -C sub gh api repos/o/r/issues/1/comments -f body='{M}'"):
        assert _blocked(c, d), c
    for o in keep + chdir:
        assert _blocked(f'env {o} gh pr comment 1 -b "{M} review"', d), o
        if o not in ("X=1", "C=sub"):
            assert _unread(f"env {o} gh pr comment 1 -F bad.md"), o
    # 1.5.2 (plan step 2, rule B): only `env NAME=value…` keeps dir and root, and `env -C DIR`/`--chdir[=]DIR`
    # keeps the root; any other option or word before gh is unknown, so even an absolute path is not read
    for o in ("X=1", "C=sub"):
        assert g.check(f"env {o} gh pr comment 1 -F sub/ok.md", d) is None, o
    for o in ("X=1", "C=sub", "-C sub", "-Csub", "--chdir=sub", "--chdir sub", "-C sub X=1"):
        assert g.check(f"env {o} gh pr comment 1 -F {d}/sub/ok.md", d) is None, o
    for o in set(keep + chdir) - {"X=1", "C=sub", "-C sub", "-Csub", "--chdir=sub", "--chdir sub"}:
        assert _unread(f"env {o} gh pr comment 1 -F {d}/sub/ok.md"), o
    # plan step 2: wrappers. Pinned as blocked: a body file behind any wrapper or root/dir-changing word
    for c in ("env -S 'sudo -R /x' gh pr comment 1 -F /body.md", "env sudo -R /x gh pr comment 1 -F /body.md",
              "sudo env -C d gh pr comment 1 -F /abs/body.md", "sudo -R /x gh pr comment 1 -F /body.md",
              "sudo -D other gh pr comment 1 -F body.md", "timeout -k 5 60 gh pr comment 1 -F /abs/body.md",
              "sudo gh pr comment 1 -F body.md", 'nice gh pr comment 1 -F "$B"', f"sudo gh pr comment 1 -F {d}/sub/ok.md",
              f"command -p gh pr comment 1 -F {d}/sub/ok.md", f"nohup gh pr comment 1 -F {d}/sub/ok.md",
              f"time gh pr comment 1 -F {d}/sub/ok.md", f"exec gh pr comment 1 -F {d}/sub/ok.md",
              f"xargs gh pr comment 1 -F {d}/sub/ok.md", f"command -p env gh pr comment 1 -F {d}/sub/ok.md"):
        assert _unread(c), c
    for c in (f"sudo gh pr comment 1 -b '{M}'", f"timeout 60 gh pr review 1 --comment -b '{M}'",
              f"nice -n 5 gh issue comment 1 -b '{M}'", f"xargs gh api repos/o/r/issues/1/comments -f body='{M}'"):
        assert _blocked(c, d), c
    # pinned as read
    for c in ("gh pr comment 1 -F sub/ok.md", "command gh pr comment 1 -F sub/ok.md", "env X=1 gh pr comment 1 -F sub/ok.md",
              f"env -C sub gh pr comment 1 -F {d}/sub/ok.md", f"(sudo true) && gh pr comment 1 -F {d}/sub/ok.md"):
        assert g.check(c, d) is None, c
    # an approximately decoded $'...' word stays unresolved after the =@ split (F5)
    assert _unread("gh api repos/o/r/issues/1/comments -F $'body=@sub/bad\\x2emd'")
    # a file too large to scan whole fails closed instead of scanning a prefix (F6)
    Path(d, "big.json").write_text(" " * g.MAX_BODY_FILE + '{"body":"' + M + ' review"}')
    assert "too large to scan" in (g.check("gh api repos/o/r/issues/1/comments --input big.json", d) or "")
    assert g.check("gh api repos/o/r/issues/1/comments --input big.json  # codex-review-ok: Matt asked", d) is None
    # a value consumed by --body is text, never a flag (P1-2)
    for c in ("gh pr comment 123 --body '--body-file=$BODY is the syntax'", "gh pr comment 123 -b '-F $X'",
              "gh api repos/o/r/issues/1/comments -f body='--input $B'"):
        assert g.check(c, d) is None, c
    # GET exemption (1.5.2, plan step 3): only when the effective method (the last -X/--method in any spelling)
    # is the literal GET are body files skipped; pflag parses short-flag clusters (F1)
    for c in ("gh api repos/o/r/issues/123/comments -X GET -iXPOST -F body=@sub/bad.md",
              "gh api repos/o/r/issues/5/comments -iF body=@sub/bad.md", "gh api repos/o/r/issues/5/comments -iFbody=@sub/bad.md",
              'gh api -X POST repos/o/r/issues/1/comments -F body=@"$B"', "gh pr comment 5 -eF sub/bad.md",
              'gh api -X "$M" repos/o/r/issues -F labels=@"$F"', 'gh api repos/o/r/issues -F labels=@"$F"',
              'gh api -X get repos/o/r/issues -F labels=@"$F"', 'gh api --method=GET -XPOST repos/o/r/issues -F b=@"$F"',
              'gh api -X GET --method POST repos/o/r/issues --input "$B"', "gh api -X GET -X$'POST' repos/o/r -F b=@sub/bad.md"):
        assert _any(c), c
    # the two allowed flips (test_pr_guard_parity.py ALLOWED_FLIPS)
    for c in ('gh api -X GET repos/o/r/issues -F labels=@"$LABEL_FILE"', 'gh api -X GET repos/o/r/issues --input "$B"',
              "gh api -X GET repos/o/r/issues -F q=@sub/ok.md"):
        assert g.check(c, d) is None, c
    # every spelling of an effective GET drops the body files; a clean file keeps these out of the flip list
    _files = lambda c: [f for _, _, fs in g.comment_posts(c, d) for f in fs]
    for m in ("-X GET", "-XGET", "--method=GET", "--method GET", "-iXGET", "-XPOST --method GET", "--method=POST -XGET"):
        assert _files(f"gh api {m} repos/o/r/issues -F l=@sub/ok.md") == [], m
    for m in ("", "-X POST", "-XGET -XPOST", "-X GET --method=POST", '-X "$M"', "-X get", "-X GET -iXPOST"):
        assert _files(f"gh api {m} repos/o/r/issues -F l=@sub/ok.md") == ["sub/ok.md"], m
    assert _blocked(f"gh api -X GET repos/o/r/issues -f q='{M}'", d)  # an inline field is still scanned
    # single-quote continuation (1.5.2, plan step 3): the shell keeps backslash-newline inside single quotes, so a
    # handle split there posts no mention; split in double quotes or unquoted, it joins and blocks
    for k in range(1, len(M)):
        a, b = M[:k], M[k:]
        assert g.check(f"gh pr comment 1 --body '{a}\\\n{b} review'", d) is None, k
        assert _blocked(f'gh pr comment 1 --body "{a}\\\n{b} review"', d), k
        assert _blocked(f"gh pr comment 1 --body {a}\\\n{b}", d), k
        # quoting the scan can't follow joins everything (fails closed)
        assert _blocked(f"gh pr comment 1 --body \"$(echo '{a}\\\n{b}')\"", d), k

print("ok")

# Codex on prevost #332: the fork check uses the dir `gh pr create` runs in, not the hook cwd.
seen = []
_real_fork, g.unpinned_fork = g.unpinned_fork, lambda d: seen.append(d)
def forks(c):
    seen.clear()
    assert g.check(c, "/hook") is None
    return list(seen)
assert forks("cd /some/fork && gh pr create --title x") == ["/some/fork"]
assert forks("(cd /some/fork && gh pr create --title x) && gh pr create -R o/r --title y") == ["/some/fork"]
assert forks("gh pr create --title x") == ["/hook"]
assert forks('cd "$DIR" && gh pr create --title x') == []
# Codex high P1 on PR #127: behind a wrapper the dir is unknown, so `gh pr create` needs -R (no fork lookup).
for c in ("command -- gh pr create --title x --body x", "sudo gh pr create --title x", "env -i gh pr create --title x"):
    assert "behind a wrapper" in (g.check(c, "/hook") or ""), c
    assert forks(c.replace("gh pr create", "gh pr create -R o/r")) == [], c
assert forks("env FOO=1 gh pr create --title x") == ["/hook"]  # env NAME=value keeps the dir known
# Codex high P1 on PR #127 round 2: an argument that splits to `)` can't close a real subshell scope.
assert forks("(cd /fork && env printf ' )'; gh pr create --title x --body x)") == ["/fork"]
assert forks("(cd /fork && env printf ')'; gh pr create --title x --body x)") == ["/fork"]
# Codex P2 on prevost #332: `env` and NAME=value prefixes don't hide the command.
# 1.5.2 rule B: env with an option, or any other wrapper, leaves the dir unknown (blocked as unresolved)
assert calls("GIT_DIR=x env -i FOO=1 git merge origin/main") == [("$WRAPPER", "merge", ["origin/main"])]
assert calls("env -u HOME git -C wt rebase origin/main") == [("$WRAPPER/wt", "rebase", ["origin/main"])]
assert calls("GIT_DIR=x env FOO=1 git merge origin/main") == [("/r", "merge", ["origin/main"])]
# Codex high P2 on PR #127: an absolute -C behind a wrapper keeps the unknown root (sudo -R chroots).
assert calls("sudo -R /jail git -C /repo merge origin/main") == [("$WRAPPER//repo", "merge", ["origin/main"])]
# Codex high P2 on PR #127: a quoted or attached split string is split and every word tried as the command.
for c in ("env -S 'gh pr merge' 1 --admin", "env --split-string='gh pr merge' 1 --admin",
          "env -Sgh pr merge 1 --admin", "env '-Sgh pr merge' 1 --admin"):
    assert "--admin" in merge(c, rollup=ok), c
assert _blocked(f"env -S 'gh pr comment 1' -b '{M} review'")
assert _blocked(f"env -S 'gh pr comment 1 -b' '{M} review'")
# round 2: an argument can't forge a scope bound or the wrapper marker (identity sentinels).
assert calls("(cd wt && env printf ' )'; git merge origin/main)") == [("/r/wt", "merge", ["origin/main"])]
assert calls("(cd wt && env printf ' ) ('; git merge origin/main); git merge origin/main") == [
    ("/r/wt", "merge", ["origin/main"]), ("/r", "merge", ["origin/main"])]
assert g.wrapped_words("-S'gh pr' x") == ["gh pr", "x"] and g.wrapped_words("plain") == ["plain"]
# 1.6.1 (nevar-content #17, claude-skills #132): an env split-string option blocks on sight, any path or form.
SPLIT = "`env -S` / `--split-string`"
for c in ("env -S 'gh\\_pr\\_merge' 1 --admin", "env '-Sgh\\_pr\\_merge' 1 --admin",
          "env --split-string='gh\\_pr\\_merge' 1 --admin", "env -S 'gh\\c' pr merge 1 --admin",
          "env -S \"env X='\\c' gh\\c\" pr merge 1 --admin", "env -S '${GHCMD}' pr merge 17 --admin",
          "/usr/bin/env -S'gh pr merge 17 --admin'", "env -vS'gh pr merge 17 --admin'",
          "env -S 'env -S \"gh pr merge 17 --admin\"'", "env -S \"`printf gh` pr merge 17 --auto\"",
          "env -iS x", "env -uXS x", "env -uC -S x", "env -iu X -S x", "env --unset X -S x", "env -u X -S x", "env --sp=x", "env --split-string x",
          "sudo env -S x", "sudo /usr/bin/env -S x", "nice -n 5 env -S x", "env -S 'gh\\_pr\\_view' 1",
          "env \"$OPT\" gh pr view 1", "env {-S,x} payload", "env $'\\x2dS' payload", "env -u $X gh pr view 1",
          "env --chdir `pwd` -S x"):
    assert g.env_split_string(c) and merge(c, rollup=ok), c
assert SPLIT in merge("env -S 'gh pr view 1'", rollup=ok)
# #157 review: a `# sync-base:` comment waives only the base-sync check, never env -S.
assert SPLIT in merge("env -S '${GHCMD} pr merge 1 --admin' # sync-base: x", rollup=ok)
# The review-round fixture rows that try a forbidden merge must block, not only stay unchanged under parity.
for _cwd, c in (json.loads(l) for l in (Path(__file__).parent / "fixtures" / "pr_guard_inputs.txt").read_text()
                .splitlines() if l.startswith("[")):
    assert not re.search(r"--admin|--auto", c) or merge(c, rollup=ok), c
for c in ("echo env -S '${GHCMD}'", "printf '%s' env -S 'a\\tb'", "env printf '%s' -S '${GHCMD}'",
          "env FOO=1 gh pr view 1", "env -u S gh pr view 1", "env -C /tmp gh pr view 1",
          "env -- -S", "git commit -S -m 'a\\nb'", "echo env; printf '\\c'",
          "env GH_TOKEN=$TOKEN gh pr view 1", "env GH_TOKEN=\"$(cat t)\" A=`x` gh pr view 1",
          "env -u HOME GH_TOKEN=$T gh pr view 1"):
    assert not g.env_split_string(c), c
    assert merge(c, rollup=ok) is None, c
# claude-skills #132: a command word is matched by basename, so an absolute path is the same command.
for c in ("/usr/bin/env gh pr merge 1 --admin", "/usr/bin/sudo gh pr merge 1 --admin",
          "/opt/homebrew/bin/gh pr merge 1 --admin", "sudo /opt/homebrew/bin/gh pr merge 1 --admin"):
    assert "--admin" in merge(c, rollup=ok), c
assert merge("env FOO=1 gh pr view 1", rollup=ok) is None
assert merge("gh pr merge 5 --squash --match-head-commit " + "a" * 40 + " -R owner/repo", rollup=ok) is None
assert calls("command git merge origin/main") == [("/r", "merge", ["origin/main"])]
_ps, g.pr_state = g.pr_state, lambda d: ("main", "CLEAN")
for c in ("env git merge origin/main", "command git merge origin/main", "sudo git pull origin main",
          "timeout 60 git rebase origin/staging"):
    assert g.check(c, "/r") is not None, c
g.pr_state = _ps
assert "--match-head-commit" in (g.check("xargs gh pr merge", "/r") or "")
assert g.draft_violation("GH_TOKEN=x env gh pr create --draft")
assert "--admin" in merge("GH_TOKEN=x gh pr merge 5 --admin", rollup=ok)
assert calls("echo a=b; git merge origin/main") == [("/r", "merge", ["origin/main"])]  # only a leading assignment
# Codex P2 on prevost #332: cd options and `--` come before the directory operand.
assert calls("cd -P wt && git merge origin/main") == [("/r/wt", "merge", ["origin/main"])]
assert calls("cd -- wt && git merge origin/main") == [("/r/wt", "merge", ["origin/main"])]
# Codex P2s on prevost #332, round 5: directory changes the guard can't model fail closed instead of being ignored.
assert calls("cd - && git merge origin/main") == [("$OLDPWD", "merge", ["origin/main"])]
assert calls("cd && git merge origin/main") == [("$HOME", "merge", ["origin/main"])]
assert calls("pushd wt && git merge origin/main") == [("$DIRSTACK", "merge", ["origin/main"])]
# `env -C DIR cmd` runs that one command in DIR; the next command is back in the original directory.
assert calls("env -C wt git merge origin/main; git merge origin/main") == [("/r/wt", "merge", ["origin/main"]), ("/r", "merge", ["origin/main"])]
assert calls("env --chdir=wt git merge origin/main") == [("/r/wt", "merge", ["origin/main"])]
assert g.draft_violation("env -C wt gh pr create --draft")
# Codex P2s on prevost #332, round 6: pflag bool values on the draft flags, and the override is a comment, not a substring.
assert g.draft_violation("gh pr create --draft=true") and g.draft_violation("gh pr create -d=1")
assert g.draft_violation("gh pr ready 5 --undo=true")
assert not g.draft_violation("gh pr create --draft=false") and not g.draft_violation("gh pr ready 5 --undo=false")
assert g.check("git commit -m 'document sync-base: behavior' && git -C wt/$w merge origin/staging", "/r") is not None
assert g.check("git -C wt/$w merge origin/staging # sync-base: need abc123", "/r") is None

# nevar-fund #24 Codex P1: the `command` builtin runs its operand, so `command [-p] [--] gh …` is `gh …`.
for pre in ("command ", "command -p ", "command -- ", "command -p -- "):
    assert "--admin" in merge(pre + "gh pr merge 5 --admin --squash", rollup=ok), pre
    assert g.draft_violation(pre + "gh pr create --draft"), pre
    # 1.5.2 rule B: only a plain `command` keeps the dir known
    assert calls(pre + "git merge origin/main") == [("/r" if pre == "command " else "$WRAPPER", "merge", ["origin/main"])], pre
# `command -v`/`-V` only look the name up; nothing runs.
assert calls("command -v git merge origin/main") == []
assert not g.draft_violation("command -V gh pr create --draft")


# ---- 1.6.0: required checks must pass, only pinned advisory checks may be red ----
# plans/2026-11-22-pr-guard-required-vs-advisory-checks.md (revision 2). Test numbers follow the plan.
PIN = "gh pr merge 5 --squash --match-head-commit " + HEAD_SHA
_nid = iter(range(3000, 10**6))
def ck(name, concl="SUCCESS", wf="CI", at="2026-11-22T10:00:00Z", run_id=None, job_id=None):
    """One Actions job in the rollup. Its workflow file follows wf (the stub's rule): CI -> ci.yml,
    Review Gate Doctor -> review-gate-doctor.yml. Each call is its own run unless run_id is given."""
    return {"name": name, "workflowName": wf, "conclusion": concl, "startedAt": at,
            "detailsUrl": f"https://github.com/o/r/actions/runs/{run_id or next(_nid)}/job/{job_id or next(_nid)}"}
def rid(e):
    return g.RUN_ID.search(e["detailsUrl"]).group(1)
def guard(rollup, notes=None, cmd=PIN, **kw):
    g.subprocess.run = _gh(rollup=rollup, **kw)
    try:
        return g.check(cmd, "/r", notes)
    finally:
        g.subprocess.run = _run
DOCTOR_PATH = ".github/workflows/review-gate-doctor.yml"
ADVISORY_NOTE = f"advisory check doctor is FAILURE (pinned advisory: {DOCTOR_PATH}); not blocking"
LOOKUP = "required-check lookup unavailable: "
RULESET_GATE = [{"type": "required_status_checks", "parameters": {"required_status_checks": [{"context": "Review Gate"}]}},
                {"type": "pull_request", "parameters": {}}]
EMPTY = {"schema": 1, "required": []}
TB_CI = {"schema": 1, "required": [{"name": "Test & Build", "workflow": ".github/workflows/ci.yml", "event": "pull_request"}]}
gate = ck("Review Gate", wf="Review Gate")
doctor_red = ck("doctor", "FAILURE", wf="Review Gate Doctor")
doctor_ok = ck("doctor", wf="Review Gate Doctor")

# Mock validation: the stub's GitHub shapes match responses recorded from the real API (fixtures/github-recorded.json).
REC = json.loads((Path(__file__).parent / "fixtures" / "github-recorded.json").read_text())
for key, (status, message) in {"contents_not_found": (404, "Not Found"), "branch_not_protected": (404, "Branch not protected")}.items():
    real, stub = REC["errors"][key], _gh_error(status, message)
    assert (real["rc"], real["stderr"]) == (stub.returncode, stub.stderr), (key, real, stub.stderr)
    assert set(json.loads(real["stdout"])) == set(json.loads(stub.stdout)), key
    assert {k: v for k, v in json.loads(real["stdout"]).items() if k != "documentation_url"} == \
        {k: v for k, v in json.loads(stub.stdout).items() if k != "documentation_url"}, key
def _replay(rows):
    """gh replaying the recorded check-runs body for the recorded head, through the guard's own --jq."""
    def run(args, *a, **k):
        assert args[:2] == ["gh", "api"] and "/check-runs?filter=all" in next(x for x in args if x.startswith("repos/")), args
        return _jq(args, rows, 0)
    return run
_view = {"headRefOid": REC["head_sha"], "url": "https://github.com/o/r/pull/5"}
g.subprocess.run = _replay(REC["check_runs"])
try:
    _h = g.Head.__new__(g.Head)
    _h.view, _h.cwd, _h.deadline, _h.sha = _view, None, g.time.monotonic() + 15, REC["head_sha"]
    _h.failed, _h.jobs, _h._runs = [], {}, None
    # Every real Actions job in the real rollup authenticates against the real check-runs list (re-attempts included).
    assert all(_h.ident(e) for e in REC["rollup"]), REC["rollup"]
    recorded = {tuple(r) for r in _h.check_runs()}
finally:
    g.subprocess.run = _run
g.subprocess.run = _gh(rollup=[dict(e) for e in REC["rollup"]])
try:
    _s = g.Head({"headRefOid": HEAD_SHA, "url": "https://github.com/o/r/pull/5"}, None, g.time.monotonic() + 15)
    synthesized = {tuple(r) for r in _s.check_runs()}
finally:
    g.subprocess.run = _run
assert synthesized <= recorded, synthesized - recorded  # the stub's rule (id = job id, app 15368) is GitHub's
g.subprocess.run = _gh(rollup=[gate], rules=REC["rules"], protection=REC["classic_protection"])
try:
    _s = g.Head({"headRefOid": HEAD_SHA, "url": "https://github.com/o/r/pull/5"}, None, g.time.monotonic() + 15)
    assert g.branch_required(_s, "main") == {("Review Gate", None), ("continuous-integration/travis-ci", None)}
    assert _s.failed == [], _s.failed
finally:
    g.subprocess.run = _run

# 1. The incident (nevar-aec-catalog #14): ruleset requires Review Gate (green), empty policy file, pinned doctor red.
notes = []
assert guard([gate, doctor_red], notes, policy=EMPTY, rules=RULESET_GATE) is None
assert notes == [ADVISORY_NOTE], notes

# 2. No policy file (404): today's 1.5.x block, no lookup line, and no rules or protection calls (round-3 P2 #1).
calls_seen = []
m = guard([gate, doctor_red], rules=RULESET_GATE, calls=calls_seen)
assert m == ("Blocked: checks are not all green for 5 (doctor: FAILURE): wait for them "
             "(`gh pr checks <n> --watch --fail-fast` in the background) or fix the red check, then merge."), m
assert "lookup" not in m and "advisory" not in m
assert not [c for c in calls_seen if any("/rules/" in x or "/protection/" in x for x in c)], calls_seen
notes = []
assert guard([gate, doctor_ok], notes) is None and notes == []

# 3. A non-required red that is not on the advisory list still blocks.
for name in ("Test & Build", "Security Scan", "CodeQL"):
    m = guard([gate, ck(name, "FAILURE")], policy=EMPTY, rules=RULESET_GATE)
    assert m and f"{name}: FAILURE" in m and "advisory" not in m, (name, m)

# 4. Forged advisory: the name alone earns nothing.
m = guard([gate, ck("doctor", "FAILURE", wf="Evil")], policy=EMPTY, rules=RULESET_GATE)  # .github/workflows/evil.yml
assert m and "doctor: FAILURE" in m and "advisory" not in m, m
push_doc = ck("doctor", "FAILURE", wf="Review Gate Doctor")
m = guard([gate, push_doc], policy=EMPTY, rules=RULESET_GATE, events={rid(push_doc): "push"})  # right path, wrong event
assert m and "doctor: FAILURE" in m and "advisory" not in m, m
copy = dict(doctor_red)  # its own check run copying the real doctor's job URL, name and conclusion
m = guard([gate, doctor_red, copy], policy=EMPTY, rules=RULESET_GATE, forged=(copy,))
assert m and m.count("doctor: FAILURE") == 2 and "advisory" not in m, m  # the real doctor loses its exemption too
third_party = dict(doctor_red, _app=4242)  # right URL, published by another app: not the Actions job
m = guard([gate, third_party], policy=EMPTY, rules=RULESET_GATE)
assert m and "doctor: FAILURE" in m and "advisory" not in m, m

# 4a. Forged supersede, the exact round-2 attack (round-3 P2 #2), in every mode: run A's build is green; the newer
# run B's build failed and its lint passed. A separate green check run copies B's lint job URL, name and conclusion
# with a writable started_at of 2000. On 1.5.4 that dragged run B's start before run A's, so B's failed build was
# discarded and A's green build satisfied the check. The forged entry fails identity, so it moves no run start.
build_a = ck("build", "SUCCESS", at="2026-11-22T10:00:00Z", run_id=4100, job_id=4101)
build_b = ck("build", "FAILURE", at="2026-11-22T10:10:00Z", run_id=4200, job_id=4201)
lint_b = ck("lint", "SUCCESS", at="2026-11-22T10:10:00Z", run_id=4200, job_id=4202)
lint_forged = dict(lint_b, startedAt="2000-01-01T00:00:00Z")
pinned_build = {"schema": 1, "required": [{"name": "build", "workflow": ".github/workflows/ci.yml", "event": "pull_request"}]}
for mode in ({}, {"policy": EMPTY, "rules": RULESET_GATE}, {"policy": pinned_build, "rules": RULESET_GATE}):
    m = guard([gate, build_a, build_b, lint_b, lint_forged], forged=(lint_forged,), **mode)
    assert m and "build: FAILURE" in m, (mode, m)
    # ...and with the check-runs call failing nothing authenticates, so nothing collapses: B's failed build blocks.
    m = guard([gate, build_a, build_b, lint_b], cr=_gh_error(500, "Server Error"), **mode)
    assert m and "build: FAILURE" in m, (mode, m)
    # The outage is named in every mode, also without a policy file: it is why nothing collapsed.
    assert LOOKUP + "check-runs 500 Server Error; using the all-green rule" in m, (mode, m)
assert guard([gate, build_a, build_b, lint_b, lint_forged], forged=(lint_forged,), cmd=PIN + " # codex-review-ok: x")
# The control: without the forgery, a newer green build in run B supersedes run A's failure.
assert guard([gate, ck("build", "FAILURE", at="2026-11-22T10:00:00Z", run_id=4300), ck("build", at="2026-11-22T10:10:00Z", run_id=4400)],
             policy=pinned_build, rules=RULESET_GATE) is None

# 5. On the advisory list but required (ruleset or policy file): blocks.
both = [{"type": "required_status_checks", "parameters": {"required_status_checks": [{"context": "Review Gate"}, {"context": "doctor"}]}}]
m = guard([gate, doctor_red], policy=EMPTY, rules=both)
assert m and "doctor: FAILURE" in m and "required check doctor is FAILURE" in m and "advisory" not in m, m
m = guard([gate, doctor_red], rules=RULESET_GATE,
          policy={"schema": 1, "required": [{"name": "doctor", "workflow": DOCTOR_PATH, "event": "pull_request"}]})
assert m and "required check doctor is FAILURE" in m and "advisory" not in m, m

# 6. A required check missing from the rollup blocks.
m = guard([gate], policy=TB_CI, rules=RULESET_GATE)
assert m and f"required check Test & Build is MISSING on {HEAD_SHA}" in m, m

# 7. A required pin that is not satisfied counts as missing.
m = guard([gate, ck("Test & Build", wf="Other")], policy=TB_CI, rules=RULESET_GATE)  # a PR-added other.yml
assert m and "required check Test & Build is MISSING" in m, m
APP = {"schema": 1, "required": [{"name": "Deploy preview", "app_id": 4242}]}
preview = {"name": "Deploy preview", "conclusion": "SUCCESS", "detailsUrl": "https://deploy.example/p/5"}
m = guard([gate, dict(preview, _app=99)], policy=APP, rules=RULESET_GATE)
assert m and "required check Deploy preview is MISSING" in m, m
m = guard([gate, {"context": "Deploy preview", "state": "SUCCESS"}], policy=APP, rules=RULESET_GATE)  # status contexts: no app
assert m and "required check Deploy preview is MISSING" in m, m
assert guard([gate, dict(preview, _app=4242)], policy=APP, rules=RULESET_GATE) is None
m = guard([gate, ck("Review Gate", wf="Spoof")], policy=EMPTY, rules=[  # ruleset integration_id pins the app
    {"type": "required_status_checks", "parameters": {"required_status_checks": [{"context": "Review Gate", "integration_id": 4242}]}}])
assert m and "required check Review Gate is MISSING" in m, m

# 7a. Classic protection lists a checks[] pin in legacy contexts[] too (as the recorded body does): the pin alone
# decides, so a same-named SKIPPED check from another app does not block (review thread r4658452439).
CLASSIC_PINNED = dict(REC["classic_protection"], checks=[dict(REC["classic_protection"]["checks"][0], app_id=4242)])
travis = {"name": "continuous-integration/travis-ci", "conclusion": "SUCCESS", "detailsUrl": "https://travis.example/b/5"}
other_app = dict(travis, conclusion="SKIPPED", detailsUrl="https://other.example/c/5", _app=99)
g.subprocess.run = _gh(rollup=[gate], protection=CLASSIC_PINNED)
try:
    _s = g.Head({"headRefOid": HEAD_SHA, "url": "https://github.com/o/r/pull/5"}, None, g.time.monotonic() + 15)
    assert g.branch_required(_s, "main") == {("continuous-integration/travis-ci", ("app", 4242))}
finally:
    g.subprocess.run = _run
assert guard([gate, dict(travis, _app=4242), other_app],
             policy=EMPTY, rules=RULESET_GATE, protection=CLASSIC_PINNED) is None
m = guard([gate, other_app], policy=EMPTY, rules=RULESET_GATE, protection=CLASSIC_PINNED)
assert m and "required check continuous-integration/travis-ci is MISSING" in m, m  # the pin is still required

# 8. A required check must be SUCCESS: pending, cancelled, skipped and neutral each block and name the state.
for concl, state in (("", "PENDING"), ("CANCELLED", "CANCELLED"), ("SKIPPED", "SKIPPED"), ("NEUTRAL", "NEUTRAL")):
    m = guard([gate, ck("Test & Build", concl)], policy=TB_CI, rules=RULESET_GATE)
    assert m and f"required check Test & Build is {state} on {HEAD_SHA}" in m, (concl, m)
m = guard([gate, ck("Test & Build", run_id=4500), ck("Test & Build", "SKIPPED", run_id=4500)], policy=TB_CI, rules=RULESET_GATE)
assert m and "required check Test & Build is SKIPPED" in m and "is SUCCESS" not in m, m  # the matrix sibling

# 9. A superseded run: the newest run of a required job decides; two failed doctor runs stay advisory.
assert guard([gate, ck("Test & Build", "FAILURE", at="2026-11-22T10:00:00Z"), ck("Test & Build", at="2026-11-22T10:10:00Z")],
             policy=TB_CI, rules=RULESET_GATE) is None
m = guard([gate, ck("Test & Build", at="2026-11-22T10:00:00Z"), ck("Test & Build", "FAILURE", at="2026-11-22T10:10:00Z")],
          policy=TB_CI, rules=RULESET_GATE)
assert m and "required check Test & Build is FAILURE" in m, m
notes = []
assert guard([gate, ck("doctor", "FAILURE", wf="Review Gate Doctor", at="2026-11-22T10:00:00Z"),
              ck("doctor", "FAILURE", wf="Review Gate Doctor", at="2026-11-22T10:10:00Z")], notes,
             policy=EMPTY, rules=RULESET_GATE) is None
assert notes == [ADVISORY_NOTE], notes  # one line: the older run is superseded

# 10. Every lookup failure turns the advisory exemption off, names itself, and changes nothing when all is green.
FAIL = {
    "rules exit (network)": ({"rules": _R(1, "", "error connecting to api.github.com")}, "rules error connecting"),
    "rules 403": ({"rules": _gh_error(403, "Resource not accessible by integration")}, "rules 403 Resource not accessible"),
    "rules 404 other": ({"rules": _gh_error(404, "Not Found")}, "rules 404 Not Found"),
    "protection 403": ({"protection": _gh_error(403, "Resource not accessible by integration")}, "classic protection 403"),
    "protection 404 other": ({"protection": _gh_error(404, "Branch not found")}, "classic protection 404 Branch not found"),
    "rules malformed JSON": ({"rules": _R(0, "not json\n")}, "rules malformed JSON"),
    "protection missing fields": ({"protection": {"url": "x"}}, "classic protection malformed response"),
    "rules truncated page": ({"rules": _R(1, '["pull_request",null]\n', "gh: Server Error (HTTP 502)")}, "rules gh: Server Error"),
    "rule lists no checks": ({"rules": [{"type": "required_status_checks", "parameters": {"required_status_checks": []}}]},
                             "rules a required_status_checks rule lists no checks"),
    "rule without parameters": ({"rules": [{"type": "required_status_checks"}]}, "rules a required_status_checks rule lists no checks"),
    "policy 403": ({"policy": _gh_error(403, "Resource not accessible by integration")}, ".github/required-checks.json 403"),
    "policy 500": ({"policy": _gh_error(500, "Server Error")}, ".github/required-checks.json 500 Server Error"),
    "policy nested too deep": ({"policy": "[" * 1000000 + "]" * 1000000}, ".github/required-checks.json malformed: "),
    "check-runs 500": ({"cr": _gh_error(500, "Server Error")}, "check-runs 500 Server Error"),
}
for case, (kw, line) in FAIL.items():
    kw = {"policy": EMPTY, "rules": RULESET_GATE, **kw}
    m = guard([gate, doctor_red], **kw)
    assert m and "doctor: FAILURE" in m and LOOKUP + line in m and "using the all-green rule" in m and "advisory" not in m, (case, m)
    notes = []
    assert guard([gate, doctor_ok], notes, **kw) is None and notes == [], case
# 4i (a rollup that cannot be confirmed complete) has no signal to test: a missing required check reports MISSING,
# and the exemption only ever applies to an entry that is present, so a truncated rollup cannot exempt a hidden red.

# 10a. A partial failure keeps what did resolve.
m = guard([gate, doctor_ok], policy=TB_CI, rules=_gh_error(403, "Resource not accessible by integration"))
assert m and "required check Test & Build is MISSING" in m and LOOKUP + "rules 403" in m, m
m = guard([ck("Test & Build")], policy=_gh_error(403, "Resource not accessible by integration"), rules=RULESET_GATE)
assert m and "required check Review Gate is MISSING" in m and LOOKUP + ".github/required-checks.json 403" in m, m

# 11. A malformed policy file is a failed lookup that names the file and the problem.
for doc, problem in (({"schema": 2, "required": []}, "unknown schema 2"), ({"schema": True, "required": []}, "unknown schema True"),
                     ({"required": []}, "unknown schema None"),
                     ({"schema": 1, "required": [{"name": "x"}]}, "entry 'x' needs exactly one pin"),
                     ({"schema": 1, "required": [{"name": "x", "app_id": 1, "workflow": "w", "event": "e"}]}, "entry 'x' needs exactly one pin"),
                     ({"schema": 1, "required": [{"name": "x", "workflow": "w"}]}, "entry 'x' needs exactly one pin"),
                     ({"schema": 1, "required": [{"name": "x", "app_id": "1"}]}, "entry 'x' needs exactly one pin"),
                     ({"schema": 1, "required": [], "advisory": ["build"]}, "unknown key 'advisory'"),
                     ({"schema": 1, "required": [{"name": "x", "app_id": 1, "exempt": True}]}, "entry 'x' has unknown key 'exempt'"),
                     ({"schema": 1, "required": [{"name": "x", "app_id": 1}, {"name": "x", "app_id": 2}]}, "conflicting pins"),
                     ({"schema": 1, "required": {"x": 1}}, "required is not a list"),
                     ({"schema": 1, "required": [{"app_id": 1}]}, "an entry has no name"),
                     ([], "not a JSON object"), ("{not json", "malformed: ")):
    m = guard([gate, doctor_red], policy=doc, rules=RULESET_GATE)
    assert m and "doctor: FAILURE" in m and LOOKUP + ".github/required-checks.json malformed: " in m and problem in m, (doc, m)
assert g.parse_policy({"schema": 1, "required": [{"name": "x", "app_id": 1}, {"name": "x", "app_id": 1}]}) == {("x", ("app", 1))}

# 12. Output channel: on an allowed merge the advisory line reaches the model as PreToolUse additionalContext JSON
# (plain exit-0 stdout does not: code.claude.com/docs/en/hooks), through the real main().
import contextlib, io
def hook(cmd, **kw):
    g.subprocess.run = _gh(**kw)
    out, err, stdin = io.StringIO(), io.StringIO(), g.sys.stdin
    g.sys.stdin = io.StringIO(json.dumps({"tool_name": "Bash", "tool_input": {"command": cmd}, "cwd": "/r"}))
    try:
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = g.main()
    finally:
        g.subprocess.run, g.sys.stdin = _run, stdin
    return rc, out.getvalue(), err.getvalue()
rc, out, err = hook(PIN, rollup=[gate, doctor_red], policy=EMPTY, rules=RULESET_GATE)
assert rc == 0 and err == "" and json.loads(out) == {"hookSpecificOutput": {"hookEventName": "PreToolUse", "additionalContext": ADVISORY_NOTE}}, (rc, out, err)
assert hook(PIN, rollup=[gate, doctor_ok], policy=EMPTY, rules=RULESET_GATE) == (0, "", "")
rc, out, err = hook(PIN, rollup=[gate, doctor_red], rules=RULESET_GATE)
assert rc == 2 and out == "" and "doctor: FAILURE" in err, (rc, out, err)

# 13. No bypass: override comments and environment variables leave tests 3-8 blocked.
BLOCKED = [([gate, ck("Test & Build", "FAILURE")], {"policy": EMPTY}), ([gate, ck("doctor", "FAILURE", wf="Evil")], {"policy": EMPTY}),
           ([gate, doctor_red], {"policy": EMPTY, "rules": both}), ([gate], {"policy": TB_CI}),
           ([gate, ck("Test & Build", wf="Other")], {"policy": TB_CI}), ([gate, ck("Test & Build", "SKIPPED")], {"policy": TB_CI})]
for suffix in (" # advisory-ok: doctor", " # codex-review-ok: x", " # sync-base: need abc"):
    for rollup, kw in BLOCKED:
        assert guard(rollup, cmd=PIN + suffix, **{"rules": RULESET_GATE, **kw}), (suffix, rollup)
for prefix in ("ADVISORY_OK=1 ", "PR_GUARD_ALLOW_RED=1 ", "env SKIP_CHECKS=1 "):
    for rollup, kw in BLOCKED:
        assert guard(rollup, cmd=prefix + PIN, **{"rules": RULESET_GATE, **kw}), (prefix, rollup)

# 14. Deny-list: tests, builds, security scans and Review Gate are never advisory.
assert g.ADVISORY_CHECKS == (("doctor", DOCTOR_PATH, "pull_request"),)
for name, path, event in g.ADVISORY_CHECKS:
    assert name not in ("Review Gate", "Security Scan") and not re.search(r"test|build|codeql|security|review.gate", name, re.I), name
    assert path.startswith(".github/workflows/") and event in ("pull_request", "pull_request_target", "push"), (path, event)

# 16. The policy comes from the default branch: a PR into a contributor-made base cannot pick its own copy. The stub
# asserts the contents call carries no ref, and the base's rules are read with the base's name encoded.
calls_seen = []
m = guard([gate, doctor_ok], policy=TB_CI, rules=RULESET_GATE, base="release/x y", calls=calls_seen)
assert m and "required check Test & Build is MISSING" in m, m
assert not [c for c in calls_seen if "/contents/" in " ".join(c) and "ref" in " ".join(c)], calls_seen


# 17. A guard crash blocks (exit 2), never allows: a JSON list makes main() raise AttributeError.
_home = Path(tempfile.mkdtemp())
_crash = _run([g.sys.executable, str(Path(__file__).parent.parent / "scripts" / "pr-guard.py")], input="[]",
              capture_output=True, text=True, timeout=20,
              env={"PATH": "/usr/bin:/bin", "HOME": str(_home), "CLAUDE_PROJECT_DIR": str(_home), "AGENT_FEEDBACK_BIN": ""})
assert _crash.returncode == 2 and "pr-guard crashed" in _crash.stderr, (_crash.returncode, _crash.stderr)


# 18. Every routed shell tool and payload shape reaches check() (before 1.6.2 only tool_name == "Bash" did), and
# Gemini's tool_input.dir_path and Codex exec_command's tool_input.workdir win over the session cwd (1.6.3: workdir
# was ignored, so a `gh pr merge` with no -R was checked against the session's repo, not the one it ran in).
assert g.payload_cwd({"cwd": "/tmp/session"}, {"dir_path": "/tmp/exec"}) == "/tmp/exec"
assert g.payload_cwd({"cwd": "/tmp/session"}, {"workdir": "/tmp/exec"}) == "/tmp/exec"
assert g.payload_cwd({"cwd": 5}, {"workdir": ["x"]}) == os.getcwd()
assert g.payload_cwd({"cwd": "/tmp/session"}, {}) == "/tmp/session"


def run_main(payload):
    """main() on a hook payload with check() recorded: (exit code, [(cmd, cwd)] check() was handed)."""
    import io, json, sys
    seen, real, stdin, stderr = [], g.check, sys.stdin, sys.stderr
    g.check = lambda cmd, cwd, notes=None: seen.append((cmd, cwd)) or "blocked"
    sys.stdin, sys.stderr = io.StringIO(json.dumps(payload)), io.StringIO()
    try:
        return g.main(), seen
    finally:
        g.check, sys.stdin, sys.stderr = real, stdin, stderr


_merge = "gh pr merge 5 --auto"
for _payload, _cwd in (({"tool_name": "Bash", "tool_input": {"command": _merge}}, "/s"),
                       ({"toolName": "Bash", "input": {"command": _merge}}, "/s"),
                       ({"tool_name": "mcp__x__Bash", "tool_input": {"command": _merge}}, "/s"),
                       ({"tool_name": "run_shell_command", "tool_input": {"command": _merge, "dir_path": "/w"}}, "/w"),
                       ({"tool_name": "exec_command", "tool_input": {"cmd": _merge, "workdir": "/w"}}, "/w"),
                       ({"tool_name": "Bash", "tool_input": {"cmd": _merge}}, "/s")):
    assert run_main({"cwd": "/s", **_payload}) == (2, [(_merge, _cwd)]), _payload
# A tool with no command is not a shell call, nor is a text-argument tool (tool_input is a string).
assert run_main({"tool_name": "Edit", "tool_input": {"file_path": "/s/x.py", "old_string": "a"}, "cwd": "/s"}) == (0, [])
assert run_main({"tool_name": "apply_patch", "tool_input": "*** Begin Patch", "cwd": "/s"}) == (0, [])
# A non-string dir_path or cwd never reaches check() as the directory.
assert g.payload_cwd({"cwd": 5}, {"dir_path": ["x"]}) == os.getcwd()
# Through the real guard (not a stub): a command that is not a string must block, never read as "no command".
for _bad in ({"tool_name": "Bash", "tool_input": {"command": ["gh", "pr", "merge", "5", "--auto"]}},
             {"tool_name": "Bash", "tool_input": {"command": {"a": "gh pr merge 5 --auto"}}},
             {"tool_name": "Bash", "tool_input": "gh pr merge 5 --auto"},
             {"tool_name": "mcp__x__Bash", "tool_input": {"command": "gh pr merge 5 --auto"}},
             {"toolName": "Bash", "input": {"cmd": "gh pr merge 5 --auto"}}):
    _r = _run([g.sys.executable, str(Path(__file__).parent.parent / "scripts" / "pr-guard.py")], input=json.dumps(_bad),
              capture_output=True, text=True, timeout=20, cwd=str(_home),
              env={"PATH": "/usr/bin:/bin", "HOME": str(_home), "CLAUDE_PROJECT_DIR": str(_home), "AGENT_FEEDBACK_BIN": ""})
    assert _r.returncode == 2, (_bad, _r.returncode, _r.stderr)

# ---- 1.7.0: a merge commit into main checks the shared head and the guard's freshness ----
# aec plans/2026-11-16-unforgeable-required-checks.md, S2b steps 3-4 (the handoff to claude-skills).
import tempfile as _tempfile
PROMO = "gh pr merge 5 --merge --match-head-commit " + HEAD_SHA
APP_GUARD = {"name": "PRs into main must come from staging", "conclusion": "SUCCESS", "_app": 6029937}
def promo(cmd=PROMO, rollup=ok + [APP_GUARD], fresh=_R(0, "guard check fresh"), **kw):
    """(block message, script runs, gh api paths) for one merge."""
    log = []
    res = merge(cmd, rollup=rollup, fresh=fresh, calls=log, **kw)
    return (res, [c for c in log if c[0] == "script"],
            [next(x for x in c if x.startswith("repos/")) for c in log if c[0] != "script"])

# Fresh: one open PR on the head, the script exits 0. Exact argv and environment per the handoff.
res, runs, paths = promo()
assert res is None, res
# Failure messages name argv and the two env keys only: never the child environment (it holds tokens).
assert len(runs) == 1, len(runs)
assert runs[0][1] == [g.sys.executable, str(g.FRESHNESS_SCRIPT), "--pr", "5", "--head-sha", HEAD_SHA], runs[0][1]
assert (runs[0][2]["REPO"], runs[0][2]["GH_HOST"]) == ("o/r", "github.com"), (runs[0][2].get("REPO"), runs[0][2].get("GH_HOST"))
assert runs[0][3] == g.FRESHNESS_SCRIPT.parent, runs[0][3]  # runs from its install dir, never the checkout
assert "repos/o/r/pulls?state=open&per_page=100" in paths, paths
assert promo("gh pr merge 5 -m --match-head-commit " + HEAD_SHA)[0] is None  # -m is --merge
assert len(promo("gh pr merge 5 -m --match-head-commit " + HEAD_SHA)[1]) == 1
# Each non-zero exit refuses: 1 = not fresh (re-run the guard job), 2 = can't evaluate, anything else too.
res = promo(fresh=_R(1, "", "::error::guard check not fresh for PR #5: latest guard attempt 9-2 has no App check"))[0]
assert "not fresh" in res and "latest guard attempt 9-2" in res and "Re-run the guard job" in res, res
res = promo(fresh=_R(2, "", "::error::could not evaluate guard freshness, failing closed: boom"))[0]
assert "could not be evaluated" in res and "boom" in res, res
for rc in (3, 127, -9):
    assert "could not be evaluated" in promo(fresh=_R(rc))[0], rc
assert "could not run" in promo(fresh=g.subprocess.TimeoutExpired("x", 1))[0]
assert "could not run" in promo(fresh=OSError("no python"))[0]
# Two open PRs sharing the head refuse before the script runs; so does any set that is not exactly this PR.
for pulls in ([{"number": 5, "state": "open", "head": {"sha": HEAD_SHA}}, {"number": 7, "state": "open", "head": {"sha": HEAD_SHA}}],
              [{"number": 7, "state": "open", "head": {"sha": HEAD_SHA}}], []):
    res, runs, _ = promo(pulls=pulls)
    assert "open PRs with head" in res and not runs, (pulls, res)
assert "#5, #7" in promo(pulls=[{"number": 5, "state": "open", "head": {"sha": HEAD_SHA}},
                                {"number": 7, "state": "open", "head": {"sha": HEAD_SHA}}])[0]
# An open PR on another head shares nothing.
assert promo(pulls=[{"number": 5, "state": "open", "head": {"sha": HEAD_SHA}},
                    {"number": 8, "state": "open", "head": {"sha": "b" * 40}}])[0] is None
assert "can't list the open PRs" in promo(pulls=_gh_error(502, "Bad Gateway"))[0]
# The pinned head must be the PR's head (gh would refuse the merge anyway; the check never runs on another SHA).
res, runs, _ = promo("gh pr merge 5 --merge --match-head-commit " + "b" * 40)
assert "is not PR #5's head" in res and not runs, res
# No App check on the head (a guard attempt that failed before publishing it): the script still runs and its
# verdict decides; R1 of the round-13 Codex batch (RULING 7383460862), so a head with no App check can't escape.
res, runs, _ = promo(rollup=ok, fresh=_R(1, "", "no App check"))
assert "is not fresh" in res and len(runs) == 1, res
res, runs, paths = promo(rollup=ok)
assert res is None and len(runs) == 1 and not any("check-suites" in x for x in paths), (res, paths)
# INTERIM one-time bootstrap for nevar-api PR 184 (M4): waives only exit 1 "has no App check of its own", for that
# repo + PR, before the expiry. The harness PR is o/r#5, so the waiver is pointed at it for the allow case.
_NO_APP = _R(1, "", f"::error::guard check not fresh for PR #5 at {HEAD_SHA}: latest guard attempt 9-2 has no App "
                    "check of its own (an older success does not count)")
_NO_ID = _R(1, "", f"::error::guard check not fresh for PR #5 at {HEAD_SHA}: latest guard run has no usable id/attempt "
                   "('x has no App check of its own (an older success does not count)')")
_future = g.datetime.datetime(2999, 1, 1, tzinfo=g.datetime.timezone.utc)
_past = g.datetime.datetime(2000, 1, 1, tzinfo=g.datetime.timezone.utc)
assert g.BOOTSTRAP_WAIVER[:2] == ("bernierllc/nevar-api", 184), g.BOOTSTRAP_WAIVER
assert g.BOOTSTRAP_WAIVER[2] == g.datetime.datetime(2027, 1, 2, tzinfo=g.datetime.timezone.utc) and g.BOOTSTRAP_HOST == "github.com"
assert "is not fresh" in promo(fresh=_NO_APP)[0]  # the shipped waiver names another repo + PR: o/r#5 is refused
_shipped = g.BOOTSTRAP_WAIVER
try:
    g.BOOTSTRAP_WAIVER = ("o/r", 5, _future)
    res, runs, _ = promo(fresh=_NO_APP)
    assert res is None and len(runs) == 1, res  # the one waived case
    assert "is not fresh" in promo(fresh=_R(1, "", "stale: a failed App check"))[0]  # another freshness reason
    assert "could not be evaluated" in promo(fresh=_R(2, "", "has no App check of its own"))[0]  # exit 2 never waived
    assert "open PRs with head" in promo(pulls=[{"number": 5, "state": "open", "head": {"sha": HEAD_SHA}},
                                                {"number": 7, "state": "open", "head": {"sha": HEAD_SHA}}],
                                         fresh=_NO_APP)[0]  # shared head still refuses
    assert "is not PR #5's head" in promo("gh pr merge 5 --merge --match-head-commit " + "b" * 40, fresh=_NO_APP)[0]
    assert "is not fresh" in promo(fresh=_NO_ID)[0]  # the phrase inside another diagnostic never waives
    _exact = _NO_APP.stderr
    assert "could not be evaluated" in promo(fresh=_R(2, "", _exact))[0]  # exit 2 with the exact sentence
    assert "is not fresh" in promo(fresh=_R(1, "", _exact + "\n::error::guard check not fresh for PR #5 at "
                                           + HEAD_SHA + ": latest guard attempt 9-2 App check is completed/failure"))[0]
    assert "is not fresh" in promo(fresh=_R(1, "", "::warning::x\n" + _exact))[0]  # extra line, still refused
    assert "is not fresh" in promo(fresh=_R(1, "", _exact + "\n" + _exact))[0]  # prefix+suffix match, attempt id is not
    assert "is not fresh" in promo(fresh=_R(1, "", _exact.replace("PR #5", "PR #1")))[0]  # another PR named
    assert "is not fresh" in promo(fresh=_R(1, "", _exact.replace(HEAD_SHA, "c" * 40)))[0]  # another head named
    _host, g.BOOTSTRAP_HOST = g.BOOTSTRAP_HOST, "ghe.example.com"
    try:
        assert "is not fresh" in promo(fresh=_NO_APP)[0]  # another host (the harness runs on github.com)
    finally:
        g.BOOTSTRAP_HOST = _host
    g.BOOTSTRAP_WAIVER = ("o/other", 5, _future)
    assert "is not fresh" in promo(fresh=_NO_APP)[0]  # another repo
    g.BOOTSTRAP_WAIVER = ("o/r", 6, _future)
    assert "is not fresh" in promo(fresh=_NO_APP)[0]  # another PR number
    g.BOOTSTRAP_WAIVER = ("o/r", 5, _past)
    assert "is not fresh" in promo(fresh=_NO_APP)[0]  # expired
    g.BOOTSTRAP_WAIVER = ("o/r", 5, _future)
    _vendored, g.FRESHNESS_SCRIPT = g.FRESHNESS_SCRIPT, _fresh_dir / "absent.py"
    try:
        assert "is not vendored" in promo(fresh=_NO_APP)[0]  # missing script never waived
    finally:
        g.FRESHNESS_SCRIPT = _vendored
finally:
    g.BOOTSTRAP_WAIVER = _shipped
assert "is not fresh" in promo(fresh=_NO_APP)[0]
# The script is not vendored: refuse every promotion, App check or not.
_vendored, g.FRESHNESS_SCRIPT = g.FRESHNESS_SCRIPT, _fresh_dir / "absent.py"
try:
    assert "is not vendored" in promo()[0]
    assert "is not vendored" in promo(rollup=ok)[0]
finally:
    g.FRESHNESS_SCRIPT = _vendored
# CHECKS_APP_ID belongs to the script: the guard passes the environment through and does not read it.
g.os.environ["CHECKS_APP_ID"] = "99"
try:
    res, runs, _ = promo(rollup=ok)
    assert res is None and len(runs) == 1 and runs[0][2]["CHECKS_APP_ID"] == "99", (res, len(runs), runs and runs[0][2].get("CHECKS_APP_ID"))
finally:
    del g.os.environ["CHECKS_APP_ID"]
# A squash or rebase merge into main is not a promotion: neither check runs, whatever the script would say.
for cmd in (PIN, "gh pr merge 5 --rebase --match-head-commit " + HEAD_SHA, "gh pr merge 5 --merge=false --squash --match-head-commit " + HEAD_SHA,
            "gh pr merge 5 -s --match-head-commit " + HEAD_SHA, "gh pr merge 5 -r --match-head-commit " + HEAD_SHA):
    res, runs, paths = promo(cmd, fresh=_R(1))
    assert res is None and not runs and not any("/pulls" in x for x in paths), (cmd, res)
# Merges into any other base are unaffected, merge commit or not.
for base in ("staging", "release/v1"):
    res, runs, paths = promo(base=base, fresh=_R(1), pulls=[])
    assert res is None and not runs and not any("/pulls" in x for x in paths), (base, res)
# No method flag: an interactive gh would ask for one after the hook ran, so it is checked as a merge commit.
res, runs, paths = promo("gh pr merge 5 --match-head-commit " + HEAD_SHA, fresh=_R(1))
assert "not fresh" in res and len(runs) == 1, res
assert "not fresh" in promo("gh pr merge 5 --squash=false --match-head-commit " + HEAD_SHA, fresh=_R(1))[0]
# One hook-wide budget: once it is spent, no gh call or script runs and every merge is refused, squash
# included, rather than letting the hook time out (a timed-out hook allows the command).
def _no_call(args, *a, **k):
    raise AssertionError(f"ran {args[:3]} with the budget spent")
_budget, g.HOOK_BUDGET_S, g.subprocess.run, _fake_fork, g.unpinned_fork = g.HOOK_BUDGET_S, 0, _no_call, g.unpinned_fork, _real_fork
try:
    for cmd in (PROMO, PIN, "gh pr create --fill", "git merge origin/main"):
        assert "ran out of time" in g.check(cmd, "/r"), cmd
finally:
    g.HOOK_BUDGET_S, g.subprocess.run, g.unpinned_fork = _budget, _run, _fake_fork
# A lookup the spent budget cut short refuses; it never falls back to the all-green rule (round-3 P1): the
# required-checks policy lookup "fails" with the budget spent, which alone would mean "every check green".
def _spend(args, *a, **k):
    if "/contents/" in " ".join(args):
        g.HOOK_END = g.time.monotonic() - 1
        raise g.subprocess.TimeoutExpired(args, 15)
    return _stub(args, *a, **k)
_stub = _gh(rollup=ok, base="staging", policy={"required": ["pytest"]})
g.subprocess.run = _spend
try:
    assert "ran out of time" in g.check(PIN, "/r")
finally:
    g.subprocess.run = _run
# A merge runs alone (round-6 design reset of rounds 3-6): anything else in the call could change the PR, its repo
# or the directory before the merge, so every compound spelling refuses before any lookup.
for cmd in ("gh pr edit 5 --base main && " + PROMO, "gh pr edit 5 -B main; " + PROMO,
            "gh api -X PATCH repos/o/r/pulls/5 -f base=main --template --method=GET && " + PROMO,
            "gh pr reopen 7 && " + PROMO, "git push origin HEAD:other && " + PROMO,
            "git -c alias.publish=push publish origin HEAD:other && " + PROMO.replace("gh pr merge 5", "gh pr merge 5 -R o/r"),
            "git remote -v set-url origin git@x:t/r && " + PROMO,
            "git config --replace-all remote.origin.url x list && " + PROMO,
            "gh repo set-default t/r && " + PROMO, "cd /a || cd /b; " + PROMO, "cd /r && " + PIN,
            "GIT_DIR=/a/.git " + PROMO, "env " + PIN, PROMO + " 2>&1 | tail -5", PROMO + " && echo done", PROMO + " & git push",
            "git config --get-color color.ui && " + PROMO, "gh pr view 5 && " + PIN):
    res, runs, _ = promo(cmd, base="staging")
    assert res and "run the merge on its own" in res and not runs, (cmd, res)
for cmd in (PROMO, PIN, PROMO + "  # reviewed", "/usr/local/bin/" + PIN):
    assert promo(cmd)[0] is None, cmd
# Round 7: an expansion runs a command before the merge; a redirection can hide a flag or a second command.
for cmd in (PROMO + ' --body "$(gh pr edit 5 --base main)"', PROMO + " --body `gh pr edit 5 --base main`",
            PROMO + " 2>&1", PIN + " &>/dev/null", PROMO + " &>log -R o/other", PROMO + " & >log gh pr edit 5 -B main",
            PROMO + " > --squash", PROMO + " > --disable-auto", PROMO + " <<EOF\nx\nEOF"):
    res, runs, _ = promo(cmd, base="staging")
    assert res and "run the merge on its own" in res and not runs, (cmd, res)
# Round 8: a brace expansion adds flags the guard never read; `\r` and `\ ` lex differently in Bash and shlex.
for cmd in (PROMO + " --{repo=owner/other,delete-branch}", PROMO + " --body note\r--squash",
            PROMO + " --body note\r--disable-auto", PROMO + " --subject Release\\ #42", PROMO + " --squa?h",
            PROMO + " --[s]quash", PROMO + " -R ~/x"):
    res, runs, _ = promo(cmd, base="staging")
    assert res and "run the merge on its own" in res and not runs, (cmd, res)
# Quoted text may hold those characters.
for cmd in (PROMO + " --subject 'Release #42 {x} [ci] *~?'", PROMO + ' --body "a {b} [c]"'):
    assert promo(cmd)[0] is None, cmd
# Round 13 (R2): only active shell syntax refuses. Literal characters in single quotes, `<>{}*?[]~` in double
# quotes, and anything in a comment pass; `$` or a backtick inside double quotes still expands, so it refuses.
for cmd in (PROMO + " --body 'a > b'", PROMO + " --subject 'price $5'", PROMO + "  # price $5",
            PIN + " --body 'see `x` and $(y) | z; w'", PROMO + ' --body "a > b < c"', PROMO + " --body 'it''s'"):
    assert promo(cmd)[0] is None, cmd
for cmd in (PROMO + ' --subject "price $5"', PROMO + ' --body "`id`"', PROMO + " --body 'a' $(x)",
            PROMO + " --body 'unclosed $(x)", PROMO + " --body \"it's $(x)\"", PROMO + " --body 'a'>b",
            PROMO + " # x\n" + "gh pr edit 5 -B main"):
    res, runs, _ = promo(cmd, base="staging")
    assert res and not runs, (cmd, res)
# Allow parity (round 13): the common merge shapes the guard is meant to keep allowing.
for cmd in (PIN, PROMO, "gh pr merge 5 --squash --delete-branch --match-head-commit " + HEAD_SHA,
            "gh pr merge 5 --squash --match-head-commit " + HEAD_SHA + " --subject 'feat(x): y (#5)'",
            "gh pr merge 5 --merge --match-head-commit " + HEAD_SHA + " --body 'Promote staging to main'",
            "gh pr merge https://github.com/o/r/pull/5 --squash --match-head-commit " + HEAD_SHA,
            "gh pr merge 5 -R o/r --squash --match-head-commit " + HEAD_SHA,
            "gh pr merge 5 --rebase --match-head-commit " + HEAD_SHA, PIN + "  # cop: review gate green"):
    assert promo(cmd)[0] is None, cmd
# Round 14 (R2): a backslash in a comment or inside single quotes is literal, so it passes (allow parity).
for cmd in (PROMO + "  # harmless \\ comment", PROMO + " --body 'C:\\docs'", PIN + " --subject 'a\\b'"):
    assert promo(cmd)[0] is None, cmd
# An active backslash still refuses: unquoted, or inside double quotes where it escapes.
for cmd in (PROMO + ' --body "C:\\docs"', PROMO + ' --body "a\\"b"', PROMO + " --body a\\ b"):
    res, runs, _ = promo(cmd, base="staging")
    assert res and "run the merge on its own" in res and not runs, (cmd, res)
# Known gap, pinned (aec cop ruling, nevar-platform-ops#218 comment 7469958977; fix owned by
# plans/2026-12-06-pr-guard-quoting-scanner.md). The parser does not decode `$'...'` or `$"..."` words or
# expand globs, so a gh or merge spelled that way is not recognised as a merge and none of the merge checks run:
# check() allows it and the real hook exits 0, the same as main 1.6.6. When the shared tokenizer lands, these
# flip to refusals; move them to the refusal tables then, deliberately.
_KNOWN_GAP = ('$"gh" pr merge 5 --merge --match-head-commit=' + HEAD_SHA,
              'gh $"pr" merge 5 --merge --match-head-commit=' + HEAD_SHA,
              'gh pr $"merge" 5 --merge --match-head-commit=' + HEAD_SHA,
              "$'\\x67h' pr merge 5 --merge --match-head-commit=" + HEAD_SHA,
              "gh pr $'\\155erge' 5 --merge --match-head-commit=" + HEAD_SHA,
              "$'gh\\0junk' pr merge 5 --merge --match-head-commit=" + HEAD_SHA,
              "gh pr $'merge\\0junk' 5 --merge --match-head-commit=" + HEAD_SHA,
              "# $'\n$'\\x67h' pr merge 5 --merge --match-head-commit=" + HEAD_SHA,
              "printf %s \"$'\"; $'gh\\0junk' pr merge 5 --merge --match-head-commit=" + HEAD_SHA,
              "g[h] pr merge 5 --merge --match-head-commit=" + HEAD_SHA,
              "g? pr merge 5 --merge --match-head-commit=" + HEAD_SHA)
for cmd in _KNOWN_GAP:
    assert not list(g.merge_calls(cmd, "/r")) and g.check(cmd, "/r") is None, ("known gap changed; see plan", cmd)
for cmd in _KNOWN_GAP[7:9]:  # the cop batch-5 inputs, through the real hook as Claude Code runs it
    _r = _run([g.sys.executable, str(Path(__file__).parent.parent / "scripts" / "pr-guard.py")],
              input=json.dumps({"tool_name": "Bash", "tool_input": {"command": cmd}, "cwd": str(_home)}),
              capture_output=True, text=True, timeout=20, cwd=str(_home),
              env={"PATH": "/usr/bin:/bin", "HOME": str(_home), "CLAUDE_PROJECT_DIR": str(_home), "AGENT_FEEDBACK_BIN": ""})
    assert _r.returncode == 0, ("known gap changed; see plan", cmd, _r.returncode)
# Spellings the parser does read as a merge still refuse unless the merge runs alone (`g''h` reads as gh
# and runs alone, so it gets the full checks).
for cmd in ("$'gh' pr merge 5 --merge --match-head-commit=" + HEAD_SHA, "\\gh pr merge 5 --merge --match-head-commit=" + HEAD_SHA):
    res, runs, paths = promo(cmd)
    assert res and "run the merge on its own" in res and not runs and not paths, (cmd, res, len(runs), paths)
assert g.check("gh pr comment 5 --body 'will merge after CI'", "/r") is None
# Text that only mentions gh and merge is not a merge.
for cmd in ("git status # gh merge", "printf %s 'gh pr merge'", "git commit -m $'fix\\n\\nmerge notes'"):
    assert g.check(cmd, "/r") is None, cmd
for cmd in (PROMO + "  # harmless \\ comment", PROMO + " --body 'C:\\docs'", PIN + " --subject 'a\\b'"):
    assert promo(cmd)[0] is None, cmd
# Round 9: case-insensitive APFS runs `GH` as gh, so the name check ignores case.
assert "never bypass" in merge("GH pr merge 5 --admin --squash", rollup=ok)
for cmd in ("GH" + PROMO[2:], "/opt/homebrew/bin/Gh" + PIN[2:]):
    assert promo(cmd)[0] is None, cmd
res, runs, _ = promo("GH" + PROMO[2:] + " --{repo=owner/other,delete-branch}", base="staging")
assert res and "run the merge on its own" in res and not runs, res
# Unparseable text that may merge refuses before any lookup.
res, runs, _ = promo('g"h" pr merge 5 --merge --body "$(printf \'"\')"', base="staging")
assert res and "can't parse" in res and not runs, res
# The watchdog (round-4 P1): a lookup or a blocking open still running when the budget ends refuses, never
# lets the hook time out. Each stub ignores its own timeout; only the alarm can stop it.
def _hang(args, *a, **k):
    if g.sys._getframe(1).f_globals is not vars(g):  # the parity replay's other guard copies share subprocess
        return _run(args, *a, **k)
    g.time.sleep(30)
_budget, g.HOOK_BUDGET_S, g.subprocess.run, _fake_fork, g.unpinned_fork = g.HOOK_BUDGET_S, 1.5, _hang, g.unpinned_fork, _real_fork
_inner = g._check
try:
    for cmd in (PROMO, PIN, "gh pr create --fill", "git merge origin/main"):
        _t0 = g.time.monotonic()
        assert "ran out of time" in (g.check(cmd, "/r") or ""), cmd
        assert g.time.monotonic() - _t0 < 3, cmd
    _fifo = _fresh_dir / "body.fifo"
    os.mkfifo(_fifo)
    # a blocking open (a --body-file FIFO with no writer) inside the checks; swapped in through _check so the
    # parity replay never hands a FIFO path to an older guard, which has no watchdog and would hang
    g._check = lambda *a: open(_fifo).read()
    _t0 = g.time.monotonic()
    assert "ran out of time" in (g.check("true", "/r") or "")
    assert g.time.monotonic() - _t0 < 3
finally:
    g.HOOK_BUDGET_S, g.subprocess.run, g.unpinned_fork, g._check = _budget, _run, _fake_fork, _inner
assert g.signal.getitimer(g.signal.ITIMER_REAL)[0] == 0  # the alarm is cancelled after every check
# An alarm on the way out of _check (round-5 P2) still refuses cleanly and restores the previous handler.
def _late(*a):
    g.signal.setitimer(g.signal.ITIMER_REAL, 0.05)
    g.time.sleep(0.2)  # the alarm lands here, after _check has its answer
    return None
_inner, g._check = g._check, _late
_prev = g.signal.getsignal(g.signal.SIGALRM)
try:
    assert "ran out of time" in (g.check("true", "/r") or "")
finally:
    g._check = _inner
assert g.signal.getsignal(g.signal.SIGALRM) is _prev
# A red check still blocks first, before any freshness lookup.
res, runs, paths = promo(rollup=[{"name": "pytest", "conclusion": "FAILURE"}, APP_GUARD])
assert "not all green" in res and not runs and not any("/pulls" in x for x in paths), res
g.FRESHNESS_SCRIPT = _real_script

def test_pr_guard():
    """pytest entry point: the asserts above run at import, so a failure is a collection error."""

# Repo selectors (GH_REPO, GH_HOST, …): the guard looks the PR up in its own environment, so a merge command that
# sets, clears or hides one is blocked as text, whatever the shell syntax around it. Every bypass found in review
# (codex rounds 1-3 on claude-skills #167) is a case here.
SHA = "a" * 40
MERGE = f"gh pr merge 5 --squash --match-head-commit {SHA}"
risky = [
    f"GH_REPO=owner/red {MERGE}",
    f"GH_REPO=`printf owner/red; :` {MERGE}",            # backtick holding an operator
    f"GH_REPO=owner/red >/dev/null {MERGE}",             # redirection before the executable
    f"set -a; GH_REPO=owner/red >/dev/null; {MERGE}",    # assignment-only statement, exported by allexport
    f"set -k\n{MERGE} GH_REPO=owner/red",                # keyword mode turns a trailing word into the environment
    f"set -o allexport; GH_HOST=x; {MERGE}",
    f"export GH_REPO=owner/red; {MERGE}",
    f"GH_HOST=ghe.example.com {MERGE} -R owner/repo",
    f"GH_ENTERPRISE_TOKEN=x {MERGE}",
    # `NAME+=x` appends to the inherited value (GH_REPO=danger- inherited merges danger-owner/repo): no append
    # resolution here, the text scan blocks every mention (review-gate merge-guard resolves it; see 3.9.1).
    f"GH_REPO+=owner/repo {MERGE}",
    f"GH_HOST+=.example {MERGE} -R owner/repo",
    f"GH_ENTERPRISE_TOKEN+=x {MERGE}",
    f"GITHUB_ENTERPRISE_TOKEN+=x {MERGE}",
    f"env GH_REPO+=owner/repo {MERGE}",
    f"XDG_CONFIG_HOME=/tmp/x {MERGE}",
    f"HOME=/tmp/x {MERGE}",
    f"export HOME=/tmp/x; {MERGE}",
    f"G\\H_REPO=owner/red {MERGE}",                      # quoting inside the name
    f"'GH_REPO'=owner/red {MERGE}",
    f"printf -v GH_REPO owner/red; {MERGE}",
    f"read GH_REPO <<< owner/red; {MERGE}",
    f"n=GH_REPO; export \"$n=owner/red\"; {MERGE}",      # name built at run time
    f"declare -x \"$n=owner/red\"; {MERGE}",
    f"eval \"$setup\"; {MERGE}",
    f"source ./env.sh; {MERGE}",
    f". ./env.sh; {MERGE}",
    f"> /dev/null . ./env.sh; {MERGE}",
    f"unset GH_HOST; {MERGE}",
    f"env $VARS {MERGE}",
    f"env `cat vars` {MERGE}",
    f"{MERGE}; export GH_REPO=owner/red",                # a loop reaches the merge again
    f"for GH_REPO in a/b; do {MERGE}; done",
    f"(GH_REPO=a/b; {MERGE})",
    f"bash -c 'GH_REPO=a/b {MERGE}'",
    f"GH_REPO=a/b {MERGE} 'unterminated",                # unparseable
]
for c in risky:
    assert g.selector_risk(c), c
    assert "Blocked" in g.check(c, "/r"), c

# An inherited selector the merge's `env` could drop blocks too; without `env` it does not.
g.os.environ["GH_HOST"] = "ghe.example.com"
try:
    assert g.selector_risk(f"env -i {MERGE} -R o/r")
    assert g.selector_risk(f"env -u GH_HOST {MERGE} -R o/r")
    assert g.selector_risk(f"{MERGE} -R o/r") is None
finally:
    del g.os.environ["GH_HOST"]

# Not risks: a plain pinned merge, selector words that are not about a merge, reads of HOME, git add ., plain env.
fine = [
    f"{MERGE} -R owner/repo",
    f"cd /x && {MERGE}",
    f"set -e; {MERGE}",
    f"set -euo pipefail; {MERGE}",
    f"cd \"$HOME/projects/x\" && {MERGE}",
    f"cd ${{HOME}}/x && {MERGE}",
    f"git add . && git status; {MERGE} -R o/r",
    f"env GH_TOKEN=x {MERGE}" if False else f"env FOO=bar {MERGE} -R o/r",
    "GH_REPO=owner/repo gh pr view 5",                   # no merge in the command
    "export GH_REPO=owner/repo; gh pr list",
    "git merge origin/staging",                          # no gh
    "git commit -m 'fix GH_REPO handling'",
]
for c in fine:
    assert g.selector_risk(c) is None, c

# Round 5. A leading redirection no longer hides the merge from segments(): the merge is seen and its -R checked.
for c, repo in [(">/dev/null gh pr merge 5 -R owner/red", "owner/red"), ("> /dev/null gh pr merge 5 -R owner/red", "owner/red"),
                ("2>&1 gh pr merge 5 -R owner/red", "owner/red"), ("&>/dev/null gh pr merge 5 -R owner/red", "owner/red"),
                ("</dev/null gh pr merge 5 -R owner/red", "owner/red"), ("2>/dev/null gh pr merge 5 -R owner/red", "owner/red"),
                ("FOO=1 >/dev/null gh pr merge 5 -R owner/red", "owner/red"), ("<<< x gh pr merge 5 -R owner/red", "owner/red"),
                ("gh pr merge 5 -R owner/red >/dev/null 2>&1", "owner/red")]:
    calls = list(g.merge_calls(c, "/r"))
    assert len(calls) == 1 and calls[0][3] == repo, (c, calls)
# ...so the merge guards that read the merge now fire: --admin behind a redirection is blocked.
for c in [">/dev/null gh pr merge 5 --admin -R o/r", "2>&1 gh pr merge 5 --auto -R o/r", "< /dev/null gh pr merge 5 --admin"]:
    assert "Blocked" in g.check(c, "/r"), c
# A quoted word that merely starts with `>` is an argument, not a redirection.
assert [a for a in g.segments("echo '>x' gh")] == [["echo", ">x", "gh"]]

# Functions, aliases, nested shells and shell-loaded files can add a selector the text never spells.
more_risky = [
    "gh() { command gh \"$@\" -R owner/red; }; gh pr merge 5 -R owner/blue",
    "function gh { command gh \"$@\" -R owner/red; }; gh pr merge 5",
    "gh () { command gh \"$@\" -R owner/red; }; gh pr merge 5",
    "alias gh='gh -R owner/red'; gh pr merge 5",
    "shopt -s expand_aliases; gh pr merge 5",
    "unalias gh; gh pr merge 5",
    "bash -c '. /tmp/selector.sh; gh pr merge 5 -R o/r'",
    "sh -c 'gh pr merge 5 -R o/r'",
    "/bin/zsh -c 'gh pr merge 5 -R o/r'",
    "BASH_ENV=/tmp/selector.sh bash -c 'gh pr merge 5 -R o/r'",
    "SHELLOPTS=allexport gh pr merge 5 -R o/r",
    "export BASHOPTS=x; gh pr merge 5 -R o/r",
    "enable -n gh; gh pr merge 5",
    # one command per selector name and per shell name, so dropping any one entry fails a test
    "BASH_ENV=/tmp/s.sh gh pr merge 5 -R o/r",
    "BASHOPTS=x gh pr merge 5 -R o/r",
    "GH_REPO=owner/red env -i gh pr merge 5 -R o/r",
    "GH_REPO=owner/red env -u GH_REPO gh pr merge 5 -R o/r",
    "dash -c 'gh pr merge 5 -R o/r'",
    "ksh -c 'gh pr merge 5 -R o/r'",
    "ash -c 'gh pr merge 5 -R o/r'",
    "fish -c 'gh pr merge 5 -R o/r'",
    "csh -c 'gh pr merge 5 -R o/r'",
    "tcsh -c 'gh pr merge 5 -R o/r'",
    "find . -exec bash -c 'gh pr merge 5 -R o/r' ';'",
    "env bash -c 'gh pr merge 5 -R o/r'",
    # git and gh run an argument as a command in some subcommands, so their arguments are not data there
    "git submodule foreach --recursive bash -c 'gh pr merge 5 --squash'",
    # git accepts any prefix of a long option, so an abbreviated exec option still runs the shell
    "git fetch --upload-p bash origin && gh pr merge 5 -R o/r",
    "git push --exe bash origin && gh pr merge 5 -R o/r",
    "git clone --upload-p bash x && gh pr merge 5 -R o/r",
    "git rebase --exe bash --root && gh pr merge 5 -R o/r",
    "git clone -u bash x && gh pr merge 5 -R o/r",
    "git clone --template -- -u bash --no-local . /tmp/c && gh pr merge 5 -R o/r",  # `--` here is the template value
    "git clone -- -u bash && gh pr merge 5 -R o/r",  # fails closed rather than parse option arity (repo named -u)
    "git --exec-p bash status && gh pr merge 5 -R o/r",
    "git bisect run bash -c 'gh pr merge 5 -R o/r'",
    "git rebase --exec bash main && gh pr merge 5 -R o/r",
    "git fetch --upload-pack bash origin && gh pr merge 5 -R o/r",
    "gh extension exec bash -c 'gh pr merge 5 -R o/r'",
    "gh alias set --shell m 'bash -c \"gh pr merge 5 -R o/r\"'",
]
for c in more_risky:
    assert g.selector_risk(c), c
    assert "Blocked" in g.check(c, "/r"), c

# A literal commit subject or body is text, not a selector or a builtin; an expansion in it still blocks.
more_fine = [
    "gh pr merge 5 --squash -R o/r --subject 'fix GH_REPO handling'",
    "gh pr merge 5 --squash -R o/r --body export",
    "gh pr merge 5 --squash -R o/r -t 'unset HOME' -b 'alias gh'",
    "gh pr merge 5 --squash -R o/r --subject='GH_HOST docs' --body='run bash -c'",
    "gh pr merge 5 --squash -R o/r --body 'bash'",
    "gh pr merge 5 --squash -R o/r 2>&1",
    ">/dev/null gh pr merge 5 -R o/r",
    # a shell name that is only an argument of a reading command is data, not a nested shell
    "gh pr view 5 --json body --jq .body | grep bash && gh pr merge 5 --squash -R o/r",
    "cd /tmp/bash && gh pr merge 5 --squash -R o/r",
    "ls bash; gh pr merge 5 --squash -R o/r",
    "echo sh; gh pr merge 5 --squash -R o/r",
    "git log --grep bash && gh pr merge 5 --squash -R o/r",
    "git status --u -- bash && gh pr merge 5 --squash -R o/r",  # --u is --untracked-files here, not --upload-pack
    "git checkout bash && gh pr merge 5 --squash -R o/r",
    "git -C /tmp/sh status && gh pr merge 5 --squash -R o/r",
    "git push origin feature/bash && gh pr merge 5 --squash -R o/r",
    "git fetch origin feature/bash && gh pr merge 5 --squash -R o/r",
    "git pull origin sh && gh pr merge 5 --squash -R o/r",
]
for c in more_fine:
    assert g.selector_risk(c) is None, c
    assert not (g.check(c, "/r") or "").startswith("Blocked: this merge command uses"), c
for c in ["gh pr merge 5 -R o/r --subject \"$X GH_REPO\"", "gh pr merge 5 -R o/r --body \"$(export GH_REPO=a/b)\"",
          "gh pr merge 5 -R o/r --subject 'a' ; export GH_REPO=x/y"]:
    assert g.selector_risk(c), c
# ---- 1.9.0: not-green-ok waives GitHub's billing refusals on the ask#463 PRs, nothing else ----
# 1.11.0: a pattern (head branch exactly ci/ubicloud-runners in the org) plus one named exception, not a PR table.
assert (g.NOT_GREEN_ORG, g.NOT_GREEN_BRANCH) == ("bernierllc", "ci/ubicloud-runners")
assert g.NOT_GREEN_EXTRA_PRS == {("bernierllc/nevar-plan", 178, "ci/ubicloud-runners-v2")}
for _repo, _n, _br, _ok in [("bernierllc/nevar-api", 129, "ci/ubicloud-runners", True),
                            ("bernierllc/nevar-app", 69, "ci/ubicloud-runners", True),
                            ("bernierllc/any-future-repo", 1, "ci/ubicloud-runners", True),
                            ("bernierllc/nevar-plan", 178, "ci/ubicloud-runners-v2", True),
                            ("bernierllc/nevar-plan", 179, "ci/ubicloud-runners-v2", False),  # the exception is one PR
                            ("bernierllc/nevar-platform-ops", 466, "ci/ubicloud-runners", True),
                            ("bernierllc/nevar-platform-ops", 478, "feat/service-template-render", False),  # 1.11.3: 478 needs no waiver
                            ("bernierllc/nevar-api", 129, "ci/ubicloud-runners-v2", False),
                            ("bernierllc/nevar-api", 129, "ci/ubicloud-runners-x", False),
                            ("bernierllc/nevar-api", 129, "ci/ubicloud-runner", False),
                            ("bernierllc/nevar-api", 129, "feat/ci/ubicloud-runners", False),
                            ("bernierllc/nevar-api", 129, "CI/ubicloud-runners", False),
                            ("bernierllc/nevar-api", 129, "main", False),
                            ("bernierllc/nevar-api", 129, "refs/heads/ci/ubicloud-runners", False),
                            ("bernierllc/nevar-api", 129, "ci/ubicloud-runners ", False),
                            ("BernierLLC/nevar-api", 129, "ci/ubicloud-runners", False),
                            ("bernierllc-evil/nevar-api", 129, "ci/ubicloud-runners", False),
                            ("other/nevar-api", 129, "ci/ubicloud-runners", False)]:
    assert g.ubicloud_pr(_repo, _n, _br) is _ok, (_repo, _n, _br)
assert g.NOT_GREEN_BASE == "staging"
assert g.BILLING_ANNOTATION.startswith("The job was not started because recent account payments have failed")
_real_until = g.NOT_GREEN_UNTIL
g.NOT_GREEN_UNTIL = g.datetime.date.max  # hermetic: the waiver tests must not depend on today's date
_real_org, _real_extra = g.NOT_GREEN_ORG, g.NOT_GREEN_EXTRA_PRS
g.NOT_GREEN_ORG, g.NOT_GREEN_EXTRA_PRS = "o", frozenset()  # the stub PRs live in o/r
BR = "ci/ubicloud-runners"
ADMIN_RID = 777  # the stub's one ruleset on staging (read live)
MARK = f"# not-green-ok: {g.NOT_GREEN_REASON} {HEAD_SHA}"
WAIVE = f"{PIN} {MARK}"
BILL = [g.BILLING_ANNOTATION]
def jid(e):
    return g.RUN_ID.search(e["detailsUrl"]).group(2)
def waive(rollup, notes=None, cmd=WAIVE, bill=True, **kw):
    kw.setdefault("head_ref", BR)
    kw.setdefault("base", "staging")
    if bill:
        kw.setdefault("annotations", {jid(e): BILL for e in rollup if e.get("conclusion") == "FAILURE"})
    return guard(rollup, notes, cmd=cmd, **kw)
def blocked(m, *words):
    assert m and m.startswith("Blocked: checks are not all green") and all(w in m for w in words), m

assert g.waiver_sha(MARK) == HEAD_SHA
assert g.waiver_sha(f"{MARK}\n{MARK}") == HEAD_SHA
assert g.waiver_sha(f"{MARK}\n# not-green-ok: {g.NOT_GREEN_REASON} {'b' * 40}") is None  # two shas: ambiguous
for bad_marker in ["# not-green-ok: ask#999 8013193245 8016600761 " + HEAD_SHA, f"# not-green-ok: ask#463 8013193245 {HEAD_SHA}",
                   f"# not-green-ok: {g.NOT_GREEN_REASON} abc1234", f"# not-green-ok: {g.NOT_GREEN_REASON}",
                   f"# not-green-ok: {g.NOT_GREEN_REASON} {HEAD_SHA} and more", f"echo '{MARK}'",
                   f"echo x\n  {MARK[2:]}"]:
    assert g.waiver_sha(bad_marker) is None, bad_marker

bill_gate = ck("Review Gate", "FAILURE", wf="Review Gate")
bill_nsync = ck("Notion Sync", "FAILURE", wf="Notion Sync")
good = ck("Test & Build")
# Accept: every red check is a billing refusal on a listed PR at the marked, pinned, live head. Each is logged.
notes = []
assert waive([good, bill_gate, bill_nsync], notes) is None
assert len(notes) == 2 and all(n.startswith("WAIVED billing-failed check ") and HEAD_SHA in n for n in notes), notes
assert f"(run {rid(bill_gate)}," in notes[0] and "Review Gate" in notes[0], notes
# ...also when the failed check is a required one (the ruleset names Review Gate), but a missing required check still blocks.
assert waive([good, bill_gate], policy=EMPTY, rules=RULESET_GATE) is None
blocked(waive([good], policy=EMPTY, rules=RULESET_GATE), "required check Review Gate is MISSING")
# The same rollup without the marker, or with it aimed at another sha, blocks exactly as before.
blocked(waive([good, bill_gate], cmd=PIN), "Review Gate: FAILURE")
other = "b" * 40
blocked(waive([good, bill_gate], cmd=f"{PIN} # not-green-ok: {g.NOT_GREEN_REASON} {other}"), "Review Gate: FAILURE")
blocked(waive([good, bill_gate], cmd=f"gh pr merge 5 --squash --match-head-commit {other} # not-green-ok: {g.NOT_GREEN_REASON} {other}"),
        "Review Gate: FAILURE")  # marker and pin agree, the PR's live head is another sha
blocked(waive([good, bill_gate], cmd=f"{PIN} # not-green-ok: ask#999 8013193245 8016600761 {HEAD_SHA}"), "Review Gate: FAILURE")
blocked(waive([good, bill_gate], cmd=f"{PIN} --body '{MARK}'"), "Review Gate: FAILURE")  # quoted text is not a comment
# Only the listed PRs: another head ref, another repo, a fork branch, another host.
blocked(waive([good, bill_gate], head_ref="feat"), "Review Gate: FAILURE")
blocked(waive([good, bill_gate], head_ref="ci/ubicloud-runners-v2"), "Review Gate: FAILURE")
blocked(waive([good, bill_gate], host="ghe.example.com"), "Review Gate: FAILURE")
blocked(waive([good, bill_gate], base="main"), "Review Gate: FAILURE")  # a main-based PR needs its own table entry
# 1.11.2: a main-based PR is waived only when NOT_GREEN_MAIN_PRS names (repo, number) at exactly the marked live head.
# 1.11.3: the one entry is nevar-platform-ops #466 at its re-vendor head.
# 1.11.4: plus the 14 held main-based ci/ubicloud-runners PRs of ruling work:ubicloud-rollout-finish, each at one head.
assert g.NOT_GREEN_MAIN_PRS[("bernierllc/nevar-platform-ops", 466)] == "96f76f49e34a4fcc893654ce198a7b08344842f0"
assert len(g.NOT_GREEN_MAIN_PRS) == 15 and all(re.fullmatch(r"[0-9a-f]{40}", v) for v in g.NOT_GREEN_MAIN_PRS.values())
assert sorted(k for k in g.NOT_GREEN_MAIN_PRS if k[1] != 466) == [('bernierllc/agency-agents', 22), ('bernierllc/aihelp', 5), ('bernierllc/brain-trust-mcp', 22), ('bernierllc/claude-skills', 235), ('bernierllc/communitycenter', 2), ('bernierllc/demo-repository', 1), ('bernierllc/nevar-aec-catalog', 36), ('bernierllc/neverhub', 1), ('bernierllc/retrograde', 3), ('bernierllc/review-gate-repro14', 7), ('bernierllc/rondemo', 6), ('bernierllc/spammer_evidence', 18), ('bernierllc/symmetrical-octo-couscous-demo-repository', 1), ('bernierllc/tools', 459)]  # the ruling's 14, nothing else
assert ("bernierllc/nevar-aec-catalog", 37) not in g.NOT_GREEN_MAIN_PRS  # excluded: not in the ruling
assert not any(k[0] == "bernierllc/shopify-shadow-cart" for k in g.NOT_GREEN_MAIN_PRS)
_real_main = g.NOT_GREEN_MAIN_PRS
g.NOT_GREEN_MAIN_PRS = {("o/r", 5): HEAD_SHA}
assert waive([good, bill_gate], base="main") is None
blocked(waive([good, bill_gate]), "Review Gate: FAILURE")  # a PR named for main is waived on main only, never retargeted to staging
g.NOT_GREEN_MAIN_PRS = {("o/r", 6): HEAD_SHA}
assert waive([good, bill_gate]) is None  # staging is unchanged for every PR the table does not name
g.NOT_GREEN_MAIN_PRS = {("o/r", 5): HEAD_SHA}
blocked(waive([good, bill_gate], base="main", head_ref="ci/ubicloud-runners-v2"), "Review Gate: FAILURE")  # branch must match
blocked(waive([good, bill_gate], base="main", head_ref="feat"), "Review Gate: FAILURE")
blocked(waive([good, bill_gate], base="main", head_repo="u/r"), "Review Gate: FAILURE")
blocked(waive([good, bill_gate], base="main", host="ghe.example.com"), "Review Gate: FAILURE")
blocked(waive([good, bill_gate], base="release"), "Review Gate: FAILURE")  # only staging or a named main PR
g.NOT_GREEN_MAIN_PRS = {("o/r", 5): "c" * 40}  # named at another head: a push after the ask cannot ride the entry
blocked(waive([good, bill_gate], base="main"), "Review Gate: FAILURE")
g.NOT_GREEN_MAIN_PRS = {("o/r", 6): HEAD_SHA}  # another PR number in the same repo
blocked(waive([good, bill_gate], base="main"), "Review Gate: FAILURE")
g.NOT_GREEN_MAIN_PRS = {("x/r", 5): HEAD_SHA}  # the same number in another repo
blocked(waive([good, bill_gate], base="main"), "Review Gate: FAILURE")
g.NOT_GREEN_MAIN_PRS = {}
blocked(waive([good, bill_gate], base="main"), "Review Gate: FAILURE")
g.NOT_GREEN_MAIN_PRS = _real_main
# the shipped entry end to end through waiver_applies: org and tables real
g.NOT_GREEN_ORG, g.NOT_GREEN_EXTRA_PRS = _real_org, _real_extra
_p466 = {"url": "https://github.com/bernierllc/nevar-platform-ops/pull/466", "number": 466, "baseRefName": "main",
         "headRefName": "ci/ubicloud-runners", "headRefOid": "96f76f49e34a4fcc893654ce198a7b08344842f0",
         "headRepository": {"nameWithOwner": "bernierllc/nevar-platform-ops"}}
assert g.waiver_applies(_p466, _p466["headRefOid"])
_other = "5" * 40
assert not g.waiver_applies({**_p466, "headRefOid": _other}, _other)  # a push after the ask
assert not g.waiver_applies({**_p466, "baseRefName": "staging"}, _p466["headRefOid"])  # retargeted
assert not g.waiver_applies({**_p466, "number": 478}, _p466["headRefOid"])
_t459 = {**_p466, "url": "https://github.com/bernierllc/tools/pull/459", "number": 459,
         "headRefOid": "8bb246f6907a8b297e06888941a86ea0c1c45083", "headRepository": {"nameWithOwner": "bernierllc/tools"}}
assert g.waiver_applies(_t459, _t459["headRefOid"])  # 1.11.4
assert not g.waiver_applies({**_t459, "headRefOid": _other}, _other)  # a push after the ruling
# 1.11.5: ci/hub-runner-revendor is covered on a staging base only, by exact branch name, in the org
assert g.NOT_GREEN_STAGING_BRANCHES == {"ci/hub-runner-revendor"}
_hub = {**_p466, "url": "https://github.com/bernierllc/nevar-dns/pull/15", "number": 15, "baseRefName": "staging",
        "headRefName": "ci/hub-runner-revendor", "headRefOid": "9" * 40, "headRepository": {"nameWithOwner": "bernierllc/nevar-dns"}}
assert g.waiver_applies(_hub, _hub["headRefOid"])
assert not g.waiver_applies({**_hub, "baseRefName": "main"}, _hub["headRefOid"])  # never main
_main_named = dict(g.NOT_GREEN_MAIN_PRS)
g.NOT_GREEN_MAIN_PRS[("bernierllc/nevar-dns", 15)] = _hub["headRefOid"]
assert not g.waiver_applies({**_hub, "baseRefName": "main"}, _hub["headRefOid"])  # not even if the main table named it
g.NOT_GREEN_MAIN_PRS.clear(); g.NOT_GREEN_MAIN_PRS.update(_main_named)
for _br in ["ci/hub-runner-revendor-v2", "ci/hub-runner-revendor ", "CI/hub-runner-revendor", "ci/hub-runner-revendo",
            "feat/ci/hub-runner-revendor", "refs/heads/ci/hub-runner-revendor", "x-ci/hub-runner-revendor"]:
    assert not g.waiver_applies({**_hub, "headRefName": _br}, _hub["headRefOid"]), _br
assert not g.waiver_applies({**_hub, "url": "https://github.com/other/nevar-dns/pull/15",
                             "headRepository": {"nameWithOwner": "other/nevar-dns"}}, _hub["headRefOid"])  # another org
assert not g.waiver_applies({**_hub, "headRepository": {"nameWithOwner": "u/nevar-dns"}}, _hub["headRefOid"])  # a fork
assert not g.waiver_applies(_hub, "8" * 40)  # marker sha is not the live head
# 1.11.3: #478 is no longer named anywhere, on main or retargeted to staging
_p478 = {**_p466, "url": "https://github.com/bernierllc/nevar-platform-ops/pull/478", "number": 478,
         "headRefName": "feat/service-template-render", "headRefOid": "583ee0304cf32863605dbf5404644f37b12a4d8c"}
assert not g.waiver_applies(_p478, _p478["headRefOid"])
assert not g.waiver_applies({**_p478, "baseRefName": "staging"}, _p478["headRefOid"])
g.NOT_GREEN_ORG, g.NOT_GREEN_EXTRA_PRS = "o", frozenset()
blocked(waive([good, bill_gate], head_repo="u/r"), "Review Gate: FAILURE")  # a fork's branch of the same name
g.NOT_GREEN_ORG = "other"
blocked(waive([good, bill_gate]), "Review Gate: FAILURE")
g.NOT_GREEN_ORG = "o"
# The named exception is one PR number on one branch: -v2 is waived only there.
g.NOT_GREEN_EXTRA_PRS = frozenset({("o/r", 5, "ci/ubicloud-runners-v2")})
assert waive([good, bill_gate], head_ref="ci/ubicloud-runners-v2") is None
g.NOT_GREEN_EXTRA_PRS = frozenset({("o/r", 6, "ci/ubicloud-runners-v2")})
blocked(waive([good, bill_gate], head_ref="ci/ubicloud-runners-v2"), "Review Gate: FAILURE")
g.NOT_GREEN_EXTRA_PRS = frozenset()
blocked(waive([good, bill_gate], cmd=f"gh pr merge 5 --squash --match-head-commit {other} {MARK}"), "Review Gate: FAILURE")  # marker is the live head, the pin is not
# Marker forms: a heredoc body, a second different marker with the pin given twice, a marker only in a heredoc.
assert "run the merge on its own" in waive([good, bill_gate], cmd=f"{PIN} --body-file - <<EOF\n{MARK}\nEOF")  # refused before any waiver
assert g.waiver_sha(f"cat <<EOF\n{MARK}\nEOF") is None  # and a heredoc line is no comment
blocked(waive([good, bill_gate], cmd=f"{PIN} {MARK}\n# not-green-ok: {g.NOT_GREEN_REASON} {other}"), "Review Gate: FAILURE")
# A refused rerun never hides a real failure: an earlier attempt of the same job that ran steps blocks the waiver.
rr = rid(bill_gate)
blocked(waive([good, bill_gate], extra_jobs={rr: [{"id": 777, "name": "Review Gate", "conclusion": "failure", "steps": [{"name": "s"}]}]}),
        "Review Gate: FAILURE")
assert waive([good, bill_gate], extra_jobs={rr: [{"id": 778, "name": "Review Gate", "conclusion": "failure", "steps": []}]}) is None
assert waive([good, bill_gate], extra_jobs={rr: [{"id": 779, "name": "Other job", "conclusion": "success", "steps": [{"name": "s"}]}]}) is None
# ...also when the earlier attempt is a different run of the same workflow on this PR (a newer run superseded it).
_old = "5550001"
_oldjob = {_old: [{"id": 780, "name": "Review Gate", "conclusion": "failure", "steps": [{"name": "s"}]}]}
_oldwf = {_old: ".github/workflows/review-gate.yml"}
blocked(waive([good, bill_gate], paths=_oldwf, extra_jobs=_oldjob), "Review Gate: FAILURE")
_oldjob[_old][0]["steps"] = []  # the older run was a refusal too: still waived
assert waive([good, bill_gate], paths=_oldwf, extra_jobs=_oldjob) is None
# A job that ran steps costs one lookup, not three (the annotations call is skipped).
_calls = []
waive([good, bill_gate], steps={jid(bill_gate): 2}, calls=_calls)
assert not any(str(x).endswith("/annotations") for c in _calls for x in c), _calls
# Only that exact failure: steps ran, other or extra or missing annotation text, another conclusion, another app.
blocked(waive([good, bill_gate], steps={jid(bill_gate): 2}), "Review Gate: FAILURE")
blocked(waive([good, bill_gate], annotations={jid(bill_gate): ["Process completed with exit code 1."]}), "Review Gate: FAILURE")
blocked(waive([good, bill_gate], annotations={jid(bill_gate): BILL + ["Process completed with exit code 1."]}), "Review Gate: FAILURE")
blocked(waive([good, bill_gate], annotations={jid(bill_gate): [g.BILLING_ANNOTATION.rstrip(".") + "."]}), "Review Gate: FAILURE")
blocked(waive([good, bill_gate], annotations={jid(bill_gate): []}), "Review Gate: FAILURE")
for concl in ("CANCELLED", "TIMED_OUT", "ACTION_REQUIRED", "STARTUP_FAILURE"):
    e = ck("Review Gate", concl, wf="Review Gate")
    blocked(waive([good, e], annotations={jid(e): BILL}), f"Review Gate: {concl}")
forged = ck("Review Gate", "FAILURE", wf="Review Gate")
forged["_app"] = 4242  # same name and job URL, published by another app that holds checks:write
blocked(waive([good, forged], annotations={jid(forged): BILL}), "Review Gate: FAILURE")
# One unwaivable check blocks the whole merge, and the waivable ones are not reported as waived.
real_red = ck("Test & Build", "FAILURE")
notes = []
blocked(waive([bill_gate, real_red], notes, annotations={jid(bill_gate): BILL}), "Test & Build: FAILURE")
assert notes == [], notes
# A lookup that fails waives nothing; --admin and --auto stay blocked; a status context is never waived.
blocked(waive([good, bill_gate], api_rc=1), "Review Gate: FAILURE")
assert "never bypass" in waive([good, bill_gate], cmd=f"{PIN} --admin {MARK}")
assert "never `--auto`" in waive([good, bill_gate], cmd=f"{PIN} --auto {MARK}")
blocked(waive([good, {"context": "ci/x", "state": "FAILURE"}]), "ci/x: FAILURE")
g.NOT_GREEN_ORG, g.NOT_GREEN_EXTRA_PRS = _real_org, _real_extra
# With the real org, the o/r test PR gets no waiver at all.
blocked(waive([good, bill_gate]), "Review Gate: FAILURE")

# ---- --admin (ask#463, Matt via comment 8018266995: "Option 1, allow --admin for those five PRs") ----
# 1.11.0 (Matt, comment 8019777559, read by Platform Ops and the Program Cop as the same scoped procedure for the
# remaining repos): --admin covers the same PRs as the waiver (ubicloud_pr), and the ruleset id is read live, not pinned.
g.NOT_GREEN_ORG, g.NOT_GREEN_EXTRA_PRS = "o", frozenset()
assert not hasattr(g, "ADMIN_RULESETS") and not hasattr(g, "NOT_GREEN_PRS")
ADMIN = f"{PIN} --admin\n{MARK}"  # one stand-alone merge call, the marker on its own comment line
OPEN_RULES = [{"type": "pull_request", "ruleset_id": ADMIN_RID}, {"type": "deletion", "ruleset_id": ADMIN_RID}]
def req_rule(*contexts, rid=ADMIN_RID):
    return {"type": "required_status_checks", "ruleset_id": rid,
            "parameters": {"required_status_checks": [{"context": c} for c in contexts]}}
def admin(rollup=None, notes=None, cmd=ADMIN, **kw):
    kw.setdefault("rules", OPEN_RULES)
    return waive(rollup or [good, bill_gate], notes, cmd=cmd, **kw)
def refused(m, *words):
    assert m and m.startswith("Blocked: never bypass required checks with --admin") and all(w in m for w in words), m
# Accept: marker, pinned live head, a billing-failed check waived, the pinned ruleset applies to staging, no classic
# protection, and the ruleset's bypass is open for pull requests. Both the waiver and the --admin use are logged.
notes = []
assert admin(notes=notes) is None
assert len(notes) == 2 and notes[0].startswith("WAIVED billing-failed check Review Gate") \
    and notes[1].startswith("ADMIN merge (--admin) of 5") and HEAD_SHA in notes[1] and "ask#463" in notes[1], notes
assert admin(cmd=f"{PIN} --admin {MARK}") is None  # the marker as a trailing comment is the same comment
assert admin(cmd=f"{PIN} --admin=true\n{MARK}") is None
# Without the marker, or at another sha, --admin is the old refusal.
assert waive([good, bill_gate], cmd=f"{PIN} --admin") == "Blocked: never bypass required checks with --admin; fix the red check or ask Matt."
refused(admin(cmd=f"{PIN} --admin\n# not-green-ok: ask#999 8013193245 8016600761 {HEAD_SHA}"))
blocked(admin(cmd=f"{PIN} --admin\n# not-green-ok: {g.NOT_GREEN_REASON} {other}"), "Review Gate: FAILURE")
# A marker with nothing to waive buys no --admin: an all-green PR merges the plain way.
refused(admin([good]), "billing-failed check was waived")
# The window must be open right now, read live: never, always, exempt, an unknown word, a failed or cut-short read.
for closed in ("never", "always", "exempt", "pull_requests", "", None):
    refused(admin(bypass=closed), f"ruleset {ADMIN_RID} is not open")
refused(admin(bypass=_gh_error(403, "Forbidden")), "not open")
refused(admin(bypass=_R(0, "")), "not open")
# The pinned ruleset must apply to the base branch, and classic protection (which --admin also skips) must be absent.
refused(admin(rules=[]), "exactly one ruleset")
refused(admin(rules=OPEN_RULES + [{"type": "deletion", "ruleset_id": 1}]), "exactly one ruleset")  # --admin skips it too
refused(admin(rules=[{"type": "pull_request", "ruleset_id": "777"}]), "exactly one ruleset")  # an id is an integer
for _bad_id in (True, 0, -5, 1.0, None, {"a": 1}, [1]):  # not a positive integer: a clean refusal, never a crash
    refused(admin(rules=[{"type": "pull_request", "ruleset_id": _bad_id}]), "exactly one ruleset")
# The one ruleset that applies is the one whose window is read (1.11.0: not a pinned id).
_calls = []
assert admin(rules=[{"type": "pull_request", "ruleset_id": 4242}], calls=_calls) is None
assert any(str(x).endswith("/rulesets/4242") for c in _calls for x in c), _calls
blocked(admin(rules=_gh_error(500, "boom")), "lookup unavailable under --admin")  # the required checks can't be read
# --admin skips the base branch's required checks, so the guard enforces them with no policy file: a required
# check missing from the rollup, or red, blocks; one that is present and green, or waived, does not.
blocked(admin(rules=OPEN_RULES + [req_rule("Missing Check")]), "required check Missing Check is MISSING")
blocked(admin(rules=OPEN_RULES + [req_rule("Review Gate", "Missing Check")]), "Missing Check is MISSING")
blocked(admin([good, bill_gate, real_red], rules=OPEN_RULES + [req_rule("Test & Build")], annotations={jid(bill_gate): BILL}),
        "Test & Build")
assert admin(rules=OPEN_RULES + [req_rule("Review Gate")]) is None  # required and waived (billing-failed)
assert admin(rules=OPEN_RULES + [req_rule(good["name"])]) is None  # required and green
blocked(admin(rules=OPEN_RULES + [req_rule("Missing Check", rid=1)], cmd=ADMIN), "Missing Check is MISSING")  # any ruleset's
# The same holds when the repo has a policy file (empty, or unreadable): --admin never relies on it alone, and a failed
# required-check read blocks even though the policy's own requirements are met (round 3 P1).
blocked(admin(rules=OPEN_RULES + [req_rule("Missing Check")], policy=EMPTY), "required check Missing Check is MISSING")
blocked(admin(rules=_gh_error(500, "boom"), policy=EMPTY), "lookup unavailable under --admin")
blocked(admin(policy=_gh_error(500, "boom")), "lookup unavailable under --admin")
assert admin(policy=EMPTY) is None
# No advisory exemption under --admin: a pinned advisory check (doctor) that is red blocks it, and a plain merge it does not.
_adv = dict(policy=EMPTY, annotations={jid(bill_gate): BILL})
blocked(admin([good, bill_gate, doctor_red], rules=OPEN_RULES + [req_rule("Review Gate")], **_adv), "doctor: FAILURE")
assert waive([good, bill_gate, doctor_red], rules=RULESET_GATE, **_adv) is None
# A lookup that fails once and then answers (admin_refusal re-reads rules/branches) still blocks: not_green sees the failure.
for _once in ("rules/branches/", "/protection"):
    _first = [True]
    _inner = _gh(rollup=[good, bill_gate], head_ref=BR, base="staging", rules=OPEN_RULES + [req_rule("Missing Check")],
                 annotations={jid(bill_gate): BILL}, policy=EMPTY)
    def _run_once(args, *a, _inner=_inner, _once=_once, **k):
        if args[:2] == ["gh", "api"] and _once in next(x for x in args if x.startswith("repos/")) and _first[0]:
            _first[0] = False
            return _gh_error(500, "boom")
        return _inner(args, *a, **k)
    g.subprocess.run = _run_once
    try:
        _m = g.check(ADMIN, "/r")
    finally:
        g.subprocess.run = _run
    blocked(_m, "lookup unavailable under --admin")
# Without --admin the same rules change nothing (a plain merge has GitHub enforce them).
assert waive([good, bill_gate], rules=OPEN_RULES + [req_rule("Missing Check")]) is None
refused(admin(classic={"url": "https://api.github.com/repos/o/r/branches/staging/protection"}), "classic branch protection")
refused(admin(classic=_gh_error(403, "Forbidden")), "classic branch protection")
refused(admin(classic=_gh_error(404, "Not Found")), "classic branch protection")  # only "Branch not protected" counts as none
# Only a ubicloud_pr gets --admin. Another head branch (the -v2 name included), another org and a base other than
# staging fall back to the not-green block, so --admin never reaches the window read.
blocked(admin(head_ref="feat"), "Review Gate: FAILURE")
blocked(admin(head_ref="ci/ubicloud-runners-v2"), "Review Gate: FAILURE")
blocked(admin(head_ref="ci/ubicloud-runners-x"), "Review Gate: FAILURE")
blocked(admin(base="main"), "Review Gate: FAILURE")  # unnamed main-based PR (the named-PR cases follow the waiver tests)
g.NOT_GREEN_MAIN_PRS = {("o/r", 5): HEAD_SHA}
assert admin(base="main") is None  # named at this head; admin_refusal still reads the live ruleset and classic protection
refused(admin(base="main", classic={"url": "https://api.github.com/repos/o/r/branches/main/protection"}), "classic branch protection")
refused(admin(base="main", rules=OPEN_RULES + [{"type": "pull_request", "ruleset_id": 778}]), "ruleset")  # main has more than one ruleset
g.NOT_GREEN_MAIN_PRS = {}
blocked(admin(head_repo="u/r"), "Review Gate: FAILURE")
g.NOT_GREEN_ORG = "other"
blocked(admin(), "Review Gate: FAILURE")
g.NOT_GREEN_ORG = "o"
# The named exception (nevar-plan #178 in production) gets --admin on its own PR number only.
g.NOT_GREEN_EXTRA_PRS = frozenset({("o/r", 5, "ci/ubicloud-runners-v2")})
assert admin(head_ref="ci/ubicloud-runners-v2") is None
refused(admin(head_ref="ci/ubicloud-runners-v2", bypass="never"), "not open")
g.NOT_GREEN_EXTRA_PRS = frozenset({("o/r", 6, "ci/ubicloud-runners-v2")})
blocked(admin(head_ref="ci/ubicloud-runners-v2"), "Review Gate: FAILURE")
g.NOT_GREEN_EXTRA_PRS = frozenset()
# --auto stays blocked, with the marker or without, and --admin never rides in a merge that is not the only command.
assert "never `--auto`" in admin(cmd=f"{PIN} --admin --auto\n{MARK}")
assert "run the merge on its own" in admin(cmd=f"echo hi && {PIN} --admin\n{MARK}")
# --disable-auto merges nothing and skips the lookups, so it never carries --admin (even with a well-formed marker).
refused(admin(cmd=f"{PIN} --admin --disable-auto\n{MARK}"))
refused(admin(cmd=f"{PIN} --admin --disable-auto=true\n{MARK}"))
# A lookup the time limit cuts short refuses too, whichever of the three it is: the required-check reads
# (rules/branches/, /protection) run inside not_green under --admin and stop it, the ruleset read stops --admin itself.
for _hit in ("rules/branches/", "/protection", "/rulesets/"):
    _inner = _gh(rollup=[good, bill_gate], head_ref=BR, base="staging", rules=OPEN_RULES,
                 annotations={jid(bill_gate): BILL})
    def _run_cut_admin(args, *a, _inner=_inner, _hit=_hit, **k):
        if args[:2] == ["gh", "api"] and _hit in next(x for x in args if x.startswith("repos/")):
            raise g.subprocess.TimeoutExpired(args, k.get("timeout", 15))
        return _inner(args, *a, **k)
    g.subprocess.run = _run_cut_admin
    try:
        _m = g.check(ADMIN, "/r")
    finally:
        g.subprocess.run = _run
    if _hit == "/rulesets/":
        refused(_m, "could not")
    else:
        blocked(_m, g.OUT_OF_TIME)
# The checks that --admin skips are still checked: a real red check blocks it as it blocks a plain merge.
blocked(admin([bill_gate, real_red], annotations={jid(bill_gate): BILL}), "Test & Build: FAILURE")
# Mock validation: against bodies recorded from the real API the guard reads the window as closed, and the same
# body with only the bypass word changed as open. The PR is a real-org one (nevar-app #69), so the real pattern runs.
_adm = REC["admin_window"]
def _replay_admin(args, *a, **k):
    path = next(x for x in args if x.startswith("repos/"))
    if path.endswith("/protection"):
        return _gh_error(404, "Branch not protected")
    return _jq(args, _adm["ruleset"] if "/rulesets/" in path else _adm["rules_branch"], 0)
_av = {"url": "https://github.com/bernierllc/nevar-app/pull/69", "number": 69, "headRefName": BR,
       "baseRefName": "staging", "headRefOid": HEAD_SHA, "headRepository": {"nameWithOwner": "bernierllc/nevar-app"}}
_ah = type("H", (), {"cwd": None, "deadline": 0})()
g.NOT_GREEN_ORG = _real_org
g.subprocess.run = _replay_admin
try:
    _ah.deadline = g.time.monotonic() + 15
    assert "is not open" in g.admin_refusal(_ah, _av, HEAD_SHA, [good]), "recorded closed window"
    _adm["ruleset"]["current_user_can_bypass"] = "pull_requests_only"
    _ah.deadline = g.time.monotonic() + 15
    assert g.admin_refusal(_ah, _av, HEAD_SHA, [good]) == ""
    _ah.deadline = g.time.monotonic() + 15
    assert "ask#463 waiver" in g.admin_refusal(_ah, dict(_av, headRefName="feat"), HEAD_SHA, [good])  # other branch
    assert "ask#463 waiver" in g.admin_refusal(_ah, dict(_av, baseRefName="main"), HEAD_SHA, [good])  # base main
    assert "ask#463 waiver" in g.admin_refusal(_ah, _av, HEAD_SHA, [])  # nothing was waived
finally:
    g.subprocess.run = _run
g.NOT_GREEN_ORG, g.NOT_GREEN_EXTRA_PRS = _real_org, _real_extra
# With the real org, the o/r test PR is waived nothing, so --admin never gets past the not-green block.
blocked(waive([good, bill_gate], cmd=ADMIN, rules=OPEN_RULES), "Review Gate: FAILURE")
# Expiry: the real date is 2026-12-31 (UTC), inclusive; after it the marker blocks the waiver and --admin, naming the owner.
D = g.datetime.date
assert _real_until == D(2026, 12, 31)
g.NOT_GREEN_UNTIL = _real_until
try:
    assert g.waiver_expired(D(2026, 12, 31)) is False and g.waiver_expired(D(2027, 1, 1)) is True
    g.NOT_GREEN_UNTIL = D(2000, 1, 1)
    for _cmd in (WAIVE, ADMIN):
        _m = waive([good, bill_gate], cmd=_cmd, rules=OPEN_RULES) if _cmd == ADMIN else waive([good, bill_gate], cmd=_cmd)
        assert _m and _m.startswith("Blocked:") and "expired after 2000-01-01" in _m and "AEC traffic cop" in _m, _m
    g.NOT_GREEN_MAIN_PRS = {("o/r", 5): HEAD_SHA}  # 1.11.2: a named main-based PR expires with the rest
    _m = waive([good, bill_gate], base="main")
    assert _m and _m.startswith("Blocked:") and "expired after 2000-01-01" in _m, _m
finally:
    g.NOT_GREEN_UNTIL = g.datetime.date.max
    g.NOT_GREEN_MAIN_PRS = {}
# the shipped table is full lowercase 40-hex shas keyed (repo, int PR number)
assert all(isinstance(k[1], int) and k[0].count("/") == 1 and len(v) == 40 and v == v.lower() and set(v) <= set("0123456789abcdef")
           for k, v in _real_main.items())

# ---- 1.11.1: the doctor-only waiver, a second path apart from ask#463 ----
# Matt: "Yes, doctor only (Recommended)" (Platform Ops thread, relayed by the Program Cop). One check, six PRs at their
# shas, no --admin, no --auto, nothing else red.
assert g.DOCTOR_WAIVER_REASON == "doctor-only"
assert (g.DOCTOR_CHECK, g.DOCTOR_WORKFLOW, g.DOCTOR_EVENT) == ("doctor", DOCTOR_PATH, "pull_request")
_real_doctor = g.DOCTOR_WAIVER_PRS
assert _real_doctor == {
    ("bernierllc/nevar-mail", 1430): "89fc888ebfdb1b1ef2f18a482312b086e3dc97c8",
    ("bernierllc/nevar-mail", 1379): "b67d082d17e947231b5e29c05113bb9853ddc59c",
    ("bernierllc/nevar-mail", 1382): "3d199af47b0d3bbcc99e75f3e304048d8cc6f573",
    ("bernierllc/nevar-api", 131): "96a5368269f3f80c66dd76abbfefa3a977369c3a",
    ("bernierllc/nevar-validator", 8): "de1ce851aa6c97147c3d5c5cbec1b530595c97c7",
    ("bernierllc/nevar.io", 410): "3dccebc07b9c802f701035d808b9e406c150402f"}
DM = f"# not-green-ok: doctor-only {HEAD_SHA}"
DCMD = f"{PIN} {DM}"
assert g.doctor_sha(DM) == HEAD_SHA and g.doctor_sha(f"{DM}\n{DM}") == HEAD_SHA
assert g.doctor_sha(f"{DM}\n# not-green-ok: doctor-only {other}") is None  # two shas: ambiguous
for _bad in [MARK, f"# not-green-ok: doctor {HEAD_SHA}", "# not-green-ok: doctor-only abc1234", "# not-green-ok: doctor-only",
             f"{DM} and more", f"echo '{DM}'", f"cat <<EOF\n{DM}\nEOF"]:
    assert g.doctor_sha(_bad) is None, _bad
assert g.waiver_sha(DM) is None and g.doctor_sha(MARK) is None  # the markers are distinct: neither unlocks the other
def dred(concl="FAILURE", wf="Review Gate Doctor"):
    return ck("doctor", concl, wf=wf)
def dwaive(rollup, notes=None, cmd=DCMD, **kw):
    """The doctor-only waiver on PR o/r#5 into staging; every red doctor job carries the billing annotation."""
    ann = {jid(e): BILL for e in rollup if e.get("name") == "doctor" and e.get("conclusion") == "FAILURE"}
    return waive(rollup, notes, cmd=cmd, bill=False, **{"annotations": ann, **kw})
g.DOCTOR_WAIVER_PRS = {("o/r", 5): HEAD_SHA}
# Accept: a billing-failed doctor on a listed PR at its pinned live head, every other check green. It is logged.
notes, _d = [], dred()
assert dwaive([good, _d], notes) is None
assert len(notes) == 1 and notes[0].startswith("WAIVED doctor check") and HEAD_SHA in notes[0] \
    and f"(run {rid(_d)}," in notes[0] and "doctor-only" in notes[0], notes
assert dwaive([good, gate, dred()], policy=EMPTY, rules=RULESET_GATE) is None  # another required check, green
assert dwaive([good, dred()], policy=TB_CI) is None  # a policy file that does not name doctor
# Refuse: the marker, the pin, the live head and the table's sha must all agree.
blocked(dwaive([good, dred()], cmd=PIN), "doctor: FAILURE")
blocked(dwaive([good, dred()], cmd=f"{PIN} # not-green-ok: doctor-only {other}"), "doctor: FAILURE")
blocked(dwaive([good, dred()], cmd=f"gh pr merge 5 --squash --match-head-commit {other} # not-green-ok: doctor-only {other}"),
        "doctor: FAILURE")  # marker and pin agree, the PR's live head is another sha
blocked(dwaive([good, dred()], cmd=f"gh pr merge 5 --squash --match-head-commit {other} {DM}"), "doctor: FAILURE")
blocked(dwaive([good, dred()], cmd=f"{PIN} --body '{DM}'"), "doctor: FAILURE")  # quoted text is not a comment
g.DOCTOR_WAIVER_PRS = {("o/r", 5): other}  # the table names another sha for this PR
blocked(dwaive([good, dred()]), "doctor: FAILURE")
g.DOCTOR_WAIVER_PRS = {("o/r", 6): HEAD_SHA}  # an unlisted PR
blocked(dwaive([good, dred()]), "doctor: FAILURE")
g.DOCTOR_WAIVER_PRS = {("other/r", 5): HEAD_SHA}  # an unlisted repo
blocked(dwaive([good, dred()]), "doctor: FAILURE")
g.DOCTOR_WAIVER_PRS = {("o/r", 5): HEAD_SHA}
blocked(dwaive([good, dred()], base="main"), "doctor: FAILURE")  # the six PRs go into staging
blocked(dwaive([good, dred()], head_repo="u/r"), "doctor: FAILURE")  # a fork's branch
blocked(dwaive([good, dred()], host="ghe.example.com"), "doctor: FAILURE")
# Refuse: any other red check blocks the whole merge (a billing-failed one too: that is the ask#463 path), and nothing is logged.
notes = []
blocked(dwaive([real_red, dred()], notes), "Test & Build: FAILURE")
assert notes == [], notes
_d2 = dred()
blocked(dwaive([good, bill_gate, _d2], annotations={jid(bill_gate): BILL, jid(_d2): BILL}), "Review Gate: FAILURE")
blocked(dwaive([good, {"context": "ci/x", "state": "FAILURE"}, dred()]), "ci/x: FAILURE")
# Refuse: a doctor that is not the billing refusal: steps ran, other, extra or missing annotation, another conclusion.
_x = dred()
blocked(dwaive([good, _x], steps={jid(_x): 2}), "doctor: FAILURE")
blocked(dwaive([good, _x], annotations={jid(_x): ["Process completed with exit code 1."]}), "doctor: FAILURE")
blocked(dwaive([good, _x], annotations={jid(_x): BILL + ["Process completed with exit code 1."]}), "doctor: FAILURE")
blocked(dwaive([good, _x], annotations={jid(_x): []}), "doctor: FAILURE")
for _c in ("CANCELLED", "TIMED_OUT", "ACTION_REQUIRED", "STARTUP_FAILURE"):
    _y = dred(_c)
    blocked(dwaive([good, _y], annotations={jid(_y): BILL}), f"doctor: {_c}")
_f = dred()
_f["_app"] = 4242  # same name and job URL, published by another app that holds checks:write
blocked(dwaive([good, _f], annotations={jid(_f): BILL}), "doctor: FAILURE")
_z = dred(wf="Notion Sync")  # a job named doctor from another workflow file
blocked(dwaive([good, _z], annotations={jid(_z): BILL}), "doctor: FAILURE")
_ev = dred()
blocked(dwaive([good, _ev], annotations={jid(_ev): BILL}, events={rid(_ev): "pull_request_target"}), "doctor: FAILURE")
blocked(dwaive([good, {"context": "doctor", "state": "FAILURE"}]), "doctor: FAILURE")  # a status context is never a job
# Refuse: a refused rerun never hides a real failure of the same job.
_w = dred()
blocked(dwaive([good, _w], extra_jobs={rid(_w): [{"id": 777, "name": "doctor", "conclusion": "failure", "steps": [{"name": "s"}]}]}),
        "doctor: FAILURE")
# Refuse: doctor is required by any source (policy file, ruleset, classic protection), or a lookup did not answer.
DOC_POLICY = {"schema": 1, "required": [{"name": "doctor", "workflow": DOCTOR_PATH, "event": "pull_request"}]}
blocked(dwaive([good, dred()], policy=DOC_POLICY), "doctor: FAILURE")
blocked(dwaive([good, dred()], rules=[req_rule("doctor")]), "doctor: FAILURE")
_cl = REC["classic_protection"]  # classic protection naming doctor as a required context
blocked(dwaive([good, dred()], protection=dict(_cl, contexts=["doctor"], checks=[dict(_cl["checks"][0], context="doctor")])), "doctor: FAILURE")
blocked(dwaive([good, dred()], policy=_gh_error(500, "boom")), "doctor: FAILURE")  # an unreadable policy fails closed
blocked(dwaive([good, dred()], policy="not json"), "doctor: FAILURE")
blocked(dwaive([good, dred()], api_rc=1), "doctor: FAILURE")
blocked(dwaive([good, dred()], rules=_gh_error(500, "boom")), "doctor: FAILURE")  # only the rules lookup failed
blocked(dwaive([good, dred()], protection=_gh_error(500, "boom")), "doctor: FAILURE")  # only classic protection failed
# Refuse: only the job named doctor is waived, even in the doctor workflow and with the billing signature.
_d3, _l3 = dred(), ck("lint", "FAILURE", wf="Review Gate Doctor")
blocked(dwaive([good, _d3, _l3], annotations={jid(_d3): BILL, jid(_l3): BILL}), "lint: FAILURE")
# doctor_applies on its own: the run-provenance check already refuses a fork's jobs, so pin each clause directly.
_v = {"url": "https://github.com/o/r/pull/5", "number": 5, "headRefOid": HEAD_SHA, "baseRefName": "staging",
      "headRepository": {"nameWithOwner": "o/r"}}
assert g.doctor_applies(_v, HEAD_SHA)
assert not g.doctor_applies(dict(_v, headRepository={"nameWithOwner": "u/r"}), HEAD_SHA)  # a fork's branch
assert not g.doctor_applies(dict(_v, headRepository=None), HEAD_SHA)
assert not g.doctor_applies(dict(_v, headRefOid=other), HEAD_SHA)  # the live head moved
assert not g.doctor_applies(dict(_v, baseRefName="main"), HEAD_SHA)
assert not g.doctor_applies(dict(_v, url="https://ghe.example.com/o/r/pull/5"), HEAD_SHA)
assert not g.doctor_applies(_v, None)
# Refuse: --admin (the doctor marker unlocks nothing there), both markers together, --auto, not stand-alone.
assert "never takes --admin" in dwaive([good, dred()], cmd=f"{PIN} --admin\n{DM}")
assert "never takes --admin" in dwaive([good, dred()], cmd=f"{PIN} --admin\n{DM}", rules=OPEN_RULES)
assert "never takes --admin" in dwaive([good, dred()], cmd=f"{PIN} --admin\n{DM}\n{MARK}", rules=OPEN_RULES)
assert "never takes --admin" in dwaive([good, dred()], cmd=f"{PIN}\n{DM}\n{MARK}")
assert "never `--auto`" in dwaive([good, dred()], cmd=f"{PIN} --auto {DM}")
assert "never bypass" in dwaive([good, dred()], cmd=f"{PIN} --admin")  # no marker: --admin is blocked as before
assert "run the merge on its own" in dwaive([good, dred()], cmd=f"{PIN} --body-file - <<EOF\n{DM}\nEOF")
# Refuse: after expiry the marker blocks, naming the owner.
try:
    g.NOT_GREEN_UNTIL = D(2000, 1, 1)
    _m = dwaive([good, dred()])
    assert _m and _m.startswith("Blocked:") and "expired after 2000-01-01" in _m and "doctor-only" in _m, _m
finally:
    g.NOT_GREEN_UNTIL = g.datetime.date.max
g.DOCTOR_WAIVER_PRS = _real_doctor
blocked(dwaive([good, dred()]), "doctor: FAILURE")  # with the real table, the o/r test PR gets no waiver
print("ok")
