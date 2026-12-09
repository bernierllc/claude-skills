# Changelog

## 4.0.0 (12/07/2026)

First release as a standalone repo.

- **Renamed** from `ui-enhancer-radar` to `ui-enhancer`. The command is now `/ui-enhancer`; the old `/ui-enhancer-radar` name no longer
  exists in this plugin.
- **Moved** out of [radar-suite](https://github.com/Terryc21/radar-suite), which is archived. Git
  history for the skill folder came along, so `git log` shows its full past.
- **Self-contained:** the shared protocol file is now `core.md` (was `radar-suite-core.md`), and
  the axis classification framework the skill applies before reporting is bundled under
  `references/` instead of living in a separate skill.
- **Unchanged on disk:** the skill still reads and writes `.agents/ui-enhancer-radar/` and `.radar-suite/` in your
  project, so earlier results, profiles and ledgers carry over.
- No change to what the skill checks. Content matches ui-enhancer-radar 3.6.0 in radar-suite.

Earlier history: see radar-suite's
[CHANGELOG](https://github.com/Terryc21/radar-suite/blob/main/CHANGELOG.md).
