# Upstream

Vendored from a third-party repository. Credit for this skill belongs to its author.

| | |
|---|---|
| Author | Terry Nyberg ([Terryc21](https://github.com/Terryc21)) |
| Repository | [https://github.com/Terryc21/ui-enhancer](https://github.com/Terryc21/ui-enhancer) |
| Commit | `5dbeb0a6a68c347c2f359a6f8fa91ebd743f184a` |
| License | Apache-2.0 (see `LICENSE`, `NOTICE`) |
| Copyright holder | Terry Nyberg / Coffee & Code LLC |
| Date vendored | 2026-12-08 |
| Modified | yes (listed below) |

## Modifications

- SKILL.md frontmatter: removed the trailing YAML comment from the `version:` line, which aec's version parser cannot read. Upstream's line was `version: 4.0.0  # standalone repo; renamed from ui-enhancer-radar (was 3.6.0 in radar-suite)`; the version is unchanged.
- Added byte-identical copies of the mirror-root `LICENSE`, `NOTICE` and `UPSTREAM.md` inside `skills/ui-enhancer/`. `aec install skill` installs only the skill directory, so the license text (Apache-2.0 4(a)), the NOTICE (4(d)) and this modification notice (4(b)) must be inside it to ship with the skill.

## Notes

Apache-2.0 section 4(b): the modified `SKILL.md` keeps its upstream bytes apart from the changes named above and carries no in-file notice. A copy of this file ships inside the skill directory (see the last entry under Modifications), and is the prominent modification notice.

Vendored test suites are kept as published but CI in this repo does not run them.

Files are copied byte-for-byte from the commit above, minus the upstream `.github/`, `.claude-plugin/` and `.DS_Store` files, which this repo does not use (unforget keeps `.claude-plugin/`, see Notes). Each change to this skill needs a new `Skill review:` line in the PR body (see CONTRIBUTING.md).
