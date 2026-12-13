"""Rule: the skill is generic. No person, organization, team-role or tracker vocabulary on any shipped surface, and
an ask URL must be a direct issue URL (a comment URL, such as one on a shared log, is refused before any lookup)."""
import os
import re

from guardlib import ASK_URL, WRAP, N, FIX, calls, check, reset_calls

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
VOCAB = re.compile(r"bernier|nevar|\bmatt\b|mattbernier|traffic[ -]?cop|program[ -]?cop|ack[ -]?log|platform[ -_]?ops"
                   r"|\botto\b|notion|\bpoa\b|\bcop\b|/Users/|/home/", re.I)


def shipped_files():
    for base, dirs, files in os.walk(ROOT):
        dirs[:] = [d for d in dirs if d not in ("__pycache__", ".pytest_cache")]
        for f in files:
            if f == os.path.basename(__file__) or f.endswith(".pyc"):
                continue
            yield os.path.join(base, f)


def test_no_maintainer_vocabulary_on_any_shipped_surface():
    hits = []
    for path in shipped_files():
        with open(path, encoding="utf-8") as f:
            for n, line in enumerate(f, 1):
                if VOCAB.search(line):
                    hits.append(f"{os.path.relpath(path, ROOT)}:{n}: {line.strip()[:80]}")
    assert hits == []


def test_comment_url_on_a_log_issue_is_refused_before_any_lookup():
    reset_calls()
    cmd = f"{WRAP}gh api -X POST {N}/rulesets --input {FIX}/rs.json # ask: {ASK_URL}#issuecomment-123456"
    assert check(cmd)
    assert calls() == []
