# time-bomb

![Last commit](https://img.shields.io/github/last-commit/Terryc21/time-bomb) ![Stars](https://img.shields.io/github/stars/Terryc21/time-bomb?style=flat) ![License](https://img.shields.io/github/license/Terryc21/time-bomb) ![Claude Code Plugin](https://img.shields.io/badge/Claude%20Code-Plugin-blueviolet)

**Finds Swift code that works today and crashes once the data gets old enough.**

A time bomb is a deferred operation that passes every test and every code review, then fails weeks
or months after release. The trigger is data age plus environment state: an item archived 30 days
ago gets purged while its children are still syncing, a trial expires on a path nobody has run since
launch, a reminder fires for something the user already deleted. Tests run on fresh data, so they
never see it.

time-bomb is a Claude Code skill for iOS and macOS codebases (SwiftData, Core Data, CloudKit). It
reads your code, finds the operations that wait for time to pass, and checks what they touch when
they finally run.

> **Formerly `time-bomb-radar`.** This skill lived in
> [radar-suite](https://github.com/Terryc21/radar-suite), which is now archived. The command is now
> `/time-bomb`. It still uses your project's `.radar-suite/` folder for its ledger and handoff, so
> earlier results carry over.

## What it checks

| Pattern | What goes wrong on aged data |
|---|---|
| 1. Deferred deletes | Items archived for N days get cascade-deleted while related records are unresolved |
| 2. Cache expiry | A cache purge removes objects that model relationships still point at |
| 3. Trial and subscription expiry | Expiry paths nobody exercises until a real account reaches them |
| 4. Background task accumulation | Work that piles up while the app is closed and runs all at once |
| 5. Date-threshold transitions | State that flips when a date passes ("overdue", "expired") |
| 6. Scheduled side effects | Notifications and reminders scheduled from data that later changes or disappears |
| 7. Cascade deletes with live references | A delete that frees objects an open view is still showing |

Before scanning, it checks which patterns your codebase can contain and skips the rest, saying so in
its opening banner.

## Install

Two commands in Claude Code, run one at a time:

```
/plugin marketplace add Terryc21/time-bomb
```

```
/plugin install time-bomb@time-bomb
```

Then, in any Swift project:

```
/time-bomb
```

To check one pattern only, name it, for example `/time-bomb deferred-deletes` or
`/time-bomb cascade-live-refs`. The full command list is at the top of
[SKILL.md](skills/time-bomb/SKILL.md).

**Moving from radar-suite:** run `/plugin uninstall radar-suite`, then the two commands above.

## What you get

Each finding cites file and line, names the pattern, and says what a user would see when the bomb
goes off. Findings are written to `.radar-suite/time-bomb-radar-handoff.yaml` and
`.radar-suite/ledger.yaml` in your project, so a later run can tell new findings from old ones and
spot a fixed bug that came back. The skill is read-only: it reports and does not edit your code.

## Honest limits

- It finds the patterns it knows. A clean run means none of the seven matched, not that the app has
  no time-dependent bugs.
- It reads code; it does not run it. Timing races and behavior that depends on a real iCloud account
  need a device test.
- Treat findings as leads to verify, not fixes to apply blindly.

## Privacy

time-bomb has no server, no accounts and no telemetry, and sends nothing to its author. It reads
source files in the project you point it at and writes its reports inside that project. What you
ask it to read is processed by Claude in your own session, under your own Anthropic terms.

## Related skills

- [**ui-enhancer**](https://github.com/Terryc21/ui-enhancer): SwiftUI screen review, the other skill
  split out of radar-suite
- [**bug-prospector**](https://github.com/Terryc21/bug-prospector): hunt for bugs before a release
- [**bug-echo**](https://github.com/Terryc21/bug-echo): find the same bug elsewhere after a fix
- [**workflow-audit**](https://github.com/Terryc21/workflow-audit): trace SwiftUI user flows
- [**unforget**](https://github.com/Terryc21/unforget): a one-file list of deferred work
- [**prompter**](https://github.com/Terryc21/prompter): rewrite prompts before running them
- [**skill-reviewer**](https://github.com/Terryc21/skill-reviewer): candid reviews of other skills
- [**tutorial-creator**](https://github.com/Terryc21/tutorial-creator): lessons from your own code

## License

Apache 2.0. See [LICENSE](LICENSE) and [NOTICE](NOTICE).

## Author

Terry Nyberg, [Coffee & Code LLC](https://stuffolio.app/). Built while shipping
[Stuffolio](https://stuffolio.app), where a 30-day archive purge was the first time bomb it found.
If it catches one for you, [a coffee](https://buymeacoffee.com/stuffolio) is appreciated; an issue
report about what worked or didn't is even more useful.
