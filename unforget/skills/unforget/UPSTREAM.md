# Upstream

Vendored from a third-party repository. Credit for this skill belongs to its author.

| | |
|---|---|
| Author | Terry Nyberg ([Terryc21](https://github.com/Terryc21)) |
| Repository | [https://github.com/Terryc21/unforget](https://github.com/Terryc21/unforget) |
| Commit | `42b5003e6044271da8654685db00887a9ffd7bf2` |
| License | Apache-2.0 (see `LICENSE`) |
| Copyright holder | Terry Nyberg |
| Date vendored | 2026-12-08 |
| Modified | yes (listed below) |

## Modifications

- SKILL.md frontmatter: added top-level `version: 2.16.0` (matches upstream's `metadata.version`) and `author`. No other file differs from upstream.
- Added byte-identical copies of the mirror-root `LICENSE` and `UPSTREAM.md` inside `skills/unforget/`. `aec install skill` installs only the skill directory, so the license text (Apache-2.0 4(a)), the NOTICE (4(d)) and this modification notice (4(b)) must be inside it to ship with the skill.

## Notes

Restored `.claude-plugin/` (`icon.png`, `marketplace.json`, `plugin.json`, `verify-manifest.sh`) although other mirrors drop it, because `tests/run.sh` (line 311) calls `.claude-plugin/verify-manifest.sh`, and the runner fails without it. The directory sits outside the skill directory, so `aec` does not install it. Deviation: plugin install steps and plugin-namespaced slash commands in upstream's docs do not apply here; the skill installs through `aec install skill`.

Apache-2.0 section 4(b): the modified `SKILL.md` keeps its upstream bytes apart from the changes named above and carries no in-file notice. A copy of this file ships inside the skill directory, next to the `SKILL.md` (see below), and is the prominent modification notice.

Vendored test suites are kept as published but CI in this repo does not run them.

Files are copied byte-for-byte from the commit above, minus the upstream `.github/`, `.claude-plugin/` and `.DS_Store` files, which this repo does not use (unforget keeps `.claude-plugin/`, see Notes). Each change to this skill needs a new `Skill review:` line in the PR body (see CONTRIBUTING.md).
