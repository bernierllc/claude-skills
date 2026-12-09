# Upstream

Vendored from a third-party repository. Credit for this skill belongs to its author.

| | |
|---|---|
| Author | Terry Nyberg ([Terryc21](https://github.com/Terryc21)) |
| Repository | [https://github.com/Terryc21/sitrep](https://github.com/Terryc21/sitrep) |
| Commit | `f3162bcc7cb966902c0cf352ba4c46876db449fd` |
| License | Apache-2.0 (see `LICENSE`, `NOTICE`) |
| Copyright holder | Terry Nyberg / Coffee & Code LLC |
| Date vendored | 2026-12-08 |
| Modified | no |

## Notes

Five skills (`generate-tests`, `plain-talk`, `release-prep`, `safe-refactor`, `tech-talk`). Upstream marks all five RETIRED, not maintained. They are vendored as published, for reference only: a `RETIRED` marker file at `sitrep/RETIRED` leaves them out of `skills-manifest.json` and the README install list, so `aec` does not offer them.

Vendored test suites are kept as published but CI in this repo does not run them.

Files are copied byte-for-byte from the commit above, minus the upstream `.github/`, `.claude-plugin/` and `.DS_Store` files, which this repo does not use (unforget keeps `.claude-plugin/`, see Notes). Each change to this skill needs a new `Skill review:` line in the PR body (see CONTRIBUTING.md).
