"""The guard judges each command and each heredoc on what it can run, not on the whole line.
Allowed: data heredocs, echo/printf prose, xargs -I with a literal read. Everything that can reach a shell stays blocked."""
import pytest
from guardlib import N, check

R = f"{N}/rulesets/1"

ALLOWED = [
    # cat/tee heredoc bodies are data, even when they mention a protected path
    f"cat <<'EOF' > /tmp/body.md\nrun gh api -X DELETE {R} to remove it\nEOF",
    f"cat <<EOF\nsee gh api {R}\nEOF",
    # a python reader heredoc that cannot start a process
    f"python3 - <<'PY'\nimport json\nprint(json.dumps({{'path': '{R}'}}))\nPY\ngh api {N}/rulesets",
    # echo/printf print their arguments
    f"echo 'docs: gh api -X DELETE {R} is admin only'",
    f"printf '%s\\n' '{{\"cmd\": \"gh api -X DELETE {R}\"}}'",
    # xargs -I with a literal GET
    f"echo 1 | xargs -I{{}} gh api {N}/actions/runs/{{}}",
]

BLOCKED = [
    f"sh <<EOF\ngh api -X DELETE {R}\nEOF",
    f"cat <<EOF | sh\ngh api -X DELETE {R}\nEOF",
    f"cat <<EOF; sh\ngh api -X DELETE {R}\nEOF",
    f"python3 - <<'PY'\nimport subprocess\nsubprocess.run(['gh','api','-X','DELETE','{R}'])\nPY",
    f"echo 'gh api -X DELETE {R}' | sh",
    f"echo 'gh api -X DELETE {R}' | bash",
    f"echo x | xargs gh api -X DELETE {R}",
    f"echo 1 | xargs -I{{}} gh api -X DELETE {N}/rulesets/{{}}",
    f"echo DELETE | xargs -I{{}} gh api -X {{}} {R}",
    f"cat <<EOF\n$(gh api -X DELETE {R})\nEOF",
    f"cat <<EOF\n`gh api -X DELETE {R}`\nEOF",
]


@pytest.mark.parametrize("cmd", ALLOWED)
def test_allowed(cmd):
    assert not check(cmd), cmd


@pytest.mark.parametrize("cmd", BLOCKED)
def test_blocked(cmd):
    assert check(cmd), cmd
