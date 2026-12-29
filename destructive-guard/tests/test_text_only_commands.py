"""A command that never invokes the Railway CLI must not be refused as "can run railway and is not plain".

Each ALLOWED row is a command an agent really ran and the guard refused, rewritten with placeholder names. The word
"railway" appears in them only as plain text (a file name, a commit message, an issue comment, a heredoc body), or
not at all while the shell syntax (`$`, braces, heredocs, loops, quoted jq filters) made the command hard to parse.
BLOCKED rows keep the real Railway invocations that the same syntax could hide.
"""
import pytest
from guardlib import G, WT

ALLOWED = [
    # a commit message that mentions the CLI by name
    'git commit -m "fix(deploy): stop the railway wrapper exiting 0 on a missing script"',
    "git commit -F /tmp/msg.txt",
    # an issue comment whose body mentions the CLI
    'gh issue comment 12 -R acme-org/acme-chat --body "variables set on the railway staging service, no redeploy"',
    # read-only gh in a loop with jq filters, braces and $ variables
    "for id in 1 2 3; do gh api repos/acme-org/acme-chat/rulesets/$id --jq '{id: .id, name: .name}'; done",
    "gh pr list -R acme-org/acme-chat --json number,title --jq '.[] | \"\\(.number) \\(.title)\"'",
    # token read from a secret manager, then gh issue comment and edit
    "export GH_TOKEN=\"$(doppler secrets get GH_TOKEN --plain -p my-project -c prd | tr -d '\\n')\"; "
    "gh issue comment 5 -R acme-org/acme-chat --body-file c5.md && gh issue edit 5 -R acme-org/acme-chat --add-label ready",
    # railway only as a file name
    "cd ~/projects/my-app && git show origin/staging:docs/railway.md | sed -n 45,70p",
    "cd ~/projects/my-app && head -c 1500 build.log; echo; grep -m5 -iE 'bucket|region' build.log | cut -c1-250; ls assets | head -3",
    # heredoc writing a file, then node runs it
    "cd ~/projects/my-app && P=$(mktemp -d)/probe.mjs && cat > $P <<'EOF'\nconsole.log('x'.repeat(3));\nEOF\n"
    "test -s $P && node $P",
    # python3 -I heredoc editing a plan file
    "python3 -I - <<'PYEOF'\nimport re\np='plans/x.md'\ns=open(p).read()\nopen(p,'w').write(s.replace('a','b'))\nPYEOF",
    # awk plus grep with an escaped regex
    "awk 'NR>=215 && NR<=600' app/app.php | grep -vE '^\\s*(//|/\\*|\\*|\\{|\\}|$)'",
    # a temp dir, a shared clone and a python heredoc editing fixture JSON
    "set -e; T=$(mktemp -d); cd $T; git clone -q --shared ~/projects/my-app app; cd app; F=docs/fixtures\n"
    "python3 - <<'EOF'\nimport json\no=json.load(open('docs/fixtures/a.json')); json.dump(o,open('docs/fixtures/a.json','w'))\nEOF",
]
BLOCKED = [
    "railway up",
    "railway redeploy -e production",
    "for s in api web; do railway up --service $s --environment production; done",
    "S=api; railway up --service $S -e production",
    "bash -c 'railway up --environment production'",
    "railway variables --set A=1 --environment production",
    "echo $(railway up --environment production)",
    "for s in api web; do railway up --service $s -e production; done",
]


@pytest.mark.parametrize("cmd", ALLOWED)
def test_text_only_command_is_allowed(cmd):
    assert G.check(cmd, WT) is None


@pytest.mark.parametrize("cmd", BLOCKED)
def test_real_railway_invocation_stays_blocked(cmd):
    result = G.check(cmd, WT)
    assert result and "railway" in str(result).lower()
