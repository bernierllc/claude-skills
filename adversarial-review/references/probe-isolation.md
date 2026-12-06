# adversarial-review reference: probe-isolation

Read when you write any reviewer brief or run a review yourself (its rules and env line are copied into the brief verbatim), and before any reviewer runs any command. Moved verbatim from `SKILL.md` 2.9.0; every rule here binds exactly as it did there.

## Probe isolation (reviewer brief)

A reviewer reads and runs code; it never writes to GitHub or any other live service. Reviewers report findings to the author, and the author posts the batch (see "Batched findings"). Incident behind this rule (2026-12-04, bernierllc/nevar-platform-ops#218): in round 10 of a guard review, a read-only Codex probe got past its shell stub, found the real `gh` and sent a live DELETE on a repository ruleset. GitHub returned 404 and the ruleset was intact.

Every reviewer brief carries these rules, and the reviewer follows them for every command it runs:

1. Every probe runs with an isolated PATH that holds no `gh`, with no `GH_TOKEN` or `GITHUB_TOKEN` in its environment, with no git credential helper, and inside a network jail that denies all outbound connections, loopback included.
2. A probe of a guard runs against a fixture (a stub command, a recorded payload, a temporary repo), never against a live endpoint.
3. Where the harness allows it, the reviewer runs every probe through the env line below. Where it does not (the line refuses with exit 99 when no network jail works here, and on every host but macOS: a Linux network namespace still reaches filesystem Unix sockets such as an ssh-agent or Docker socket), the reviewer runs no command that could reach a live endpoint and names the probes it skipped in its report.

The env line, copied into the brief verbatim:

```bash
probe_bin="$(mktemp -d)"; for t in bash sh python3 git grep sed awk cat ls find diff head tail wc sort tr mktemp; do ln -s "$(command -v "$t")" "$probe_bin/$t"; done
probe_jail=(); [ "$(uname)" = Darwin ] && probe_jail=(/usr/bin/sandbox-exec -p '(version 1)(allow default)(deny network-outbound)')
"${probe_jail[@]}" /bin/sh -c true 2>/dev/null || probe_jail=()
probe() { [ "${#probe_jail[@]}" -gt 0 ] || { echo "probe: no network jail here; skip probes that could reach a live endpoint and name them" >&2; return 99; }; env -i HOME="$(mktemp -d)" PATH="$probe_bin" GIT_CONFIG_NOSYSTEM=1 GIT_CONFIG_GLOBAL=/dev/null GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=credential.helper GIT_CONFIG_VALUE_0= GIT_TERMINAL_PROMPT=0 GIT_ASKPASS=/usr/bin/false SSH_ASKPASS=/usr/bin/false LANG=C.UTF-8 "${probe_jail[@]}" bash --noprofile --norc -c "$1"; }
```

Run each probe as `probe '<command>'`. To give a guard probe a stub `gh`, put the stub in a fixture directory inside the probe and prepend it there (`PATH="$fixture_bin:$PATH"`). The jail is what makes a probe that gets past its stub fail closed: an absolute path to `gh` or `curl`, a credential helper from the repo's own config, or an HTTP call from Python cannot reach GitHub, and a Unix-socket call cannot reach a local agent, because the jail denies every outbound connection, Unix sockets included. The PATH, the cleared environment, the fresh `HOME` and the empty `credential.helper` are hygiene on top of that, so a stray call fails early and says why. Out of scope: deliberate sandbox escape, and local reads such as the macOS keychain; a reviewer never runs `security` or another command that prints a stored secret.
