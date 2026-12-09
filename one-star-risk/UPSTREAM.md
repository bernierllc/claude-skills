# Upstream

Vendored from a third-party repository. Credit for this skill belongs to its author.

| | |
|---|---|
| Author | Terry Nyberg ([Terryc21](https://github.com/Terryc21)) |
| Repository | [https://github.com/Terryc21/one-star-risk](https://github.com/Terryc21/one-star-risk) |
| Commit | `803e80ec10f5124494b2b1752d07100ab6a684f6` |
| License | Apache-2.0 (see `LICENSE`) |
| Copyright holder | Terry Nyberg |
| Date vendored | 2026-12-08 |
| Modified | yes (listed below) |

## Modifications

- SKILL.md frontmatter: added top-level `author`. No other file differs from upstream.
- Added byte-identical copies of the mirror-root `LICENSE` and `UPSTREAM.md` inside `skills/one-star-risk/`. `aec install skill` installs only the skill directory, so the license text (Apache-2.0 4(a)), the NOTICE (4(d)) and this modification notice (4(b)) must be inside it to ship with the skill.

## Notes

Apache-2.0 section 4(b): the modified `SKILL.md` keeps its upstream bytes apart from the changes named above and carries no in-file notice. A copy of this file ships inside the skill directory, next to the `SKILL.md` (see below), and is the prominent modification notice.

Vendored test suites are kept as published but CI in this repo does not run them.

Files are copied byte-for-byte from the commit above, minus the upstream `.github/`, `.claude-plugin/` and `.DS_Store` files, which this repo does not use (unforget keeps `.claude-plugin/`, see Notes). Each change to this skill needs a new `Skill review:` line in the PR body (see CONTRIBUTING.md).
