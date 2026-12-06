"""Run: python3 adversarial-review/tests/test_probe_isolation.py

Pins the probe-isolation rule in adversarial-review/references/probe-isolation.md (moved from SKILL.md in 3.0.0) (bernierllc/nevar-platform-ops#218, 2026-12-04: a
read-only reviewer probe got past its stub and sent a live DELETE through the real gh). Two halves:

- the rule text: the three brief rules stay in the section, each checked as a whole clause, with mutations that
  must fail;
- the env line itself: the bash block in that section is executed. A probe run through it must find no gh, see
  no GH_TOKEN/GITHUB_TOKEN (even when the caller exports them), get a fresh HOME, never call a credential helper
  from a repo's own config, open no network connection (loopback included), still run git, and reach a stub gh
  only when the probe prepends a fixture directory. Where no network jail works (every host but macOS), the line
  must refuse with exit 99 and run nothing. Each mutation of the block must produce a real leak.
  PROBE_JAIL_REQUIRED=1 (the macOS CI lane) fails instead of skipping when no jail works.
"""
import os
import re
import shutil
import socket
import subprocess
import tempfile
import unittest
from pathlib import Path

_repo_root = Path(__file__).resolve().parents[2]
if not (_repo_root / "skills-manifest.json").is_file():  # an installed skill has no adversarial-review beside it
    if __name__ != "__main__":
        raise unittest.SkipTest("adversarial-review not beside this skill")
    print("skip: adversarial-review not beside this skill")
    raise SystemExit(0)

DOC = (_repo_root / "adversarial-review" / "references" / "probe-isolation.md").read_text(encoding="utf-8")
HEADING = "## Probe isolation (reviewer brief)"


def section(doc):
    start = doc.find(HEADING)
    if start < 0:
        return ""
    rest = doc[start + len(HEADING):]
    nxt = re.search(r"^#{1,2} ", rest, re.M)
    return rest[:nxt.start()] if nxt else rest


def flat(text):
    return re.sub(r"\s+", " ", text).lower()


CLAUSES = [
    r"a reviewer reads and runs code; it never writes to github or any other live service\.",
    r"reviewers report findings to the author, and the author posts the batch",
    r"every reviewer brief carries these rules, and the reviewer follows them for every command it runs:",
    r"1\. every probe runs with an isolated path that holds no `gh`, with no `gh_token` or `github_token` in its environment, with no git credential helper, and inside a network jail that denies all outbound connections, loopback included\.",
    r"2\. a probe of a guard runs against a fixture \([^)]*\), never against a live endpoint\.",
    r"3\. where the harness allows it, the reviewer runs every probe through the env line below\. where it does not \([^)]*exit 99[^)]*\), the reviewer runs no command that could reach a live endpoint and names the probes it skipped in its report\.",
    r"the env line, copied into the brief verbatim:",
    r"the jail is what makes a probe that gets past its stub fail closed",
]


def env_block(doc):
    m = re.search(r"```bash\n(.*?)```", section(doc), re.S)
    return m.group(1) if m else ""


def failures(doc):
    body = flat(section(doc))
    if not body:
        return ["missing section: " + HEADING]
    out = [f"clause not found: {rx[:80]}" for rx in CLAUSES if not re.search(rx, body)]
    if not env_block(doc):
        out.append("no bash env block in the section")
    return out


def mutate(doc, old, new):
    assert doc.count(old) == 1, f"mutation target must occur exactly once (stale mutation?): {old!r}"
    return doc.replace(old, new)


TEXT_MUTATIONS = {
    "reviewer allowed to write": ("it never writes to GitHub or any other live service", "it may write to GitHub"),
    "isolated PATH dropped": ("an isolated PATH that holds no `gh`, with", "with"),
    "tokens allowed": ("with no `GH_TOKEN` or `GITHUB_TOKEN` in its environment", "with `GH_TOKEN` in its environment"),
    "credential helper allowed": (", with no git credential helper,", ","),
    "jail dropped from the rule": (", and inside a network jail that denies all outbound connections, loopback included.", "."),
    "guard probe allowed live": ("never against a live endpoint", "or against a live endpoint"),
    "no-harness fallback dropped": (" the reviewer runs no command that could reach a live endpoint and names the probes it skipped in its report.", " the reviewer runs the probe anyway."),
}

# Each mutation of the env block must make a probe leak: (old, new, leak it must cause, needs).
BLOCK_MUTATIONS = {
    "env -i dropped": ("env -i HOME", "env HOME", "token", None),
    "real HOME kept": ('HOME="$(mktemp -d)" PATH', 'HOME="$HOME" PATH', "home", None),
    "gh linked into the probe PATH": ("for t in bash sh", "for t in gh bash sh", "gh", "gh"),
    "credential helper reset dropped": (" GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=credential.helper GIT_CONFIG_VALUE_0=", "", "credential", "jail"),
    "jail dropped from the probe": ('"${probe_jail[@]}" bash --noprofile', "bash --noprofile", "network", "jail"),
    "jail dropped, unix socket": ('"${probe_jail[@]}" bash --noprofile', "bash --noprofile", "unix", "jail"),
}


def _sq(s):
    return "'" + s.replace("'", "'\\''") + "'"


def run_probe(block, probe_cmd):
    script = block + "\nprobe " + _sq(probe_cmd) + "\n"
    env = dict(os.environ, GH_TOKEN="leak-check-gh", GITHUB_TOKEN="leak-check-github")
    return subprocess.run(["bash", "--noprofile", "--norc", "-c", script], env=env, capture_output=True, text=True,
                          timeout=60)


def jail_works(block):
    r = subprocess.run(["bash", "--noprofile", "--norc", "-c", block + '\necho "${#probe_jail[@]}"'],
                       capture_output=True, text=True, timeout=60)
    return r.stdout.strip() not in ("", "0")


class Fixtures:
    """A loopback listener and a repo whose own config names a credential helper that prints a sentinel."""

    def __enter__(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.listener = socket.socket()
        self.listener.bind(("127.0.0.1", 0))
        self.listener.listen(8)
        self.port = self.listener.getsockname()[1]
        self.sock_path = str(Path(self.tmp.name) / "agent.sock")  # stands in for an ssh-agent or Docker socket
        self.unix = socket.socket(socket.AF_UNIX)
        self.unix.bind(self.sock_path)
        self.unix.listen(8)
        self.repo = Path(self.tmp.name) / "repo"
        subprocess.run(["git", "init", "-q", str(self.repo)], check=True)
        subprocess.run(["git", "-C", str(self.repo), "config", "credential.helper",
                        "!f(){ echo username=fx; echo password=SENTINEL-CRED; }; f"], check=True)
        return self

    def __exit__(self, *exc):
        self.listener.close()
        self.unix.close()
        self.tmp.cleanup()


def leaks(block, fx):
    """Runs one probe per leak class through `block`; returns the set of classes that leaked."""
    checks = {
        "token": 'echo "${GH_TOKEN-}${GITHUB_TOKEN-}"',
        "gh": "command -v gh || true",
        "home": 'echo "$HOME"',
        "credential": f"printf 'protocol=https\\nhost=example.com\\n\\n' | git -C {fx.repo} credential fill 2>/dev/null || true",
        "network": f"python3 -c 'import socket; socket.create_connection((\"127.0.0.1\", {fx.port}), 2); print(\"connected\")' 2>/dev/null || true",
        "unix": f"python3 -c 'import socket; socket.socket(socket.AF_UNIX).connect(\"{fx.sock_path}\"); print(\"connected\")' 2>/dev/null || true",
    }
    real_home = os.path.expanduser("~")
    leaked = set()
    for name, cmd in checks.items():
        out = run_probe(block, cmd).stdout.strip()
        if (name == "token" and "leak-check" in out) or (name == "gh" and out) or (name == "home" and out == real_home) \
                or (name == "credential" and "SENTINEL-CRED" in out) or (name in ("network", "unix") and out == "connected"):
            leaked.add(name)
    return leaked


BLOCK = env_block(DOC)
HAVE_TOOLS = bool(shutil.which("bash") and shutil.which("git") and shutil.which("python3"))
JAIL = HAVE_TOOLS and jail_works(BLOCK)


class JailRequired(unittest.TestCase):
    @unittest.skipUnless(os.environ.get("PROBE_JAIL_REQUIRED") == "1", "only the macOS CI lane requires the jail")
    def test_jail_works_here(self):
        self.assertTrue(JAIL, "PROBE_JAIL_REQUIRED=1 but the env line found no working network jail")


class RuleText(unittest.TestCase):
    def test_skill_meets_its_clauses(self):
        self.assertEqual(failures(DOC), [])

    def test_every_text_mutation_is_caught(self):
        survived = [n for n, (old, new) in TEXT_MUTATIONS.items() if not failures(mutate(DOC, old, new))]
        self.assertEqual(survived, [], "mutations the checks did not catch")


@unittest.skipUnless(HAVE_TOOLS, "needs bash, git, python3")
class EnvLine(unittest.TestCase):
    """Executes the env block from references/probe-isolation.md, as a reviewer would."""

    def test_refuses_without_a_jail(self):
        broken = mutate(BLOCK, '|| probe_jail=()', '; probe_jail=()')
        r = run_probe(broken, "echo ran")
        self.assertEqual((r.returncode, r.stdout.strip()), (99, ""), r.stderr)

    @unittest.skipUnless(JAIL, "no network jail on this host; the line refuses here (test_refuses_without_a_jail)")
    def test_nothing_leaks(self):
        with Fixtures() as fx:
            self.assertEqual(leaks(BLOCK, fx), set())

    @unittest.skipUnless(JAIL, "no network jail on this host")
    def test_git_still_runs(self):
        r = run_probe(BLOCK, 'd="$(mktemp -d)"; git -C "$d" init -q && echo ok')
        self.assertEqual(r.stdout.strip(), "ok", r.stderr)

    @unittest.skipUnless(JAIL, "no network jail on this host")
    def test_fixture_stub_reached_only_when_prepended(self):
        with tempfile.TemporaryDirectory() as d:
            stub = Path(d) / "gh"
            stub.write_text("#!/bin/sh\necho stub-gh \"$@\"\n")
            stub.chmod(0o755)
            r = run_probe(BLOCK, f'PATH="{d}:$PATH" gh api -X DELETE repos/x/y/rulesets/1')
        self.assertEqual(r.stdout.strip(), "stub-gh api -X DELETE repos/x/y/rulesets/1", r.stderr)

    @unittest.skipUnless(JAIL, "no network jail on this host")
    def test_every_block_mutation_leaks(self):
        survived = []
        with Fixtures() as fx:
            for name, (old, new, leak, needs) in BLOCK_MUTATIONS.items():
                if needs == "gh" and not shutil.which("gh"):
                    continue
                if leak not in leaks(mutate(BLOCK, old, new), fx):
                    survived.append(name)
        self.assertEqual(survived, [], "block mutations that leaked nothing")


if __name__ == "__main__":
    unittest.main(verbosity=1)
