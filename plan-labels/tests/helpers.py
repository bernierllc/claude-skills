"""Shared helpers: real temporary git repos and the multi-file plan layouts the check must accept."""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
import textwrap
from pathlib import Path

SKILL = Path(__file__).resolve().parents[1]
CHECK = SKILL / "scripts" / "check-plan-labels.py"
INSTALL = SKILL / "scripts" / "install-workflow.py"
GIT_ENV = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.com", "GIT_COMMITTER_NAME": "t",
           "GIT_COMMITTER_EMAIL": "t@example.com", "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"}


def plan(status="approved", owner="docs-team", body="# A plan\n", extra=""):
    return f"---\nstatus: {status}\nowner: {owner}\n{extra}---\n\n{body}"


# Every layout here must check clean. Each is a dict of path -> content.
LAYOUTS = {
    "plans-multi-file": {
        "plans/ROADMAP.md": "# Roadmap\n\n- [Billing](billing/overview.md): retries\n"
                            "- [Old](completed/2025-old.md): shipped\n\n## Future\n\n- [Search](search.md): parked\n",
        "plans/billing/overview.md": plan(body="# Billing\n\nSee [the API](api-spec.md) and [notes](data-notes.md) "
                                               "and [inventory](routes-inventory.md) and [terms](glossary.md).\n\n## Step 2: export (Future)\n"),
        "plans/billing/api-spec.md": "# API spec\n\nStatus: draft, Tier 1 customers first\n",
        "plans/billing/data-notes.md": "# Notes\n",
        "plans/billing/routes-inventory.md": "# Inventory\n",
        "plans/billing/glossary.md": "---\nkind: reference\n---\n\n# Glossary\n",
        "plans/completed/2025-old.md": plan(status="done", body="# Old\n\n- [x] shipped\n\n```\n- [ ] in a fence\n```\n"),
        "plans/search.md": plan(status="future"),
        "plans/archive/junk.md": "no frontmatter, Later, Tier 3\n",
        "plans/README.md": "# About plans\n\nLater we may move these.\n",
    },
    "dot-plans": {
        ".plans/ROADMAP.md": "# Roadmap\n\n- [One](one.md): first\n",
        ".plans/one.md": plan(),
    },
    "docs-and-packages": {
        "docs/team/plans/ROADMAP.md": "# Team roadmap\n\n1. [Docs plan](a.md): first\n",
        "docs/team/plans/a.md": plan(),
        "packages/core/plans/ROADMAP.md": "# Core\n\n- [Core plan](deep/b.md)\n",
        "packages/core/plans/deep/b.md": plan(owner="core-team"),
        "plans/ROADMAP.md": "# Root\n\n- [Root plan](c.md)\n",
        "plans/c.md": plan(),
    },
    "root-roadmap-fallback": {
        "plans/ROADMAP.md": "# Root\n\n- [Nested](sub/x.md)\n",
        "plans/sub/x.md": plan(),
    },
}


class Repo:
    """A throwaway git repo with one initial commit (so HEAD exists)."""

    def __init__(self, files: dict[str, str] | None = None, commit: bool = True):
        self.dir = Path(tempfile.mkdtemp(prefix="plan-labels-test-"))
        self.git("init", "-q", "-b", "main")
        self.write({"README.md": "repo\n", **(files or {})})
        if commit:
            self.git("add", "-A")
            self.git("commit", "-q", "-m", "init")

    def close(self) -> None:
        for d, dirs, _ in os.walk(self.dir):  # undo any chmod 000 so cleanup can descend
            for x in dirs:
                os.chmod(os.path.join(d, x), 0o755)
        shutil.rmtree(self.dir, ignore_errors=True)

    def write(self, files: dict[str, str]) -> None:
        for rel, content in files.items():
            p = self.dir / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(textwrap.dedent(content) if content.startswith("\n") else content)

    def git(self, *args: str, check: bool = True) -> subprocess.CompletedProcess:
        p = subprocess.run(["git", *args], cwd=self.dir, env=GIT_ENV, capture_output=True, text=True)
        if check and p.returncode != 0:
            raise AssertionError(f"git {' '.join(args)}: {p.stderr}")
        return p

    def check(self, *args: str, env: dict | None = None) -> subprocess.CompletedProcess:
        return subprocess.run([sys.executable, "-B", str(CHECK), *args], cwd=self.dir, capture_output=True, text=True,
                              env=env or GIT_ENV)

    def install(self, *args: str) -> subprocess.CompletedProcess:
        return subprocess.run([sys.executable, "-B", str(INSTALL), *args], cwd=self.dir, capture_output=True, text=True,
                              env=GIT_ENV)
