"""Run: python3 review-gate/tests/test_adversarial_review_probe_env.py

Pins the probe-isolation rule in adversarial-review/SKILL.md (bernierllc/nevar-platform-ops#218, 2026-12-04: a
read-only reviewer probe got past its stub and sent a live DELETE through the real gh). Two halves:

- the rule text: the three brief rules stay in the section, each checked as a whole clause, with mutations that
  must fail;
- the env line itself: the bash block in that section is executed, and a probe run through it must find no gh,
  see no GH_TOKEN/GITHUB_TOKEN (even when the caller exports them), get a fresh HOME, still run git, and reach a
  stub gh only when the probe prepends a fixture directory.
"""
import os
import re
import shutil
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

DOC = (_repo_root / "adversarial-review" / "SKILL.md").read_text(encoding="utf-8")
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
    r"1\. every probe runs with an isolated path that holds no `gh`, and with no `gh_token` or `github_token` in its environment\.",
    r"2\. a probe of a guard runs against a fixture \([^)]*\), never against a live endpoint\.",
    r"3\. where the harness allows it, the reviewer runs every probe through the env line below\. where it does not, the reviewer runs no command that could reach a live endpoint and names the probes it skipped in its report\.",
    r"the env line, copied into the brief verbatim:",
]


def env_block(doc):
    m = re.search(r"```bash\n(.*?)```", section(doc), re.S)
    return m.group(1) if m else ""


def failures(doc):
    body = flat(section(doc))
    if not body:
        return ["missing section: " + HEADING]
    out = [f"clause not found: {rx[:80]}" for rx in CLAUSES if not re.search(rx, body)]
    block = env_block(doc)
    if not block:
        out.append("no bash env block in the section")
    for need in ("env -i", 'PATH="$probe_bin"', 'HOME="$(mktemp -d)"', "GIT_CONFIG_NOSYSTEM=1"):
        if need not in block:
            out.append(f"env block lacks {need}")
    if re.search(r"\bgh\b", block.split("do ln")[0]):  # the tool list must never name gh
        out.append("env block links gh into the probe PATH")
    return out


def mutate(doc, old, new):
    assert doc.count(old) == 1, f"mutation target must occur exactly once (stale mutation?): {old!r}"
    return doc.replace(old, new)


MUTATIONS = {
    "reviewer allowed to write": ("it never writes to GitHub or any other live service", "it may write to GitHub"),
    "isolated PATH dropped": ("Every probe runs with an isolated PATH that holds no `gh`, and with", "Every probe runs with"),
    "tokens allowed": ("and with no `GH_TOKEN` or `GITHUB_TOKEN` in its environment", "and with `GH_TOKEN` in its environment"),
    "guard probe allowed live": ("never against a live endpoint", "or against a live endpoint"),
    "no-harness fallback dropped": (" Where it does not, the reviewer runs no command that could reach a live endpoint and names the probes it skipped in its report.", ""),
    "env -i dropped": ("env -i HOME", "env HOME"),
    "real HOME kept": ('HOME="$(mktemp -d)" PATH', 'HOME="$HOME" PATH'),
    "gh linked into the probe PATH": ("for t in bash sh", "for t in gh bash sh"),
    "system git config allowed": (" GIT_CONFIG_NOSYSTEM=1", ""),
}


class RuleText(unittest.TestCase):
    def test_skill_meets_its_clauses(self):
        self.assertEqual(failures(DOC), [])

    def test_every_mutation_is_caught(self):
        survived = [name for name, (old, new) in MUTATIONS.items() if not failures(mutate(DOC, old, new))]
        self.assertEqual(survived, [], "mutations the checks did not catch")


@unittest.skipUnless(shutil.which("bash") and shutil.which("git") and shutil.which("python3"), "needs bash, git, python3")
class EnvLine(unittest.TestCase):
    """Executes the env block from SKILL.md, as a reviewer would."""

    def run_probe(self, probe_cmd, extra_env=None):
        script = env_block(DOC) + "\nprobe " + _sq(probe_cmd) + "\n"
        env = dict(os.environ, GH_TOKEN="leak-check-gh", GITHUB_TOKEN="leak-check-github", **(extra_env or {}))
        return subprocess.run(["bash", "--noprofile", "--norc", "-c", script], env=env, capture_output=True,
                              text=True, timeout=60)

    def test_no_gh_on_path(self):
        r = self.run_probe('command -v gh || echo "no-gh"')
        self.assertEqual(r.stdout.strip(), "no-gh", r.stderr)

    def test_tokens_not_inherited(self):
        r = self.run_probe('echo "[${GH_TOKEN-unset}][${GITHUB_TOKEN-unset}]"')
        self.assertEqual(r.stdout.strip(), "[unset][unset]", r.stderr)

    def test_fresh_home(self):
        r = self.run_probe('echo "$HOME"; ls -A "$HOME" | wc -l')
        home, count = r.stdout.split()
        self.assertNotEqual(home, os.path.expanduser("~"))
        self.assertEqual(count, "0", r.stderr)

    def test_git_still_runs(self):
        r = self.run_probe('d="$(mktemp -d)"; git -C "$d" init -q && echo ok')
        self.assertEqual(r.stdout.strip(), "ok", r.stderr)

    def test_fixture_stub_reached_only_when_prepended(self):
        with tempfile.TemporaryDirectory() as fx:
            stub = Path(fx) / "gh"
            stub.write_text("#!/bin/sh\necho stub-gh \"$@\"\n")
            stub.chmod(0o755)
            r = self.run_probe(f'PATH="{fx}:$PATH" gh api -X DELETE repos/x/y/rulesets/1')
        self.assertEqual(r.stdout.strip(), "stub-gh api -X DELETE repos/x/y/rulesets/1", r.stderr)


def _sq(s):
    return "'" + s.replace("'", "'\\''") + "'"


if __name__ == "__main__":
    unittest.main(verbosity=1)
