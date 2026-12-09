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
| Modified | yes (listed below) |

## Modifications

- Added byte-identical copies of the mirror-root `LICENSE`, `NOTICE` and `UPSTREAM.md` inside `skills/prompter/`. `aec install skill` installs only the skill directory, so the license text (Apache-2.0 4(a)), the NOTICE (4(d)) and this modification notice (4(b)) must be inside it to ship with the skill.

## Notes

Deviation: upstream documents installing this as a Claude Code plugin (plugin install steps and plugin-namespaced slash commands). Those do not apply here: the `.claude-plugin` manifests are not vendored, and the skill installs through `aec install skill`.

Vendored test suites are kept as published but CI in this repo does not run them.

Files are copied byte-for-byte from the commit above, minus the upstream `.github/`, `.claude-plugin/` and `.DS_Store` files, which this repo does not use (unforget keeps `.claude-plugin/`, see Notes). Each change to this skill needs a new `Skill review:` line in the PR body (see CONTRIBUTING.md).
