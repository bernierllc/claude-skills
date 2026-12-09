# Upstream

Vendored from a third-party repository. Credit for this skill belongs to its author.

| | |
|---|---|
| Author | Terry Nyberg ([Terryc21](https://github.com/Terryc21)) |
| Repository | [https://github.com/Terryc21/bug-echo](https://github.com/Terryc21/bug-echo) |
| Commit | `f4da97fb775e5f1b733d83c5bcccfc22feaf87b1` |
| License | Apache-2.0 (see `LICENSE`, `NOTICE`) |
| Copyright holder | Terry Nyberg / Coffee & Code LLC |
| Date vendored | 2026-12-08 |
| Modified | yes (listed below) |

## Modifications

- SKILL.md frontmatter: added top-level `version: 1.8.1` and `author` (upstream keeps them only under `metadata:`). No other file differs from upstream.
- Added byte-identical copies of the mirror-root `LICENSE`, `NOTICE` and `UPSTREAM.md` inside `skills/bug-echo/`. `aec install skill` installs only the skill directory, so the license text (Apache-2.0 4(a)), the NOTICE (4(d)) and this modification notice (4(b)) must be inside it to ship with the skill.

## Notes

Deviation: upstream documents installing this as a Claude Code plugin (plugin install steps and plugin-namespaced slash commands). Those do not apply here: the `.claude-plugin` manifests are not vendored, and the skill installs through `aec install skill`.

Apache-2.0 section 4(b): the modified `SKILL.md` keeps its upstream bytes apart from the changes named above and carries no in-file notice. A copy of this file ships inside the skill directory (see the last entry under Modifications), and is the prominent modification notice.

Vendored test suites are kept as published but CI in this repo does not run them.

Files are copied byte-for-byte from the commit above, minus the upstream `.github/`, `.claude-plugin/` and `.DS_Store` files, which this repo does not use (unforget keeps `.claude-plugin/`, see Notes). Each change to this skill needs a new `Skill review:` line in the PR body (see CONTRIBUTING.md).
