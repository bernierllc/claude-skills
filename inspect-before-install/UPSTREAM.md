# Upstream

Vendored from a third-party repository. Credit for this skill belongs to its author.

| | |
|---|---|
| Author | Terry Nyberg ([Terryc21](https://github.com/Terryc21)) |
| Repository | [https://github.com/Terryc21/inspect-before-install](https://github.com/Terryc21/inspect-before-install) |
| Commit | `a71bac9795a59a361363fd660e6eb33d27f2a2c1` |
| License | MIT (see `LICENSE`) |
| Copyright holder | Terry Nyberg |
| Date vendored | 2026-12-08 |
| Modified | yes (listed below) |

## Modifications

- SKILL.md frontmatter: added top-level `version: 1.0.0` (upstream publishes none; 1.0.0 is a placeholder chosen by this repo) and `author`. No other file differs from upstream.

## Notes

Warning: `install.sh` deletes and recreates its own `references/` and `examples/` directories (about lines 17-27). Run from an `aec`-installed copy, it deletes that copy's own files. Do not run `install.sh` or `uninstall.sh` from an installed copy; install with `aec install skill`.

Vendored test suites are kept as published but CI in this repo does not run them.

Files are copied byte-for-byte from the commit above, minus the upstream `.github/`, `.claude-plugin/` and `.DS_Store` files, which this repo does not use (unforget keeps `.claude-plugin/`, see Notes). Each change to this skill needs a new `Skill review:` line in the PR body (see CONTRIBUTING.md).
