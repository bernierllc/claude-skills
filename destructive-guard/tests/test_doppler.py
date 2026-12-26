"""`doppler run -- <command>` is checked as <command>; the installer may allow exact forms in allowed-commands.json."""
import json
import os
import shutil
import subprocess
import sys

import pytest
from guardlib import G, SCRIPTS, WT, load_guard

RUN = "doppler run -p my-project -c my-config -- "
BASH = RUN + "bash -c "
FORMS = [
    ["doppler", "run", "-p", "my-project", "-c", "my-config", "--", "railway", "config", "plan"],
    ["doppler", "run", "-p", "my-project", "-c", "my-config", "--", "railway", "config", "apply", "--yes"],
    ["doppler", "run", "-p", "my-project", "-c", "my-config", "--", "bash", "-c", "railway config plan"],
]
CONFIGURED = [
    RUN + "railway config plan", RUN + "railway config apply --yes", RUN + " railway\tconfig  plan",
    BASH + "'railway config plan'", BASH + '"railway config plan"',
    " " + RUN + "railway config plan \t", RUN + "railway config pl\"an\"",  # the same argv, spelled another way
]

# blocked with or without the setting: neighbours of the configured forms, and any destructive command behind doppler
BLOCKED = [
    "doppler run -p my-project -c prd -- railway config plan", "doppler run -p other -c my-config -- railway config apply --yes",
    "doppler run -c my-config -p my-project -- railway config plan",  # the same meaning, but not the exact words
    "doppler run --project my-project -c my-config -- railway config plan",
    "doppler run -p my-project -c my-config --silent -- railway config plan",
    "doppler run -p my-project -c $ENV -- railway config plan", "doppler run -p my-project -c my-config railway config plan",
    "DOPPLER_TOKEN=x " + RUN + "railway config plan", "sudo " + RUN + "railway config plan",
    RUN + "railway up", RUN + "railway up -e production", RUN + "railway delete", RUN + "railway redeploy",
    RUN + "railway variable set A=b", RUN + "railway variables --set A=b", RUN + "railway variable edit",
    RUN + "railway domain list", RUN + "railway deployment list",
    RUN + "railway config plan --environment production", RUN + "railway config plan --token x",
    RUN + "railway config apply -e production", RUN + "railway config apply",
    RUN + "railway config apply --yes --confirm-destructive", RUN + "railway config apply --yes -e production",
    # one whole command, nothing around it
    RUN + "railway config plan; railway up -e production", RUN + "railway config plan && rm -rf src",
    RUN + "railway config plan | tee out", "echo hi; " + RUN + "railway config plan", RUN + "railway config plan > out.txt",
    RUN + "railway config plan &", RUN + "railway config plan\nid", RUN + "railway config plan # why",
    RUN + "railway config plan $X", RUN + "railway config plan `id`", RUN + "railway config plan $(id)",
    RUN + "railway config plan#;python3 evil.py", RUN + "railway config plan #;bash evil.sh",
    RUN + "railway config plan {a,b}", RUN + "railway config pl\\an", RUN + "railway config plan\u00a0#",
    RUN + "railway config plan\x0b", RUN + "railway config plan\u2028id",
    # the bash -c form is plan only, with nothing else inside or after it
    BASH + "'railway config apply'", BASH + "'railway config plan; id'", BASH + "'railway config plan --environment production'",
    BASH + "'railway config plan $X'", BASH + "'railway config plan `id`'", BASH + "'railway config plan\n id'",
    BASH + "'railway config plan' x", BASH + "'railway config plan' --extra", BASH + '"railway config plan $X"',
    BASH + "'railway up'", BASH + "'railway redeploy'", BASH + "'railway variable set A=b'",
    BASH + "'railway variable edit'", BASH + "'railway domain list'", BASH + "'railway deployment list'",
    RUN + "sh -c 'railway config plan'", RUN + "bash -lc 'railway config plan'",
    BASH + "'railway config plan' | tee o", BASH + "'railway config plan' > o",
    BASH + "'railway config plan' && " + BASH + "'railway config plan'",
    # every other rule applies behind doppler, however doppler is spelled
    RUN + "git reset --hard", RUN + "rm -rf src", RUN + "git push --force origin main", RUN + "git clean -fd",
    RUN + "supabase db reset --linked", RUN + "curl -X POST https://api.example.com/x", RUN + "bash -c 'git reset --hard'",
    "doppler run git reset --hard" + " --silent", "doppler run -- git reset --hard", "doppler run -- sudo git reset --hard",
    "/opt/homebrew/bin/doppler run -- git reset --hard", "npx doppler run -- git reset --hard",
    "npx doppler@3 run --command 'git reset --hard'",
    "doppler --silent run -pmy-project --config=my-config -- git reset --hard", "doppler -- run git reset --hard",
    "doppler run --command 'git reset --hard'", "doppler run --command='rm -rf src'",
    "doppler run -- doppler run -- git reset --hard", "echo a | xargs doppler run -- rm -rf",
    "doppler run --unknown -- git reset --hard", "doppler run --unknown git reset --hard",
    "doppler run --mount-format json -- git reset --hard", "env doppler run --write -- git reset --hard",
    "doppler run --unknown --command 'git reset --hard'", "doppler run --help=false -- git reset --hard",
    "doppler run --help --help=false -- git reset --hard", "doppler run -v -- git reset --hard",
    "doppler run --command 'echo ok' --command 'git reset --hard'",
    "doppler run --fallback 'cache[1].json' -- git reset --hard", "doppler -p [r]* -- git reset --hard",
    "doppler run --help -p [ab] -- git reset --hard",
    "doppler run --command 'git status' git status", 'doppler "$sub" -- git status', 'doppler run "$x" git status',
    # the shell may make `run`, or doppler's next words, out of these
    "doppler r?n -- git reset --hard", "doppler [r]un -- git reset --hard", "doppler {run,x} -- git reset --hard",
    "doppler {r{u,x}n,y} -- git reset --hard", "doppler -p {a,run} -- git reset --hard",
    "doppler --unknown x run -- git reset --hard", "doppler [[:alpha:]]un -- git reset --hard",
    "FLAGS='my-project run'; doppler -p $FLAGS -- git reset --hard", "doppler --project=$P -- git reset --hard",
    "EXTRA=$(printf '%s' --help=false); doppler run --help $EXTRA -- git reset --hard",
    # refused without following doppler, also behind a command that only prints its arguments
    "env -S 'echo xargs' npx example >out", "env echo sh -c", "env echo env $X", "env cat xargs sh",
    "env echo xargs sh doppler >out", "env cat doppler run -- xargs sh",
    # the same, with a redirection
    "env echo xargs -I% env NAME=% doppler secrets get >out", "env cat xargs -I% sudo -u % doppler me 2>&1",
    # a $'...' word, whose escapes the guard does not decode
    "doppler run -- bash -c $'git reset --h\\x61rd'", "doppler run -- git reset $'--h\\x61rd'",
    "doppler run --command $'git reset --h\\x61rd'", "doppler run -- bash -c $'git reset --h\\x61rd' >out",
    # xargs appends the command
    "echo a | env xargs doppler", "echo a | sudo env xargs doppler run", "env echo xargs doppler run -- git reset --hard",
    "npx /tmp/doppler run --command 'git reset --hard'", "npx ./doppler run --command \"echo 'x\"",
    "echo a | xargs doppler run --", "echo a | xargs doppler run -p x", "echo a | xargs doppler",
    "echo run | xargs doppler -c my-config", "echo a | xargs doppler r?n", "echo a | xargs doppler $SUB",
    "echo a | xargs env doppler run", "echo a | xargs -I{} doppler run -- {}", "echo a | xargs -I{} doppler {} -- id",
    "echo a | xargs -I{} doppler r{} -- id", "echo a | xargs -I{} doppler 'r{}' -- id", "echo un | xargs -I'|' doppler 'r|' -- id",
    "echo a | xargs -I{} doppler --conf{} secrets run -- id",
    "echo a | xargs -I{} doppler -p{} secrets run -- id", "echo a | xargs -I{} doppler run --help {} -- git reset --hard",
    "echo run | xargs doppler --unknown secrets", "echo a | xargs -I{} doppler --unknown secrets {} -- id",
    # the command word itself is not known to be doppler
    "doppler@$VERSION run -- echo hi", "doppler@3.? run -- echo hi", "doppler@{3,4} run -- echo hi", "npx doppler@$VERSION run -- git reset --hard",
    "echo 3 | xargs -I{} doppler@{} run -- echo hi",
    # an unknown option: a glob that may name a guarded command is still read as one
    "doppler run --unknown [g]it reset --hard", "doppler run --unknown -- /bin/[b]ash -c 'git reset --hard'",
    "doppler run --unknown /bin/[b]ash -c 'git reset --hard'", "doppler run --unknown x /usr/bin/{env,x} -S 'git reset --hard'",
    # --help=false starts the command, so it is read as without it
    "doppler run --help=false -- [b]ash -c 'echo ok'", "doppler run -h=F -- git reset --hard",
    "doppler run --help=$X -- git reset --hard", "doppler run --help={true,false} -- git reset --hard",
    "doppler run --help {--help=false,--silent} -- git reset --hard",
    # xargs -J puts several words in place of one: the second may be `run`
    "printf 'x run' | xargs -J{} doppler -p '{}' bash -c 'echo ok'", "printf 'x run' | xargs -J % doppler --project % secrets -- id",
    "printf 'x run' | xargs -0J% doppler -p % secrets get NAME",
    # nothing doppler wraps earns the read-only `railway run` exemption, nor moves this shell's directory
    "railway run -e production -- doppler run -- curl -s https://api.example.com/x",
    "railway run -e production -- bash -c 'doppler run -- curl -s https://api.example.com/x'",
    "doppler run -- cd /tmp/scratch && rm -rf src", "doppler run -- /usr/bin/cd /tmp/scratch && rm -rf src",
    # a brace value that, unquoted, puts a command, an option or `run` after itself
    "doppler run -p b{x,ash} -c 'git reset --hard'", "doppler run -p b{x{a,b},ash} -c 'git reset --hard'",
    "doppler -p -{x,-config} secrets run -- git reset --hard", "doppler -p r{x,un} secrets run -- git reset --hard",
    # SHELL set inside the command to a shell that is not sh-like, or that the guard cannot read, whatever the text
    "SHELL=/bin/fish doppler run --command 'npm test'", "SHELL=fish doppler run --command 'git status'",
    "SHELL='/bin/fish' doppler run --command 'npm test'", "SHELL=/bin/f\"ish\" doppler run --command 'npm test'",
    "SHELL=$(which fish) doppler run --command 'npm test'", "SHELL=$OTHER doppler run --command 'npm test'",
    "export SHELL+=/fish; doppler run --command 'npm test'", "export SHELL=/bin/tcsh; doppler run --command 'npm test'",
    "env SHELL=/bin/csh doppler run --command 'npm test'", "SHELL=/bin/fish bash -c \"doppler run --command 'npm test'\"",
    "bash -c \"SHELL=/bin/fish doppler run --command 'npm test'\"", "SHELL=/bin/fish npx doppler run --command 'npm test'",
    "SHELL=/bin/fish doppler run --help --command 'npm test'; doppler run --command 'npm test'",
    "a=SHELL=/bin/fish; env $a doppler run --command 'npm test'", "SHELL=SHELL=/bin/fish doppler run --command 'npm test'",
    "export a='SHELL=/bin/fish'; bash -c 'env $a doppler run --command id'", "A='SHELL=/x' SHELL=/bin/fish doppler run --command id",
    "A=SHELL=/bin/bash SHELL=/bin/fish doppler run --command 'npm test'", "x --env=SHELL=/bin/fish; doppler run --command 'npm test'",
    "SHELL=/usr/bin/fish doppler run --command 'begin; git reset --hard; end'",
    "env -S 'SHELL=/bin/fish doppler run' --command 'if true; git reset --hard; end'",
    "export SHELL=/bin/fish; doppler run --command 'echo (git reset --hard)'",
    # however the word is quoted, and in a script the command runs
    "SHELL='/Applications/Shell Tools/fish' doppler run --command 'echo hi'", 'SHELL="/A B/fish" doppler run --command "echo hi"',
    "SHELL=/A\\ B/fish doppler run --command 'echo hi'", "export \"SHELL=/A B/fish\"; doppler run --command 'echo hi'",
    "SHELL=$'/bin/f\\x69sh' doppler run --command 'echo hi'", 'SHELL="$(which fish)" doppler run --command "echo hi"',
    "SHELL=\"/A B/$X\" doppler run --command 'echo hi'", "SHELL=/bin/\\\nfish doppler run --command 'echo hi'",
    "bash -c \"SHELL='/A B/fish' doppler run --command 'echo hi'\"", "eval 'export SHELL=/bin/fish'; doppler run --command 'echo hi'",
    "eval 'SHELL=/bin/fish;'; doppler run --command 'echo hi'", "eval SHELL=/bin/fish\\; doppler run --command 'echo hi'",
    "bash <<E\nexport SHELL=/bin/fish\ndoppler run --command 'echo hi'\nE", "env -SSHELL=/bin/fish doppler run --command 'echo hi'",
    "echo '#' ok; SHELL=/bin/fish doppler run --command 'echo hi'", "# note\nSHELL=/bin/fish doppler run --command 'echo hi'",
    # a script the guard cannot read, behind any spelling of a wrapper
    "doppler run --command \"echo 'x\"", "bash -c 'doppler run --command \"echo \\\"x\"'",
    "command -- doppler run --command \"echo 'x\"", "command -p doppler run --command \"echo 'x\"",
    "env -P /usr/bin doppler run --command \"echo 'x\"", "sudo -T 5 doppler run --command \"echo 'x\"",
    "sudo -D /tmp doppler run --command \"echo 'x\"", "sudo --user bob doppler run --command \"echo 'x\"",
    "/usr/bin/time -o f doppler run --command \"echo 'x\"", "xargs --max-args 1 doppler run --command \"echo 'x\"",
    # a directory the guard does not know, behind doppler: only an absolute one is followed
    "xargs doppler run -- env -C /tmp rm -rf src", "xargs doppler run -- env -C $X rm -rf src",
    # -h in a cluster, cancelled again
    "doppler run -hh=false --command 'git reset --hard'", "doppler run -hp x -h=false -- git reset --hard",
    # a redirection does not hide the command, and a --command text may start with one
    "doppler > out run -- git reset --hard", "doppler run > out -- git reset --hard", "doppler run -- > out git reset --hard",
    "doppler run 2>&1 git reset --hard", "doppler run -p > out my-project -- git reset --hard",
    "doppler run --command '>out git reset --hard'", "doppler run --command 'npm test' > out git status",
    "doppler run >'my file' -- git reset --hard", "doppler run --command > out 'git reset --hard'",
    "doppler run --unknown > out -- git reset --hard", "doppler run -- git reset --hard > out",
    # each --command value on its own: one with an open heredoc or quote hides nothing in the next
    "doppler run -hh=false --command 'cat <<EOF' --command 'git reset --hard\nEOF'",
    "doppler run --unknown --command \"echo '\" --command \"git reset --hard '\"",
    "doppler run --unknown --command 'echo ok #' --command 'git reset --hard'",
    # a package runner's own command, or what may be it, is no guess; a guess the guard can read still counts
    "npx --package=my-package doppler run --command 'echo \"unterminated'",
    "env -i doppler run --command 'echo \"unterminated'", "sudo -u me doppler run --command 'echo \"unterminated'",
    "env --unset NAME doppler run --command 'echo \"unterminated'", "xargs -0n 1 doppler run --command 'echo \"unterminated'",
    "stdbuf -o L doppler run --command 'echo \"unterminated'",
    "sudo --non-interactive doppler run --command 'echo \"unterminated'", "sudo --user me doppler run --command 'echo \"unterminated'",
    "sudo -nu me doppler run --command 'echo \"unterminated'", "env -iu NAME doppler run --command 'echo \"unterminated'",
    "xargs -0I X doppler run --command 'echo \"unterminated'",
    "bash -c 'echo hi # x\nSHELL=/bin/fish doppler run --command id'", "OTHER='SHELL'=/x SHELL=/bin/fish doppler run --command id",
    "npx doppler run --command 'echo \"unterminated'", "npx --cache x doppler run --command 'echo \"unterminated'",
    "npm exec -- echo doppler run --command 'git reset --hard'", "npx -y echo doppler run --unknown -- git reset --hard",
    # behind a wrapper: the real command, and a guess the guard can read
    "sudo doppler run --command 'npm test' git status", "env echo doppler run --command 'git reset --hard'",
    "doppler run -p {x,}--help=false --help -- git reset --hard", "doppler run -p r{/x,un} -- git reset --hard",
    # each brace alternative on its own, sequences and many words included
    "doppler run -p y{a,/bash} -c 'git reset --hard'", "doppler run -p x{a,b/{c,git}} reset --hard",
    "doppler -p {x,ru{n,m}} secrets run -- git reset --hard", "doppler run -p {a..c} -- git reset --hard",
    "doppler run -p x{a,b}{a,b}{a,b}{a,b}{a,b}{a,b}{a,/bash} -c 'git reset --hard'",
    "doppler run -p /tmp/{x,git} reset --hard", "doppler run -p /tmp/{x,git,reset} --hard", "doppler run -p {x,bash,-c} 'git reset --hard'",
]
# not configured forms: the inner rules decide, exactly as for the bare command
SAME_AS_BARE = [
    "railway variable list", "railway variable list --kv", "railway variable list --json", "railway up -e staging",
    "railway redeploy -e staging", "railway config plan -e staging", "railway logs", "git status", "npm test",
    "rm -rf /tmp/x", "bash -c 'railway variable list --kv'", "bash -c \"railway variable list --json | jq keys\"",
]
ALLOWED = [
    "doppler secrets", "doppler secrets --only-names", "doppler setup -p my-project -c my-config", "doppler --help",
    "doppler run --help", "doppler --version", "doppler -- secrets", "doppler run -- npm test -- --watch=false", "doppler run npm test",
    "doppler run --command 'npm test && npm run lint'", "echo doppler run",
    # no command to start
    "doppler run", "doppler run -p x", "doppler run --help -- git reset --hard", "doppler run --help=true -- git reset --hard",
    "doppler run --help=false --help -- git reset --hard", "echo a | xargs doppler secrets get",
    # doppler as an argument of a package command, which npx_script also reads as a command
    "npx cowsay doppler run", "npx -y cowsay doppler run", "bunx cowsay doppler run", "npm exec -- echo doppler run",
    "npm x cowsay -- doppler run", "npm run x -- doppler run", "npx prettier doppler run --write",
    "npx prettier doppler --write src", "npx prettier doppler {src,lib}/**/*.ts", "doppler run -- npx cowsay doppler run",
    "npx prettier doppler run --write src", "env echo doppler run --write src", "echo name | xargs doppler secrets get run",
    # an option the guard does not know, or one with an expansion, does not block a safe command
    "doppler run --unknown -- git status", "doppler run --mount-format json -- git status",
    "doppler run --mount-format=json -- git status", 'doppler run -p "$P" -c "$C" -- git status',
    "doppler run -p $P -c $C -- npm test", "doppler -c $ENV secrets get $NAME",
    "doppler run --help=false -- echo '[status]'", "env echo doppler run --write 'src/[ab].ts'", "doppler run --u -- echo '*.ts'",
    "doppler run --fallback 'cache[1].json' -- echo '$NAME'", "doppler run --fallback 'cache{old,new}.json' -- echo '$NAME'",
    "doppler run --fallback 'cache{old/a,new/b}.json' -- echo '$NAME'", "doppler run --fallback '{old,new}/c.json' -- echo '$NAME'",
    "doppler run --fallback '{old.json,new/old.json}' -- echo '$NAME'", "doppler run --fallback '{a,b/{c,d}}.json' -- echo '$NAME'",
    "doppler run --unknown -- echo '{old.json,new/old.json}'",
    "doppler run --fallback '{1..3}' -- echo hello", "doppler run --fallback 'cache{1..100}.json' -- echo '$NAME'",
    "doppler run --fallback '{a..c}' -- echo '$NAME'", "doppler run --fallback '{old..new}.json' -- echo '$NAME'",
    "doppler run --fallback 'app{a..z..%s1}.json' -- echo hello" % ("0" * 4300),  # over Python's limit for int()
    "doppler run --fallback 'app{a..z..%s}.json' -- echo hello" % ("9" * 4301),
    "doppler run --fallback 'app{a..z..26}{a..z..26}.json' -- echo hello", "doppler run --fallback 'app{a..z}{a..z}.json' -- echo hello",
    "doppler run --fallback '{a,b}{a,b}{a,b}{a,b}{a,b}{a,b}{a,b}.json' -- echo hello",
    "doppler run --fallback 'x{a..z}{a..z}/{0..9}.json' -- git status",
    "doppler run --fallback '{01..10..3}/{a..c}' -- echo '$NAME'", "doppler run --fallback cache{1..3} -- echo '*'",
    # SHELL set inside the command to an sh-like shell, to itself, for another variable, or where doppler runs no text
    "SHELL=/bin/bash doppler run --command 'npm test'", "env SHELL=/bin/zsh doppler run --command 'npm test'",
    "SHELL=$SHELL doppler run --command 'npm test'", "export SHELL=\"${SHELL}\"; doppler run --command 'npm test'",
    "SHELL= doppler run --command 'npm test'", "MY_SHELL=/bin/fish doppler run --command 'npm test'",
    "doppler run --command 'echo OTHER=SHELL=/bin/fish'", "OTHER=SHELL=/bin/fish doppler run --command 'npm test'",
    "env 'A=B=SHELL=/bin/fish' doppler run --command 'npm test'", "OTHER='SHELL=/bin/fish' doppler run --command 'echo hi'",
    "doppler run --command 'echo hi # SHELL=/bin/fish'", "OTHER='SHELL'=/bin/fish doppler run --command 'echo hi'",
    "env -i python3 doppler run --command 'echo \"unterminated'", "sudo -n python3 doppler run --command 'echo \"unterminated'",
    "xargs -n1 python3 doppler run --command 'echo \"unterminated'", "xargs -P4 python3 doppler run --command 'echo \"unterminated'",
    "sudo -uroot python3 doppler run --command 'echo \"unterminated'", "stdbuf -oL python3 doppler run --command 'echo \"unterminated'",
    "xargs -i{} python3 doppler run --command 'echo \"unterminated'",
    "env --list-signal-handling true doppler run --command 'sh -c' > out",
    "sudo --non-interactive python3 doppler run --command 'echo \"unterminated'", "sudo -nE python3 doppler run --command 'echo \"unterminated'",
    "env --debug python3 doppler run --command 'echo \"unterminated'", "env - python3 doppler run --command 'echo \"unterminated'",
    "xargs -0t python3 doppler run --command 'echo \"unterminated'", "timeout --foreground 5 python3 doppler run --command 'echo \"unterminated'",
    "caffeinate -di python3 doppler run --command 'echo \"unterminated'",
    'OTHER="SHELL=/bin/fish" doppler run --command "echo hi"', "OTHER=SHELL=/bin/fish doppler run --command 'echo hi' # $NOTE",
    "SHELL=/bin/fish doppler run -- npm test", "SHELL=/bin/fish doppler run --help --command 'npm test'",
    "SHELL=/bin/fish npm test", "SHELL=/bin/fish npx cowsay doppler run --command 'npm test'",
    # a comment or the text of a heredoc sets nothing
    "echo ok # SHELL=/usr/bin/fish\ndoppler run --command 'echo hi'", "# it's SHELL=/bin/fish\ndoppler run --command 'echo hi'",
    "bash -c 'echo ok # SHELL=/bin/fish\ndoppler run --command x'", "cat <<'E' > notes\nSHELL=/bin/fish\nE\ndoppler run --command 'echo hi'",
    "SHELL='/A B/bash' doppler run --command 'echo hi'", "bash -c 'SHELL=/bin/bash; echo $HOME *'; doppler run --command 'echo hi'",
    # -h in a cluster is still help
    "doppler run -hp my-project --command 'git reset --hard'", "doppler run -hpmy-project -- git reset --hard",
    # an output file named doppler does not make it a doppler command
    "xargs >doppler.log -0P 2 echo hi", "xargs >|doppler.log -0P 2 echo hi", "xargs &>doppler.log -0P 2 echo hi",
    "xargs doppler run -- env -C /tmp echo hi",
    # a redirection is no command
    "doppler run --command 'npm test' 2>&1", "doppler run --command 'npm test' > out.txt", "doppler run --command 'npm test' >out.txt",
    "doppler run --command 'npm test' < in", "doppler run --command 'npm test' &> out", "doppler run > out --command 'npm test' 2>&1",
    "doppler run --command 'npm test' <<< hi", "doppler run --command 'npm test' <<<'hi there'",
    "doppler run --command 'npm test' >| out", "doppler secrets > out",
    "doppler run -- npm test > out 2>&1", "doppler run > out",
    # only printed: a guess behind a wrapper that the guard cannot read is no block
    "env echo doppler run --command 'echo \"unterminated'", "env echo doppler run --command npm test", "sudo echo doppler run --unknown y{a,/git} status",
    "npm exec -- echo doppler run --command 'echo \"unterminated'", "npx -y echo doppler run --command 'echo \"unterminated'",
    "env python3 x.py doppler run --command \"echo 'x\"", "sudo -u bob echo doppler run --command \"echo 'x\"",
    "sudo grep doppler run --command \"echo 'x\"",
    "env echo xargs doppler", "env echo xargs doppler >! out", "sudo echo xargs doppler run --command npm test",
    "env python3 x.py xargs doppler run --command npm test",
    "npm exec -- echo /tmp/doppler run --command 'sh -c'", "npx echo ./doppler run --command 'sh -c' > out",
    "npx echo doppler run --command npm test", "npx --package=my-package echo doppler run --command 'echo \"unterminated'",
    "doppler run --unknown --command 'npm test' --command 'cat <<EOF\nhi\nEOF'",
    "doppler run --command 'git reset --hard' --command 'echo ok'",  # doppler keeps the last one
    # xargs input that is only an argument of another subcommand
    "printf NAME | xargs -I{} doppler secrets get '{}'", "echo a | xargs -I{} doppler -p {} secrets get NAME",
    "echo a | xargs -I{} doppler --project={} secrets get NAME", "echo a b | xargs -J% doppler -p x secrets get %",
    "echo a | xargs -J% doppler --project=% secrets get NAME",
]


def install(root, text=json.dumps(FORMS)):
    """The guard as installed, in <root>/releases/x/, with the setting beside releases/."""
    release = root / "releases" / "x"
    release.mkdir(parents=True)
    for name in ("destructive-guard.py", "vendored_pr_guard.py"):
        shutil.copy(os.path.join(SCRIPTS, name), release)
    setting = root / "allowed-commands.json"
    setting.write_text(text)
    setting.chmod(0o644)
    return load_guard(str(release / "destructive-guard.py")), setting


def hook(root, cmd):
    """The real hook process of the guard installed in root, started the way managed settings start it."""
    return subprocess.run([sys.executable, "-I", "-S", str(root / "releases/x/destructive-guard.py")],
                          input=json.dumps({"tool_name": "Bash", "tool_input": {"command": cmd}, "cwd": str(root)}),
                          env={**os.environ, "DESTRUCTIVE_GUARD_LOG": str(root / "log.jsonl")},
                          capture_output=True, text=True, timeout=30)


@pytest.fixture(autouse=True)
def sh_like_shell(monkeypatch):
    monkeypatch.setenv("SHELL", "/bin/bash")


@pytest.fixture(scope="module")
def configured(tmp_path_factory):
    return install(tmp_path_factory.mktemp("guard"))[0]


@pytest.mark.parametrize("cmd", BLOCKED)
def test_blocked_with_and_without_the_setting(cmd, configured):
    assert G.decide(cmd, WT)[0] == 2
    assert configured.decide(cmd, WT)[0] == 2


@pytest.mark.parametrize("cmd", CONFIGURED)
def test_exact_form_is_allowed_only_when_configured(cmd, configured):
    assert G.decide(cmd, WT)[0] == 2
    assert configured.decide(cmd, WT)[0] == 0


@pytest.mark.parametrize("cmd", SAME_AS_BARE)
def test_inner_rules_decide_the_rest(cmd, configured):
    assert not configured.is_allowed_form(RUN + cmd)
    assert configured.decide(RUN + cmd, WT)[0] == G.decide(cmd, WT)[0] == 0


@pytest.mark.parametrize("value", ["/tmp/{git,test}", "/tmp/{test,git}"])
@pytest.mark.parametrize("option", ["--fallback '%s'", "--fallback='%s'", "--fallback %s"])
def test_brace_path_that_makes_no_destructive_command_is_allowed(tmp_path, option, value):
    # in a real directory: the guard looks up whether `git -- npm` could be an alias
    assert G.decide(f"doppler run {option % value} -- npm test", str(tmp_path))[0] == 0


@pytest.mark.parametrize("cmd", ALLOWED)
def test_allowed(cmd):
    assert G.decide(cmd, WT)[0] == 0


@pytest.mark.parametrize("shell, code", [("/usr/bin/fish", 2), ("/bin/tcsh", 2), ("/bin/csh", 2), ("/bin/zsh", 0), ("", 0)])
def test_command_text_is_read_only_for_a_shell_the_guard_knows(monkeypatch, shell, code):
    monkeypatch.setenv("SHELL", shell)
    assert G.decide("doppler run --command 'true; and npm test'", WT)[0] == code
    assert G.decide("doppler run -- npm test", WT)[0] == G.decide("doppler run --help --command x", WT)[0] == 0


@pytest.mark.parametrize("text", [
    "", "{}", '"doppler run"', '["doppler", "run"]', '[["doppler", "run", 1]]',
    "[" * 100_000 + "]" * 100_000,  # too deep for the JSON parser
    json.dumps(FORMS + [["railway", "up"]]),  # one entry that is not `doppler run` voids the file
])
def test_malformed_setting_allows_nothing(tmp_path, capsys, text):
    guard, setting = install(tmp_path, text)
    assert guard.decide(CONFIGURED[0], WT)[0] == 2
    assert f"ignoring {setting}" in capsys.readouterr().err
    assert guard.decide("doppler run -- git status", WT)[0] == 0


@pytest.mark.parametrize("mode", [0o664, 0o646])
def test_setting_others_can_write_allows_nothing(tmp_path, capsys, mode):
    guard, setting = install(tmp_path)
    setting.chmod(mode)
    assert guard.decide(CONFIGURED[0], WT)[0] == 2
    assert "no group or world write" in capsys.readouterr().err


@pytest.mark.skipif(sys.platform != "darwin", reason="macOS ACLs")
def test_setting_with_an_acl_allows_nothing(tmp_path, capsys):
    guard, setting = install(tmp_path)
    subprocess.run(["/bin/chmod", "+a", "daemon allow write", str(setting)], check=True)
    assert guard.decide(CONFIGURED[0], WT)[0] == 2
    assert "must not have an ACL" in capsys.readouterr().err


def test_symlinked_setting_allows_nothing(tmp_path, capsys):
    guard, setting = install(tmp_path)
    setting.rename(tmp_path / "real.json")
    setting.symlink_to(tmp_path / "real.json")
    assert guard.decide(CONFIGURED[0], WT)[0] == 2
    assert f"ignoring {setting}" in capsys.readouterr().err


@pytest.mark.skipif(os.getuid() == 0, reason="root owns the test's files too")
def test_setting_of_another_owner_allows_nothing(monkeypatch, tmp_path, capsys):
    guard, _ = install(tmp_path)
    monkeypatch.setattr(guard, "ALLOWED_FORMS", os.path.realpath("/etc/hosts"))  # root's, a regular file, 0644
    assert guard.decide(CONFIGURED[0], WT)[0] == 2
    assert "guard's owner" in capsys.readouterr().err


def test_fifo_setting_allows_nothing_and_does_not_hang(tmp_path):
    _, setting = install(tmp_path)
    setting.unlink()
    os.mkfifo(setting, 0o644)
    done = hook(tmp_path, CONFIGURED[0])
    assert done.returncode == 2 and "regular file" in done.stderr


def test_configured_form_with_more_behind_it_is_not_allowed(configured):
    assert configured.is_allowed_form(CONFIGURED[0]) and not configured.is_allowed_form(CONFIGURED[0] + " --json")
    assert configured.decide(CONFIGURED[0] + " --json", WT)[0] == 2


SENTINEL = "dp.st.S3NTINEL"


@pytest.mark.parametrize("cmd", [
    f"doppler run --token {SENTINEL} -- git reset --hard", f"doppler run --token={SENTINEL} -- git reset --hard",
    f"doppler run -t {SENTINEL} -- git reset --hard", f"doppler run -t{SENTINEL} -- git reset --hard",
    f"DOPPLER_TOKEN={SENTINEL} doppler run -- git reset --hard", f"export DOPPLER_TOKEN='{SENTINEL}'; git reset --hard",
    f"doppler run --token '{SENTINEL}' -- git reset --hard", f"doppler run '--token={SENTINEL}' -- git reset --hard",
    f"d\\oppler run --token \"{SENTINEL}\" -- git reset --hard", f"dop\\\npler run --token {SENTINEL} -- git reset --hard",
    f"doppler run --token 'x{{a,{SENTINEL}/git}}' reset --hard",  # words a reason may quote
    f"doppler run --token {SENTINEL} -- $CMD", f"doppler run --command \"DOPPLER_TOKEN={SENTINEL} echo 'x\"",
    f"doppler --token {SENTINEL} run -- $(echo {SENTINEL})", f"doppler run --token {SENTINEL} -- git push --force origin {SENTINEL}",
    f"doppler run -t {SENTINEL} -- bash -c \"echo 'x {SENTINEL}\"",
])
def test_block_message_never_shows_a_doppler_token(tmp_path, cmd):
    install(tmp_path)
    done = hook(tmp_path, cmd)
    assert done.returncode == 2 and "Ask the user to run it themselves" in done.stderr
    assert SENTINEL not in done.stderr + done.stdout and SENTINEL.split(".")[-1] not in done.stderr


@pytest.mark.parametrize("token", [SENTINEL, "S3NTINEL"])  # with and without the usual shape of a token
@pytest.mark.parametrize("words", [
    "doppler run --token >out {0} -- '{0}'$X", "doppler run --token {0}>out -- '{0}'$X",
    "doppler run --token={0}>out -- '{0}'$X", "doppler run --token>out {0} -- '{0}'$X",
    "doppler run -t>out {0} -- '{0}'$X", "doppler run --token 2>&1 {0} -- '{0}'$X",
    "doppler run --token &>out {0} -- '{0}'$X", "doppler run --token \\\n>out {0} -- '{0}'$X",
    "DOPPLER_TOKEN={0}>out doppler run -- '{0}'$X",
    "doppler run --token >! out {0} -- '{0}'$X", "doppler run --token &>| out {0} -- '{0}'$X", "doppler run '--token' >'a b' '{0}' -- '{0}'$X",
])
def test_a_token_next_to_a_redirection_is_redacted(words, token):
    code, why, _ = G.decide(words.format(token), WT)
    assert code == 2 and "[redacted]" in why and token not in why


def test_a_token_away_from_its_option_is_redacted():
    code, why, _ = G.decide(f"T={SENTINEL}; doppler run -- {SENTINEL}$X", WT)
    assert code == 2 and "[redacted]" in why and SENTINEL not in why


def test_a_reason_that_quotes_a_token_is_redacted():
    cmd = f"doppler run --token {SENTINEL} -- x"
    assert G.redact(f"cannot read `{SENTINEL}`", cmd) == "cannot read `[redacted]`"
    assert G.redact(f"cannot read `{SENTINEL}`", f"x --token {SENTINEL}") == f"cannot read `{SENTINEL}`"  # not doppler's


def test_log_does_not_store_a_doppler_command(tmp_path, monkeypatch):
    monkeypatch.setenv("DESTRUCTIVE_GUARD_LOG", str(tmp_path / "log.jsonl"))
    G.log_event({"event": "worktree_data_ok"}, f"doppler run --token {SENTINEL} -- git worktree remove x", str(tmp_path))
    text = (tmp_path / "log.jsonl").read_text()
    assert SENTINEL not in text and json.loads(text)["event"] == "worktree_data_ok"


def test_an_unquoted_hash_never_matches(tmp_path):  # a comment, or in zsh with EXTENDED_GLOB a file name pattern
    guard, _ = install(tmp_path, json.dumps([["doppler", "run", "--", "railway", "up", "issue#479"], ["doppler", "run", "--", "railway", "up"]]))
    codes = [guard.decide("doppler run -- railway up" + end, WT)[0] for end in (" issue#479", " 'issue#479'", "", " #479", "#479")]
    assert codes == [2, 0, 0, 2, 2]


def test_newline_inside_a_quoted_word_is_text(tmp_path):
    text = "printf one\nrailway config plan"
    guard, _ = install(tmp_path, json.dumps([["doppler", "run", "--command", text]]))
    codes = [guard.decide("doppler run --command " + word, WT)[0]
             for word in (f"'{text}'", f'"{text}"', f"'{text}\n'", text, f"'{text}'\nid")]
    assert codes == [0, 0, 2, 2, 2]


def test_word_outside_ascii_matches_quoted_or_not(tmp_path):
    guard, _ = install(tmp_path, json.dumps([["doppler", "run", "--", "railway", "up", "caf\u00e9"]]))
    codes = [guard.decide("doppler run -- railway up " + word, WT)[0] for word in ("'caf\u00e9'", "caf\u00e9", "cafe", "caf\u00e9\u00a0")]
    assert codes == [0, 0, 2, 2]


@pytest.mark.parametrize("locale", ["C", "en_US.US-ASCII", "en_US.ISO8859-1", "en_US.UTF-8"])
def test_raw_utf8_setting_and_input_match_in_any_locale(tmp_path, locale):
    entry = ["doppler", "run", "--", "railway", "up", "caf\u00e9"]
    (install(tmp_path)[1]).write_text(json.dumps([entry], ensure_ascii=False), encoding="utf-8")
    codes = [subprocess.run([sys.executable, "-I", "-S", str(tmp_path / "releases/x/destructive-guard.py")],
                            input=json.dumps({"tool_name": "Bash", "tool_input": {"command": cmd}, "cwd": WT},
                                             ensure_ascii=False).encode(),
                            env={"PATH": os.environ["PATH"], "LC_ALL": locale}, capture_output=True).returncode
             for cmd in (" ".join(entry), " ".join(entry) + "e")]
    assert codes == [0, 2]


def test_unquoted_word_zsh_would_expand_does_not_match(tmp_path):
    guard, _ = install(tmp_path, json.dumps([["doppler", "run", "--", "railway", "up", "=sh"], ["doppler", "run", "--", "railway", "up", "a=sh"]]))
    codes = [guard.decide("doppler run -- railway up " + word, WT)[0] for word in ("'=sh'", '"="sh', "a=sh", "=sh")]
    assert codes == [0, 0, 0, 2]


def test_unquoted_equals_zsh_would_expand_inside_a_word_does_not_match(tmp_path):
    guard, _ = install(tmp_path, json.dumps([["doppler", "run", "--", "railway", "up", word] for word in ("tag==sh", "a=b:=sh", "a=b=c")]))
    codes = [guard.decide("doppler run -- railway up " + word, WT)[0]
             for word in ("'tag==sh'", "tag'=='sh", "'a=b:=sh'", "a=b=c", "tag==sh", '"tag"==sh', "a=b:=sh")]
    assert codes == [0, 0, 0, 0, 2, 2, 2]


@pytest.mark.parametrize("cmd, code", [
    # the wrapper's directory counts, also for a relative path
    ("env -C /Users rm -rf src", 2), ("env --chdir=/Users rm -rf src", 2), ("sudo env -C /Users rm -rf src", 2),
    ("env -C SCRATCH rm -rf src", 0), ("env -C /Users npm test", 0),
    # and what stands before doppler still does
    ("env git push", 0), ("env git status", 0),
])
def test_wrapper_behind_doppler_is_read_as_without_doppler(tmp_path, cmd, code):
    cmd = cmd.replace("SCRATCH", str(tmp_path))
    for doppler in ("", "doppler run -- ", "doppler run -- doppler run -- ", "doppler run -- doppler run > out -- "):
        assert G.decide(doppler + cmd, str(tmp_path))[0] == code, doppler


@pytest.mark.parametrize("script, code", [("npm test", 0), ("git reset --hard", 2)])
@pytest.mark.parametrize("cmd", [
    # a quoted angle bracket is an argument
    "doppler run --fallback '>cache' --command '%s'", 'doppler run --fallback "2>cache" --command \'%s\'',
    "doppler run --fallback \\>cache --command '%s'", "doppler run --fallback '>' --command '%s'",
    # an unquoted one is a redirection, wherever it stands
    "doppler run --command > out '%s'", "doppler run --command >out '%s'", "doppler run --command 2>&1 '%s'",
    "doppler run --fallback > out cache --command '%s'", "doppler run --command <<EOF '%s'\nhi\nEOF",
    "# don't stop\ndoppler run --command > out '%s'",
    # also when the guard reads the command a second time
    "doppler run -- env doppler run --command > out '%s'", "npx doppler run --command > out '%s'",
    "sudo doppler run --command > out '%s'", "doppler run --unknown -- doppler run --command > out '%s'",
    # one that touches the word beside it
    "doppler run --command>out '%s'", "doppler run --command '%s'> out", "doppler run>out --command '%s'",
    # after a heredoc, whose body is gone when the command is read again
    "cat <<EOF > x\nit's\nEOF\ndoppler run --command &> out '%s'",
    "cat <<-'E F' > x\nhi\nE F\ndoppler run --command &> out '%s'",
    "cat <<E > x; doppler run --command &> out '%s'\nhi\nE",
])
def test_redirection_is_told_from_a_quoted_argument(cmd, script, code):
    assert G.decide(cmd % script, WT)[0] == code


@pytest.mark.parametrize("script, code", [("npm test", 0), ("git reset --hard", 2)])
@pytest.mark.parametrize("op", [">", ">>", "2>", "&>", "&>>", ">|", "2>|", ">&", "<", "<>", "<<<", "{fd}>",
                                # zsh only
                                "&>|", "&>>|", ">&|", ">>&", ">>&|", ">!", ">>!", "&>!", "&>>!", ">&!", ">>&!"])
@pytest.mark.parametrize("cmd", [
    "OP doppler run --command '%s'", "doppler OP run --command '%s'", "doppler run --command OP '%s'",
    "doppler run --command '%s' OP", "doppler run OP -- %s", "doppler run -- %s OP", "doppler run -p OP a -- %s",
    "(doppler run --command OP '%s') | cat", "npx doppler run --command OP '%s'",
])
def test_every_redirection_operator_in_every_place(cmd, op, script, code):
    for target in ("out", " 'a > b'", " doppler", " run"):
        if op.endswith("!") and target[0] == " " and not code:
            continue  # outside zsh the file is `!` and the target a word too many, which may block
        assert G.decide(cmd.replace("OP", op + target) % script, WT)[0] == code, target


@pytest.mark.parametrize("cmd, code", [
    # sh ends the command at `&>`: the words after the target are a command of their own there
    ("doppler run -- echo &> out git status", 0), ("doppler run -- echo &> out; git reset --hard", 2),
    # an output file is not the command, whatever its name
    ("git >doppler reset --hard", 0), ("git > doppler status", 0), ("echo > doppler run", 0), ("echo 2>| doppler -x < \"$F x\"", 0),
    # a target may hold a command, and an expansion there is refused only where main refuses it
    ("doppler run -- npm test > >(git reset --hard)", 2), ("doppler run -- npm test > $(git reset --hard)", 2),
    ("doppler run -- npm test > $OUT", 0), ("doppler run --command 'npm test' &> $OUT", 0),
    ("npx doppler run -- npm test > $OUT", 2), ("doppler --hard < $OUT", 0),
    ("env A=1 doppler run -- git 2>&1 status", 2), ("env A=1 git 2>&1 status", 0),
    # a heredoc is input for the command behind doppler
    ("doppler run -- sh > out <<EOF\ngit reset --hard\nEOF", 2), ("doppler run -- sh > out <<EOF\nnpm test\nEOF", 0),
    ("doppler run -- cat > out <<EOF\ngit reset --hard\nEOF", 0), ("doppler run -- sh > out <<< 'git reset --hard'", 2),
    # a --command script's words are not the words in front of the command
    ("doppler run --command 'echo xargs'", 0), ("doppler run --command 'xargs git reset --hard'", 2),
    ("xargs sh -c 'echo {}'", 2), ("xargs doppler run --command 'echo {}'", 2),
    ("doppler run -- xargs sh", 2),
    ("'>x' git reset --hard", 2), ("doppler run -- git > out reset --hard", 2),
    ("> doppler", 0), ("env > doppler", 0), ("doppler run -- echo '>' out", 0),
    # as written, the target is no command yet: only the reading without it decides what xargs may add to
    ("xargs doppler run -- echo hello > out", 0), ("xargs > out doppler run -- echo hello", 0),
    ("xargs doppler run -- git reset > out", 2), ("xargs doppler run > out", 2), ("xargs doppler > out", 2),
    ("xargs doppler secrets get > out", 0),
    # a file the command writes may be git's config, whichever command follows
    ("doppler run -- cat x &> .git/config; git reviewalias", 2), ("doppler run -- cat x &> out; git reviewalias", 0),
    ("doppler run -- cat x &> .git/config; doppler run -- git reviewalias", 2),
    # a config command that only a redirection's target puts next to the word doppler counts as without the word
    ("git &>doppler.log config --get user.name; git reviewalias", 0),
    ("git &>other.log config --get user.name; git reviewalias", 0),
    ("doppler run -- git &>x config --get user.name; git reviewalias", 2),
    # doppler as an argument: the redirection hides from the guard what it hides without the word, no more
    ("git >out clean -fd -- doppler run", 0), ("git >out reset --hard doppler run", 0),
    ("git clean -fd -- doppler run", 2), ("doppler run -- git >out clean -fd", 2),
    ("cd >out /tmp && doppler run -- rm -rf x >out", 2),
    # find starts doppler
    ("find . -exec doppler run --command 'npm test' > out \\;", 0),
    ("find . -exec doppler run --command 'git reset --hard' > out \\;", 2),
    ("find . -exec doppler run -- git reset --hard > out \\;", 2),
    ("find . > out -exec doppler run -- git reset --hard \\;", 2),
])
def test_redirection_around_a_command(tmp_path, cmd, code):
    assert G.decide(cmd, str(tmp_path))[0] == code  # a real directory: git looks up aliases there


@pytest.mark.parametrize("cmd, code", [
    ("env watch --exec --no-linewrap true doppler run --command 'echo \"unterminated' > out", 0),
    # only printed: a script the guard cannot read is no block
    ("npm exec -- echo doppler run --command 'bash -c'", 0), ("env echo doppler run --command 'bash -c' > out", 0),
    ("npm exec -- echo doppler run --command='$X'", 0), ("npx -y echo doppler run --command='$X'", 0),
    ("env echo doppler run --command 'npm test' > out", 0),
    # started
    ("npm exec -- doppler run --command 'bash -c'", 2), ("env doppler run --command 'bash -c' > out", 2),
    ("npm exec -- doppler run --command='$X'", 2), ("env doppler run --command='$X' > out", 2),
    ("npm exec -- foo doppler run --command 'git reset --hard'", 2),
    ("env foo doppler run --command 'git reset --hard' > out", 2),
    # the word after --command may be one of the other command's own, as it was before doppler was read
    ("npm exec -- echo doppler run --command xargs", 2), ("npx foo doppler run --command xargs", 2),
    ("npx foo doppler run --command 'xargs -I{} x'", 2), ("watch echo doppler run --command xargs", 2),
    ("env -S 'npx foo' doppler run --command xargs", 2), ("find . -exec npx foo doppler run --command xargs \\;", 2),
    ("find . -exec git status doppler --command 'xargs -I{} x' \\;", 2),
    ("npx foo doppler run --command echo", 0), ("find . -exec npx foo doppler run --command echo \\;", 0),
])
def test_doppler_behind_another_command(cmd, code):
    assert G.decide(cmd, WT)[0] == code


@pytest.mark.parametrize("before, cmd, code", [
    ("GIT_DIR=/x ", "env git push", 2), ("GIT_CONFIG_COUNT=1 ", "env git push", 2),
    ("env GIT_CONFIG_COUNT=1 ", "env git status", 2), ("xargs ", "env echo", 0), ("xargs -I{} ", "env echo {}", 0),
])
def test_text_before_doppler_counts_for_a_wrapper_behind_it(tmp_path, before, cmd, code):
    assert G.decide(before + cmd, str(tmp_path))[0] == G.decide(before + "doppler run -- " + cmd, str(tmp_path))[0] == code


@pytest.mark.parametrize("cmd, code", [("doppler -- -x", 0), ("xargs doppler -- -x", 0), ("xargs doppler --", 2)])
def test_doppler_without_a_word_that_may_start_a_command(cmd, code):
    assert G.decide(cmd, WT)[0] == code


def test_setting_never_allows_a_bare_command(configured):
    assert configured.decide("railway config plan", WT)[0] == 2


def test_hook_reads_the_setting(tmp_path):
    install(tmp_path)
    assert [hook(tmp_path, cmd).returncode for cmd in (CONFIGURED[0], CONFIGURED[0] + "; id", RUN + "git reset --hard")] == [0, 2, 2]


@pytest.mark.parametrize("cmd, code", [
    # quoted, the value is one file name; unquoted, a word after the first may be the command, and no later word may
    ("doppler run --fallback 'git{,s}' -- echo '*'", 0), ("doppler run --fallback='git{,s}' -- echo '*'", 0),
    ("doppler run --fallback 'git{,s}' --command 'echo \"*\"'", 0), ("doppler run --fallback git{,s} -- npm test", 0),
    ("doppler run --fallback y{a,/git} reset --hard", 2), ("doppler run --fallback 'git{,s}' -- git reset --hard", 2),
    ("doppler run --fallback y{a,/env} git reset --hard", 2), ("doppler run -p a{b,/git} -c c{d,e} reset --hard", 2),
    ("doppler run --fallback y{a,/git} -p a{b,/rm} -rf /", 2),
    # quoted, the value leaves only options behind it; unquoted, they belong to its last word
    ("doppler run --fallback b{x,ash} -- -c 'npm test'", 0), ("doppler run --fallback b{x,ash} -- -c 'git reset --hard'", 2),
    ("doppler run --fallback y{a,/git} -p a -- reset --hard", 2), ("doppler run --fallback y{a,/git} -p a -- status", 0),
    # an option, `run` or nothing among the words moves the command further: every word may be it
    ("doppler run --fallback y{a,/git}{,x} -- npm test", 0), ("doppler --fallback {x,run} git reset --hard", 2),
    # a sequence makes words too
    ("doppler run --fallback g{h..i}t reset --hard", 2), ("doppler run --fallback g{k..i}t reset --hard", 2),
    ("doppler run --fallback {1..2}{,/../git} reset --hard", 2), ("doppler run --fallback '{1..3}' git reset --hard", 2),
    ("doppler run --fallback g{1..2}t reset --hard", 0), ("doppler run --fallback {a..z}{a..z}{a..z} reset --hard", 2),
    ("doppler run --fallback g{a..p..8}t reset --hard", 2), ("doppler run --fallback g{q..a..8}t reset --hard", 0),
    ("doppler run --fallback app{a..z}{a..z}.json -- git reset --hard", 2), ("doppler run --fallback {a..z}{a..z}/git reset --hard", 2),
    ("doppler --fallback r{a..u}{a..n} git reset --hard", 2), ("doppler run --fallback x{a..z}{a..z}$X reset --hard", 2),
    ("doppler run --fallback {x,--fallback} -- y git reset --hard", 2), ("doppler run --fallback {,git} -- reset --hard", 2),
])
def test_brace_value_of_plain_words(tmp_path, cmd, code):
    assert G.decide(cmd, str(tmp_path))[0] == code


def test_a_huge_character_sequence_is_not_written_out():
    # both directions; `{a..z}` stays complete
    assert len(G.sequence_words("{a..\U0010ffff}")) == len(G.sequence_words("{\U0010ffff..a}")) == 65
    assert "".join(G.sequence_words("{a..z}")) == "abcdefghijklmnopqrstuvwxyz"
    assert G.brace_words("foo{a..\U0010ffff}.json") == ["foo*.json"]
