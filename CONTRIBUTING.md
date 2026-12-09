# Contributing to Bernier LLC Skills

Thank you for your interest in contributing to our skills repository! This document provides guidelines for contributing new skills or improvements to existing ones.

## Getting Started

### Prerequisites

- Familiarity with Claude and how skills work
- Understanding of the specific domain your skill addresses
- Basic knowledge of Markdown and YAML frontmatter

### Repository Structure

```
/
├── document-skills/     # Document creation and editing skills
├── example-skills/      # Other example skills (art, design, dev, etc.)
├── LICENSE             # Apache 2.0 license
└── README.md           # Main repository documentation
```

## How to Contribute

### 1. Fork the Repository

Fork `bernierllc/skills` to your own GitHub account.

### 2. Create a Branch

```bash
git checkout -b feature/your-skill-name
```

### 3. Add Your Skill

Create a new directory for your skill with at minimum a `SKILL.md` file:

```
your-skill-name/
├── SKILL.md           # Required: Main skill instructions
├── README.md          # Optional but recommended: Usage documentation
├── examples/          # Optional: Example scripts or usage
└── scripts/           # Optional: Supporting code/scripts
```

### 4. Write Your SKILL.md

Every skill must have a `SKILL.md` file with proper YAML frontmatter:

```markdown
---
name: your-skill-name
description: "Clear, complete description of what this skill does and when to use it"
version: 1.0.0
author: Your Name or Organization
---

# Your Skill Name

[Detailed instructions for Claude to follow]

## When to Use This Skill

[Clear guidance on when this skill should be activated]

## Core Workflow

[Step-by-step instructions]

## Examples

[Concrete examples of usage]
```

### Declaring Dependencies on Other Skills

If your skill consumes output produced by another skill in this repo, declare it in frontmatter so installers (e.g., AEC) can resolve it at install time:

```yaml
---
name: your-skill
version: 1.0.0
description: ...
dependencies:
  skills:
    - name: upstream-skill
      min_version: "3.3.0"
      reason: "Reads output produced by this skill"
---
```

Rules:

- `name` must match an installable skill exactly.
- `min_version` is the lowest semver your skill works against — bump it when you start relying on a newer feature of the upstream skill.
- `reason` is required and is shown to the user during install approval. Keep it specific.
- Declarations are informational on platforms without a resolver. Always pair them with a runtime preflight (see `playwright-test-generator/scripts/preflight.sh` for the pattern) so missing dependencies fail clearly at run time too.

### Versioning

Every skill carries a semantic version (`MAJOR.MINOR.PATCH`) in its SKILL.md frontmatter. Any PR that modifies a skill must bump its version:

- **PATCH** (e.g., 1.0.0 → 1.0.1): Bug fixes, typo corrections, minor clarifications
- **MINOR** (e.g., 1.0.0 → 1.1.0): New capabilities, additional examples, expanded instructions
- **MAJOR** (e.g., 1.0.0 → 2.0.0): Breaking changes to the skill's interface or behavior

If your skill has a `hooks.json` alongside `SKILL.md`, the `version` field in `hooks.json` must match the `version` in `SKILL.md`. A repo pre-commit hook enforces this — install it once per clone:

```bash
scripts/install-hooks.sh
```

That sets `core.hooksPath` to `.githooks/`, which runs `scripts/check-hook-versions.py` before each commit and blocks any mismatch.

CI enforces the rest on every PR (`.github/workflows/ci.yml`):

- **Version bump** — `scripts/check-version-bumps.py` fails if any file inside a skill directory changed (not just `SKILL.md`: `aec` installs the whole directory and upgrades on the version) while its `SKILL.md` version did not go up. Run it locally with `python3 scripts/check-version-bumps.py origin/main`.
- **Manifest** — after bumping, run `python3 scripts/generate-manifest.py` and commit `skills-manifest.json`; CI runs it with `--check`.
- **Script tests** — `python3 -m unittest discover -s scripts -p 'test_*.py'` and the `playwright-test-generator/scripts` vitest suite.
- **Skill review** — `scripts/check-skill-review.py` fails a PR that adds or changes a skill without a `Skill review:` line for it in the PR body (see below).

### Skill review

Every PR that adds or changes a skill (including the first import of a vendored one) is reviewed with [skill-reviewer](skill-reviewer/skills/skill-reviewer/SKILL.md) before it merges. The reviewer is LLM-driven, so CI cannot run it; CI checks that you did.

1. Install `skill-reviewer`, then run `/skill-reviewer review <path to the skill directory>` for each skill the PR touches. The default (full) lens is fine. `--second-opinion` adds an independent reconciliation pass; it costs more and is optional.
2. Read the report. It is a report, not an edit: skill-reviewer never changes your files. Fix what you agree with, or record what you defer (an issue or a plan file).
3. Put one line per skill in the PR body's `## Review` section, shaped like review-gate's `Fallback review:` line. `<skill>` is the SKILL.md `name`, the commit is the full 40-hex SHA you reviewed, and the verdict is `clean`, `findings fixed` or `findings tracked`:

```
Skill review: <skill> on <40-hex commit> — verdict: <clean|findings fixed|findings tracked>
```

The `## Review` section takes plain prose lines only (no backticks, brackets or list markers), so write the lines bare, exactly as above. A line stays valid while that skill's directory is unchanged since the commit it names, ignoring `UPSTREAM.md`, `LICENSE` and `NOTICE` directly inside it; so an unrelated push or a provenance edit does not need a new line, and any other edit to the skill does. `README.md` and `CHANGELOG.md` inside a skill directory are not exempt, because `SKILL.md` can tell the model to read them.

Scope: the review covers the skill directory, meaning the deepest directory holding a `SKILL.md`, because that is what `aec install skill` copies and a user runs. Files outside it, such as the `tests/`, `fixtures/` and plugin manifests at the root of a vendored mirror, are not covered, and a PR touching only those needs no line. If a `SKILL.md` sends the model to a file outside its own directory, move that file in.

Check locally with `python3 scripts/check-skill-review.py origin/main <head sha> <body file>`. CI reads the PR body when the job starts and has no `edited` trigger (it would re-run the paid macOS job), so after editing the body, re-run the job. CI runs the copy of the script the PR itself carries; the merge review is the backstop against a PR editing its own check.

### Vendored skills

A skill copied from another author's repository keeps that author's files unchanged, plus an `UPSTREAM.md` (source URL, commit, license, copyright holder, date, and whether it was modified), the upstream `LICENSE`/`NOTICE`, an entry in `THIRD_PARTY_NOTICES.md` and credit in the README. Any edit to an upstream file is listed in `UPSTREAM.md` and in the PR. Vendored test suites are kept but CI does not run them. A mirror its author no longer maintains gets a `RETIRED` marker file at the mirror root: its skills stay in the tree for reference but are left out of `skills-manifest.json` and the README skill list, so `aec` does not offer them. If upstream's SKILL.md lacks the `version` or `author` this repo's lint needs, add only those frontmatter lines.

### 5. Test Your Skill

Before submitting:

- Test the skill in Claude Code or Claude.ai
- Verify all instructions are clear and work as intended
- Check that examples are accurate and helpful
- Ensure documentation is complete

### 6. Submit a Pull Request

1. Commit your changes with clear, descriptive messages
2. Push to your fork
3. Create a Pull Request to `bernierllc/skills`
4. Describe what your skill does and why it's useful

## Skill Guidelines

### Quality Standards

**Clear Instructions**
- Write instructions as if explaining to someone unfamiliar with the domain
- Use specific, actionable language
- Avoid ambiguity

**Good Examples**
- Provide concrete examples of inputs and expected outputs
- Show edge cases and how to handle them
- Include both simple and complex scenarios

**Documentation**
- Include a README.md explaining setup and usage
- Document any dependencies or requirements
- Provide troubleshooting guidance

### Skill Design Principles

1. **Single Responsibility**: Each skill should focus on one well-defined task
2. **Composability**: Skills should work well with other skills
3. **Maintainability**: Write clear, well-organized instructions
4. **Robustness**: Handle edge cases and provide clear error guidance

### What Makes a Good Skill

✅ **Good:**
- Solves a specific, well-defined problem
- Has clear activation criteria
- Includes comprehensive examples
- Documents dependencies
- Provides troubleshooting guidance

❌ **Avoid:**
- Overly broad, vague instructions
- Unclear when the skill should activate
- Missing examples or documentation
- Undocumented dependencies
- No error handling guidance

## Code of Conduct

### Our Standards

- Be respectful and inclusive
- Provide constructive feedback
- Focus on what is best for the community
- Show empathy towards other contributors

### Unacceptable Behavior

- Harassment or discriminatory language
- Personal attacks or trolling
- Publishing others' private information
- Other conduct that could be considered inappropriate

## Licensing

By contributing to this repository, you agree that your contributions will be licensed under the Apache License 2.0.

## Questions?

If you have questions about contributing, feel free to:
- Open an issue for discussion
- Review existing skills for examples
- Check the main README for more information

## Recognition

Contributors will be recognized in commit messages and pull request acknowledgments. Significant contributions may be highlighted in release notes.

Thank you for helping improve Claude skills!

---

**Bernier LLC**
Skills Repository Maintainers
