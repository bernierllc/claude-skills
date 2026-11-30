"""Run: python3 review-gate/tests/test_adversarial_review_shape.py

Pins the reviewer shape in adversarial-review/SKILL.md (plan P12): one primary reviewer per round,
batched findings, a blocking-severity rule, DESIGN RESET, and the security pass. Asserts headings and
load-bearing key phrases, not whole-file bytes.
"""
import re
from pathlib import Path

_repo_root = Path(__file__).resolve().parents[2]
if not (_repo_root / "skills-manifest.json").is_file():  # an installed skill has no adversarial-review beside it
    print("skip: adversarial-review not beside this skill")
    raise SystemExit(0)

doc = (_repo_root / "adversarial-review" / "SKILL.md").read_text(encoding="utf-8")


def section(heading):
    """Body of the first heading line containing `heading`, up to the next heading of the same or higher level."""
    m = re.search(rf"^(#+) [^\n]*{re.escape(heading)}[^\n]*\n", doc, re.M)
    assert m, f"missing section: {heading}"
    level = len(m.group(1))
    rest = doc[m.end():]
    nxt = re.search(rf"^#{{1,{level}}} ", rest, re.M)
    return (rest[:nxt.start()] if nxt else rest).lower()


def has(text, *phrases):
    for p in phrases:
        assert p.lower() in text, f"missing phrase: {p!r}"


# (a) one primary, chosen by the fallback chain
order = section("Reviewer order")
has(order, "one primary independent reviewer per round", "fallback chain", "never runs in the same round")

# (b) batching: one list, one push per round
batch = section("Batched findings")
has(batch, "posted once as inline threads", "one push per round")

# (c) blocking severity needs a requirement or a concrete failure
sev = section("Severity and convergence")
has(sev, "must name a violated requirement or a concrete failure", "cited by path", "does not block")

# (d)+(f) design reset: three outcomes, not a waiver, dispositions on the current head, owner approval for (c)
reset = section("DESIGN RESET")
has(reset, "simplify", "split", "change the requirement", "not a waiver", "p0/p1 still block")
has(reset, "every outstanding p0/p1", "recorded disposition", "current head",
    "written approval of the owner", "never remove or weaken a security, merge-gate or contract requirement")

# (e) security pass: specialist concurrent, advisory, enforced half is the scanner lane, not-covered when absent
sec = section("Security pass")
has(sec, "nevar-security-review", "advisory evidence", "security scan lane", "enforced half",
    'never reports "security clean"',
    "not covered")

# (g) the two apparent exceptions are named
has(order, "plan / spec prs", "first-head review", "join the first round's batch", "never counted as the primary of a later round")
has(section("Plan / spec PRs"), "exception to \"one primary reviewer per round\"", "two sequential rounds")

# The old cap and the new reset cannot coexist: strings are built from fragments so a repo-wide grep for the
# old wording does not match this file.
for frag in ("simplify " + "or plan", "third " + "P0/P1 in the same area"):
    assert frag.lower() not in doc.lower(), f"stale cap wording present: {frag!r}"

print("ok")
