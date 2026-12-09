# Upstream

Vendored from a third-party repository. Credit for this skill belongs to its author.

| | |
|---|---|
| Author | Terry Nyberg ([Terryc21](https://github.com/Terryc21)) |
| Repository | [https://github.com/Terryc21/workflow-audit](https://github.com/Terryc21/workflow-audit) |
| Commit | `8f3022b3d5e392ee388dbc7140468870f4ddc790` |
| License | Apache-2.0 (see `LICENSE`, `NOTICE`) |
| Copyright holder | Terry Nyberg / Coffee & Code LLC |
| Date vendored | 2026-12-08 |
| Modified | yes (listed below) |

## Modifications

- Added byte-identical copies of the mirror-root `LICENSE`, `NOTICE` and `UPSTREAM.md` inside `skills/workflow-audit/`, `skills/plan/`. `aec install skill` installs only the skill directory, so the license text (Apache-2.0 4(a)), the NOTICE (4(d)) and this modification notice (4(b)) must be inside it to ship with the skill.

## Notes

Two skills: `workflow-audit` and `plan`.

Risk: the `plan` skill's frontmatter `name` is `plan`, which collides with other skills named plan and with the built-in `/plan` command. It cannot be namespaced without editing upstream bytes (the name comes from the `name:` line in `skills/plan/SKILL.md`), so it is vendored as published. If the collision bites, change that one line and record it under Modifications.

Vendored test suites are kept as published but CI in this repo does not run them.

Files are copied byte-for-byte from the commit above, minus the upstream `.github/`, `.claude-plugin/` and `.DS_Store` files, which this repo does not use (unforget keeps `.claude-plugin/`, see Notes). Each change to this skill needs a new `Skill review:` line in the PR body (see CONTRIBUTING.md).
