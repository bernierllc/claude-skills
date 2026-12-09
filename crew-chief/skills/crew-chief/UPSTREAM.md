# Upstream

Vendored from a third-party repository. Credit for this skill belongs to its author.

| | |
|---|---|
| Author | Terry Nyberg ([Terryc21](https://github.com/Terryc21)) |
| Repository | [https://github.com/Terryc21/crew-chief](https://github.com/Terryc21/crew-chief) |
| Commit | `64bcc4fd2f740af96d1035a5c3c4dc8026e8fc70` |
| License | Apache-2.0 (see `LICENSE`) |
| Copyright holder | Terry Nyberg |
| Date vendored | 2026-12-08 |
| Modified | yes (listed below) |

## Modifications

- SKILL.md frontmatter: added top-level `version: 1.0.2` (top entry of upstream CHANGELOG.md) and `author`, and a `dependencies:` block declaring `carry-on` (this repo's frontmatter convention).
- Upstream's README.md install steps and links that point at the bundled `skills/carry-on/` do not apply here; README.md is left as published.
- Removed the bundled copy of carry-on (`skills/carry-on/`), `carry-on.lock.json`, `tools/sync_carry_on.py` and `tests/test_carry_on_sync.py`. carry-on is vendored once, as its own skill in this repo, and a second SKILL.md named `carry-on` would break this repo's manifest and README checks. The bundled copy was byte-identical to upstream carry-on at the lock's recorded commit 6077fb67 (synced 2026-12-06); the carry-on vendored here is newer (71262f3).
- crew-chief depends on the `carry-on` skill in this repo; install both.
- Added byte-identical copies of the mirror-root `LICENSE` and `UPSTREAM.md` inside `skills/crew-chief/`. `aec install skill` installs only the skill directory, so the license text (Apache-2.0 4(a)), the NOTICE (4(d)) and this modification notice (4(b)) must be inside it to ship with the skill.

## Notes

Security: `skills/crew-chief/scripts/build_slot.py` (about lines 324 and 359) runs the configured `gate_command` and the `BUILD_SLOT_PRESSURE_CMD` environment variable with `shell=True`. A cloned repository's `.claude/crew-chief.json` can therefore make `/crew-chief` execute arbitrary shell commands. Read that file before running `/crew-chief` in a repository you did not write.

Apache-2.0 section 4(b): the modified `SKILL.md` keeps its upstream bytes apart from the changes named above and carries no in-file notice. A copy of this file ships inside the skill directory, next to the `SKILL.md` (see below), and is the prominent modification notice.

Vendored test suites are kept as published but CI in this repo does not run them.

Files are copied byte-for-byte from the commit above, minus the upstream `.github/`, `.claude-plugin/` and `.DS_Store` files, which this repo does not use (unforget keeps `.claude-plugin/`, see Notes). Each change to this skill needs a new `Skill review:` line in the PR body (see CONTRIBUTING.md).
