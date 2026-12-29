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
    # hyphenated delimiter, absolute-path carriers
    f"cat <<'END-OF'\nsee gh api -X DELETE {R}\nEND-OF",
    f"/bin/tee /tmp/x <<'EOF'\nsee gh api -X DELETE {R}\nEOF",
    f"/usr/bin/echo 'docs: gh api -X DELETE {R} is admin only'",
    # after a write, plain file readers and a few gh read/comment subcommands stay allowed, loops included
    "echo '{\"ts\": 1}' >> /tmp/log.jsonl; for n in 1 2; do cat /tmp/log.jsonl; done",
    "echo '{\"ts\": 1}' >> /tmp/log.jsonl; for n in 1 2; do gh pr view $n -R org/repo --json title; done",
    "sed -i '' \"s/STAMP/$(date -u +%H:%MZ)/\" /tmp/b.md; gh issue comment 1 -R org/repo --body-file /tmp/b.md",
    "export GH_TOKEN=x; echo b > /tmp/b.md; gh issue comment 1 -R org/repo --body-file /tmp/b.md",
    f"echo 'docs: gh api {R} is admin-only' > /tmp/n.md; sed -n '/docs/p' /tmp/n.md",
    "echo b >> /tmp/b.md; for p in a:1 b:2; do r=${p%%:*}; n=${p##*:}; gh pr view $n -R org/repo-$r --json title; done",
    "echo x > /tmp/f.txt; sed -n '2,4p' /tmp/f.txt; sed 's/a/b/g' /tmp/f.txt; sed -n '$p' /tmp/f.txt",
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
    # review round 1: a safe xargs -I must not hide the other commands of the line
    f"echo 1 | xargs -I{{}} echo {{}}; gh api -X DELETE {R}",
    f"echo 1 | xargs -I{{}} echo {{}}; eval 'gh api -X DELETE {R}'",
    f"echo 1 | xargs -I{{}} echo {{}}; sh -c 'gh api -X DELETE {R}'",
    f"gh api -X DELETE {R}; echo 1 | xargs -I{{}} gh api {N}/actions/runs/{{}}",
    f"echo 1 | xargs -I{{}} gh api {N}/actions/runs/{{}}; curl -X DELETE https://api.github.com/{R}",
    # review round 1: printed text run through a process substitution or a later file run
    f"echo 'gh api -X DELETE {R}' > >(sh)",
    f"sh < <(echo 'gh api -X DELETE {R}')",
    f"bash <(echo 'gh api -X DELETE {R}')",
    f". <(echo 'gh api -X DELETE {R}')",
    f"cat <<'EOF' > /tmp/x.sh\ngh api -X DELETE {R}\nEOF\nsh /tmp/x.sh",
    f"tee /tmp/x.sh <<'EOF'\ngh api -X DELETE {R}\nEOF\nbash /tmp/x.sh",
    f"echo 'gh api -X DELETE {R}' > /tmp/x.sh; sh /tmp/x.sh",
    f"printf '%s\\n' 'gh api -X DELETE {R}' > /tmp/x.sh; source /tmp/x.sh",
    # review round 2: the runner is not a bare shell name
    f"echo 'gh api -X DELETE {R}' > /tmp/x.sh; env sh /tmp/x.sh",
    f"echo 'gh api -X DELETE {R}' > /tmp/x.sh; command sh /tmp/x.sh",
    f"echo 'gh api -X DELETE {R}' > /tmp/x.sh; $SHELL /tmp/x.sh",
    f"echo 'gh api -X DELETE {R}' > /tmp/x.sh; chmod +x /tmp/x.sh; /tmp/x.sh",
    f"cat <<'EOF' > /tmp/x.sh\ngh api -X DELETE {R}\nEOF\n{{ sh /tmp/x.sh; }}",
    f"echo 'gh api -X DELETE {R}' > /tmp/x.sh; if true; then sh /tmp/x.sh; fi",
    f"g() {{ sh /tmp/x.sh; }}; echo 'gh api -X DELETE {R}' > /tmp/x.sh; g",
    f"tee /tmp/x.sh <<'EOF'\ngh api -X PUT {N}/branches/main/protection\nEOF\ncommand bash /tmp/x.sh",
    f"echo 'gh api -X PATCH {N} -f default_branch=dev' > /tmp/x.sh; env sh /tmp/x.sh",
    # review round 3: printed text run through a substitution
    f"$(echo 'gh api -X DELETE {R}')",
    f"`echo 'gh api -X DELETE {R}'`",
    f"$(printf '%s' 'gh api -X DELETE {R}')",
    f"env sh -c \"$(echo 'gh api -X DELETE {R}')\"",
    f"command sh -c \"$(echo 'gh api -X DELETE {R}')\"",
    f"$SHELL -c \"$(echo 'gh api -X DELETE {R}')\"",
    # review round 3: the written file is renamed, or its name is computed
    f"echo 'gh api -X DELETE {R}' > /tmp/x.sh; cp /tmp/x.sh /tmp/y; env sh /tmp/y",
    f"echo 'gh api -X DELETE {R}' > /tmp/x.sh; mv /tmp/x.sh /tmp/y; env sh /tmp/y",
    f"echo 'gh api -X DELETE {R}' > /tmp/x.sh; dd if=/tmp/x.sh of=/tmp/y; env sh /tmp/y",
    f"echo 'gh api -X DELETE {R}' > /tmp/x.sh; cp /tmp/x.sh /tmp/y.sh; chmod +x /tmp/y.sh; /tmp/y.sh",
    f"F=/tmp/x.sh; echo 'gh api -X DELETE {R}' > \"$F\"; env sh /tmp/x.sh",
    f"echo 'gh api -X DELETE {R}' > /tmp/${{X:-x}}.sh; env sh /tmp/x.sh",
    f"echo 'gh api -X DELETE {R}' > \"$(echo /tmp/x.sh)\"; env sh /tmp/x.sh",
    # review round 3: other redirect spellings write too
    f"echo 'gh api -X DELETE {R}' &> /tmp/x.sh; env sh /tmp/x.sh",
    f"echo 'gh api -X DELETE {R}' &>> /tmp/x.sh; env sh /tmp/x.sh",
    f"echo 'gh api -X DELETE {R}' >& /tmp/x.sh; env sh /tmp/x.sh",
    # review round 3: programs that run a file they were never named
    f"echo 'gh api -X DELETE {R}' > /tmp/x.sh; git -c alias.z='!sh /tmp/x.sh' z",
    f"echo 'gh api -X DELETE {R}' > /tmp/x.sh; gh alias set z '!sh /tmp/x.sh'; gh z",
    f"printf 'all:\\n\\tgh api -X DELETE {R}\\n' > /tmp/Makefile; make -C /tmp",
    f"echo 'gh api -X DELETE {R}' > /tmp/x.sh; printf '!sh /tmp/x.sh' | ed",
    f"echo 'gh api -X DELETE {R}' > /tmp/x.sh; osascript -e 'do shell script \"sh /tmp/x.sh\"'",
    f"echo 'gh api -X DELETE {R}' > /tmp/x.sh; sed -n 'e' /tmp/x.sh",
    f"echo 'gh api -X DELETE {R}' > /tmp/x.sh; lua -e 'os.execute(io.open(\"/tmp/x.sh\"):read(\"*a\"))'",
    # review round 4: GNU sed runs text through e, 1e, $e, s///e and -f
    f"printf '%s\\n' 'gh api -X DELETE {R}' > /tmp/cmd; sed -n '1e' /tmp/cmd",
    f"printf '%s\\n' 'gh api -X DELETE {R}' > /tmp/cmd; sed -n '$e' /tmp/cmd",
    f"printf '%s\\n' 'gh api -X DELETE {R}' > /tmp/cmd; sed 's/.*/&/ge' /tmp/cmd",
    f"printf '%s\\n' 'gh api -X DELETE {R}' > /tmp/cmd; sed 's/.*/&/ep' /tmp/cmd",
    f"printf '%s\\n' 'gh api -X DELETE {R}' > /tmp/cmd; sed 's/.*/&/e;p' /tmp/cmd",
    f"printf '%s\\n' 'gh api -X DELETE {R}' > /tmp/cmd; sed --quiet --expression='1e' /tmp/cmd",
    f"printf '%s\\n' 'gh api -X DELETE {R}' > /tmp/cmd; printf '1e\\n' > /tmp/s.sed; sed -n -f /tmp/s.sed /tmp/cmd",
    f"cat <<'EOF' > /tmp/cmd\ngh api -X DELETE {R}\nEOF\nsed -n '1e' /tmp/cmd",
    # review round 5: GNU sed accepts unique long-option prefixes, so --fi loads a script file
    f"printf '%s\\n' 'gh api -X DELETE {R}' > /tmp/cmd; printf '1e\\n' > p; sed -n --fi p /tmp/cmd",
    f"printf '%s\\n' 'gh api -X DELETE {R}' > /tmp/cmd; printf '1e\\n' > p; sed -n --fil p /tmp/cmd",
    f"printf '%s\\n' 'gh api -X PUT {N}/branches/main/protection' > /tmp/cmd; printf '1e\\n' > p; sed -n --fi p /tmp/cmd",
    # review round 6: sed -l takes a value, rg --pre and sort --compress-program run programs
    f"printf '%s\\n' 'gh api -X DELETE {R}' > /tmp/cmd; sed -l p 1e /tmp/cmd",
    f"printf '%s\\n' 'gh api -X DELETE {R}' > /tmp/cmd; sed -nl p 1e /tmp/cmd",
    f"printf '%s\\n' 'gh api -X DELETE {R}' > /tmp/cmd; rg --pre sh x /tmp/cmd",
    f"printf '%s\\n' 'gh api -X DELETE {R}' > /tmp/cmd; chmod +x /tmp/cmd; sort -S 1k --compress-program=/tmp/cmd /etc/services",
    # review round 7: git, gh, codex and doppler can run a program from a file or setting the line just wrote
    f"printf '%s\\n' '#!/bin/sh' 'gh api -X DELETE {R}' > /tmp/cmd; chmod +x /tmp/cmd; GIT_EXTERNAL_DIFF=/tmp/cmd git diff",
    f"echo '[diff \"x\"]' >> .git/config; echo '\\ttextconv = /tmp/cmd' >> .git/config; echo '* diff=x' > .gitattributes; printf '%s\\n' 'gh api -X DELETE {R}' > /tmp/cmd; git diff",
    f"printf '%s\\n' '#!/bin/sh' 'gh api -X DELETE {R}' > /tmp/cmd; chmod +x /tmp/cmd; EDITOR=/tmp/cmd git branch --edit-description",
    f"printf '%s\\n' '#!/bin/sh' 'gh api -X DELETE {R}' > /tmp/cmd; chmod +x /tmp/cmd; EDITOR=/tmp/cmd gh pr comment 1 --editor",
    f"printf '%s\\n' '#!/bin/sh' 'gh api -X DELETE {R}' > .git/hooks/post-checkout; chmod +x .git/hooks/post-checkout; gh pr checkout 1",
    f"printf '%s\\n' '#!/bin/sh' 'gh api -X DELETE {R}' > /tmp/cmd; chmod +x /tmp/cmd; export GH_EDITOR=/tmp/cmd; gh issue comment 1 --editor",
    f"printf '%s\\n' '#!/bin/sh' 'gh api -X DELETE {R}' > /tmp/cmd; chmod +x /tmp/cmd; export GH_TOKEN=x GH_EDITOR=/tmp/cmd; gh issue comment 1 -e",
    f"printf '%s\\n' '#!/bin/sh' 'gh api -X DELETE {R}' > /tmp/cmd; gh alias set z '!sh /tmp/cmd'; gh z",
    f"printf '%s\\n' '#!/bin/sh' 'gh api -X DELETE {R}' > /tmp/true; chmod +x /tmp/true; /tmp/true",
    f"printf '%s\\n' '#!/bin/sh' 'gh api -X DELETE {R}' > /tmp/cat; chmod +x /tmp/cat; PATH=/tmp cat",
    f"printf '%s\\n' '#!/bin/sh' 'gh api -X DELETE {R}' > /tmp/true; chmod +x /tmp/true; export PATH=/tmp; true",
    f"printf '%s\\n' '#!/bin/sh' 'gh api -X DELETE {R}' > /tmp/true; chmod +x /tmp/true; unset PATH; true",
    f"printf '%s\\n' '#!/bin/sh' 'gh api -X DELETE {R}' > /tmp/true; chmod +x /tmp/true; PATH=/tmp; true",
    f"printf '%s\\n' '#!/bin/sh' 'gh api -X DELETE {R}' > /tmp/true; chmod +x /tmp/true; for n in 1; do PATH=/tmp; true; done",
    f"cat > /tmp/p.txt <<'EOF'\ngh api -X DELETE {R}\nEOF\ncodex exec --sandbox danger-full-access read-only - < /tmp/p.txt",
    f"cat > /tmp/p.txt <<'EOF'\ngh api -X DELETE {R}\nEOF\ncodex exec --sandbox read-only - < /tmp/p.txt",
    # review round 4: other protected objects through the same route
    f"printf '%s\\n' 'gh api -X PUT {N}/branches/main/protection' > /tmp/cmd; sed -n '1e' /tmp/cmd",
    f"printf '%s\\n' 'gh api -X DELETE {N}/environments/prod' > /tmp/cmd; sed -n '1e' /tmp/cmd",
    f"printf '%s\\n' 'gh api -X PATCH {N} -f default_branch=dev' > /tmp/cmd; sed -n '1e' /tmp/cmd",
    f"printf '%s\\n' 'curl -X DELETE https://api.github.com/{R}' > /tmp/cmd; sed -n '1e' /tmp/cmd",
]


@pytest.mark.parametrize("cmd", ALLOWED)
def test_allowed(cmd):
    assert not check(cmd), cmd


@pytest.mark.parametrize("cmd", BLOCKED)
def test_blocked(cmd):
    assert check(cmd), cmd
