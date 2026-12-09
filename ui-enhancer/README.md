# ui-enhancer

![Last commit](https://img.shields.io/github/last-commit/Terryc21/ui-enhancer) ![Stars](https://img.shields.io/github/stars/Terryc21/ui-enhancer?style=flat) ![License](https://img.shields.io/github/license/Terryc21/ui-enhancer) ![Claude Code Plugin](https://img.shields.io/badge/Claude%20Code-Plugin-blueviolet)

**A screen-by-screen review of a SwiftUI view: what it looks like, and the code behind it.**

ui-enhancer is a Claude Code skill. Point it at one view. It asks what matters on that screen and
what must not change, looks at a screenshot alongside the code, and reports problems across 14
domains: spacing, hierarchy, density, color, dark mode, accessibility, Apple's Human Interface
Guidelines, and a few iPad traps that pass every simulator check. You approve each change before it
is made, and every change can be reverted.

> **Formerly `ui-enhancer-radar`.** This skill lived in
> [radar-suite](https://github.com/Terryc21/radar-suite), which is now archived. The command is now
> `/ui-enhancer`. It still keeps its view and color profiles in `.agents/ui-enhancer-radar/` and its
> ledger in `.radar-suite/`, so earlier results carry over.

## What it checks

- **Layout and hierarchy:** wasted space, competing focal points, crowded or sparse sections, and
  elements that could be combined
- **Color:** an inventory of every color in use, flat or inconsistent palettes, and contrast, checked
  against a color profile it builds for your project
- **Accessibility and HIG:** VoiceOver labels, Dynamic Type, tap target size, platform conventions
- **Dark mode, performance, and your design system**
- **Three iPad traps:**
  - a `.sheet(...)` that opens too small because the caller never set its size
  - a plain-style button with a trailing chevron in a Form or List, where only the label is tappable
  - a menu-style `Picker` in a custom container whose menu never opens

Before reporting, it checks findings across similar views so one fix can be applied everywhere it
belongs.

## Install

Two commands in Claude Code, run one at a time:

```
/plugin marketplace add Terryc21/ui-enhancer
```

```
/plugin install ui-enhancer@ui-enhancer
```

Then, in any SwiftUI project:

```
/ui-enhancer
```

When it asks what to audit, name a single view to keep the first run short. To run one domain only,
name it, for example `/ui-enhancer color` or `/ui-enhancer ipad-sheets`. `/ui-enhancer help` lists
every command.

**Moving from radar-suite:** run `/plugin uninstall radar-suite`, then the two commands above.

## How a run goes

1. **Design intent:** a short interview about which elements are untouchable and how bold the
   changes may be.
2. **Visual check:** it needs to see the view (a screenshot you provide, or one captured from the
   running simulator) before it proposes anything.
3. **Findings:** each one rated by severity and effort, with the file and line it applies to.
4. **Apply, one at a time:** you pick what to change; each change is checkpointed, and
   `/ui-enhancer revert` undoes everything back to the last checkpoint.

## Honest limits

- It reviews one view at a time. Whole-app navigation is a different job; see
  [workflow-audit](https://github.com/Terryc21/workflow-audit).
- Visual judgment is advisory. It pushes back when a request conflicts with the design system or the
  HIG, but the final call is yours.
- It cannot see behavior that only appears on a specific device or OS version. Check those on the
  device.

## Privacy

ui-enhancer has no server, no accounts and no telemetry, and sends nothing to its author. It reads
source files and screenshots in the project you point it at and writes its reports inside that
project. What you ask it to read is processed by Claude in your own session, under your own
Anthropic terms.

## Related skills

- [**time-bomb**](https://github.com/Terryc21/time-bomb): Swift code that crashes on aged data, the
  other skill split out of radar-suite
- [**workflow-audit**](https://github.com/Terryc21/workflow-audit): trace SwiftUI user flows
- [**bug-prospector**](https://github.com/Terryc21/bug-prospector): hunt for bugs before a release
- [**bug-echo**](https://github.com/Terryc21/bug-echo): find the same bug elsewhere after a fix
- [**unforget**](https://github.com/Terryc21/unforget): a one-file list of deferred work
- [**prompter**](https://github.com/Terryc21/prompter): rewrite prompts before running them
- [**skill-reviewer**](https://github.com/Terryc21/skill-reviewer): candid reviews of other skills
- [**tutorial-creator**](https://github.com/Terryc21/tutorial-creator): lessons from your own code

## License

Apache 2.0. See [LICENSE](LICENSE) and [NOTICE](NOTICE).

## Author

Terry Nyberg, [Coffee & Code LLC](https://stuffolio.app/). Built while shipping
[Stuffolio](https://stuffolio.app). If it improves a screen for you,
[a coffee](https://buymeacoffee.com/stuffolio) is appreciated; an issue report about what worked or
didn't is even more useful.
