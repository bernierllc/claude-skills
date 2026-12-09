# Upstream

Vendored from a third-party repository. Credit for this skill belongs to its author.

| | |
|---|---|
| Author | Terry Nyberg ([Terryc21](https://github.com/Terryc21)) |
| Repository | [https://github.com/Terryc21/prompter](https://github.com/Terryc21/prompter) |
| Commit | `aad294528b8a67e84cdff8611c8f5211ba000adb` |
| License | Apache-2.0 (see `LICENSE`, `NOTICE`) |
| Copyright holder | Terry Nyberg / Coffee & Code LLC |
| Date vendored | 2026-12-08 |
| Modified | no |

## Notes

Deviation: upstream documents installing this as a Claude Code plugin (plugin install steps and plugin-namespaced slash commands). Those do not apply here: the `.claude-plugin` manifests are not vendored, and the skill installs through `aec install skill`.

Vendored test suites are kept as published but CI in this repo does not run them.

Files are copied byte-for-byte from the commit above, minus the upstream `.github/`, `.claude-plugin/` and `.DS_Store` files, which this repo does not use (unforget keeps `.claude-plugin/`, see Notes). Each change to this skill needs a new `Skill review:` line in the PR body (see CONTRIBUTING.md).
