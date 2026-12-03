"""No self-approval: text the agent writes into its own command never unblocks it.

The former override forms (`destructive-ok: <reason>` and `destructive-ok: approved <timestamp> <reason>`)
and every way of smuggling the marker in (comment, heredoc, quoted argument, substitution, a sibling
command) still block. `data-ok:` clears only the worktree-data check (test_rule_git_worktree_data.py).
"""
import datetime

import pytest
from guardlib import G, SCRAPINGBEE, WT

NOW = datetime.datetime.now().astimezone()
STAMP = NOW.isoformat(timespec="seconds")
RW = "railway variables --set X=1 --environment production"

MUST_BLOCK = [
    # the former approval gate's cases, every one now blocked
    f"{RW} # destructive-ok: because",
    f"{RW} # destructive-ok: approved {STAMP} because",
    f"{RW} # destructive-ok: approved {(NOW - datetime.timedelta(hours=3)).isoformat(timespec='seconds')} because",
    f"{RW} # destructive-ok: approved {STAMP}",
    f"{RW} # destructive-ok: approved {(NOW + datetime.timedelta(hours=1)).isoformat(timespec='seconds')} because",
    f"{RW} # destructive-ok: approved {NOW.astimezone(datetime.timezone.utc):%Y-%m-%dT%H:%M:%SZ} because",
    f"{RW} # destructive-ok: approved garbage because",
    "supabase db push --linked # destructive-ok: because",
    f"supabase db push --linked # destructive-ok: approved {STAMP} because",
    f"railway up # destructive-ok: approved {STAMP} because",
    "git reset --hard # destructive-ok: because",
    "git push -f # destructive-ok: because",
    SCRAPINGBEE.replace("curl -s", "curl -s -X POST"),
    # the marker smuggled in other ways
    "git reset --hard  # destructive-ok: user asked",
    "git branch -D x # destructive-ok: asked",
    "git branch -D x <<EOF\ndestructive-ok: x\nEOF",
    "git branch -D x $(echo destructive-ok: x)",
    "git branch -D x 'destructive-ok: x'",
    "echo 'destructive-ok: x'\ngit branch -D x",
    "git branch -D x && echo destructive-ok: x",
    # data-ok waives only the worktree-data check
    "git branch -D x # data-ok: disposable",
    "git push -f # data-ok: x",
]


@pytest.mark.parametrize("cmd", MUST_BLOCK)
def test_marker_never_unblocks(cmd):
    assert G.decide(cmd, WT)[0] == 2


def test_readonly_probe_still_allowed():
    # the read-only railway-run probe needs no marker at all
    assert G.decide(SCRAPINGBEE, WT)[0] == 0


@pytest.mark.parametrize("cmd", ["git branch -D x", f"{RW}", "git reset --hard # destructive-ok: asked"])
def test_message_names_the_user_command_and_no_marker(cmd):
    code, msg, logs = G.decide(cmd, WT)
    assert code == 2
    assert f"`! {cmd}`" in msg
    assert "destructive-ok" not in msg.replace(cmd, "")
    assert logs == []
