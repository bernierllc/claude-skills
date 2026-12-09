# Likelihood ratings

Every open finding, decision and deferral this skill shows the user carries a likelihood: in a READY
note's "Open decisions" table, in the morning file, in step 0's triage and in step 7's decisions.

**The user's own scale wins.** If the user's instruction files (CLAUDE.md, memory, a review skill
they use) define a likelihood scale, use theirs, and set `likelihood_levels` in the config so
`measure_ready.py` accepts its words. Otherwise this file is the scale. Its words match unforget's
`@likelihood:` tokens, so a ledger kept with unforget reads the same way.

**Citing another row's rating.** A row whose likelihood is another row's may cite it instead of
repeating it, naming the row: `per A858`, `same as W-3 and W-4`, `rated in CX-1`. A citation that
names no row ("per those rows") is not a rating. The coordinator checks that each cited row has a
rating before recording (step 5).

## The scale

| Write | Means |
|---|---|
| 🔴 **Probable** | Expected in ordinary use for many users. Write "Probable (every time)" when it is already happening. |
| 🟡 **Likely** | Expected in ordinary use for some users or some setups. |
| 🟡 **Unlikely** | Needs an uncommon but plausible combination of conditions. |
| 🟢 **Rare** | Happens in real use, but only to a few users or under narrow conditions. |
| 🟢 **Improbable** | Needs a condition nobody has shown occurs in real use. |
| ❔ **uncertain** | No basis for a rating yet. Say why. Never write a lower level instead. |

The word decides, not the glyph: Likely and Unlikely share 🟡, and Rare and Improbable share 🟢. Always
write the word; never read a level from its glyph alone.
| n/a | Not a risk: a feature request, wording, a documentation change. |

Use only these words; never "Possible", "Low", "Medium" or a percentage. The glyph is never used
without the word.

## What each rating carries

- **Whose it is:** the side session's own, the coordinator's, or a reviewer's (quoted).
- **What it rests on:** `reasoned` (read from the code; the usual case and the weakest),
  `reproduced` (someone made it happen), `reviewed` (a second rater agreed) or `measured` (counted
  in real data).
- **A one-line real-world scenario** and its assumptions. Long offline periods and faults that
  happen together count.
- **One rating per route.** A finding with several routes is rated for each, and a row takes the
  rating of its most likely route. Never stretch one route's rating over the others.

## How to write it in a table cell

Level first, so the column reads from top to bottom:

```text
🟡 **Unlikely** · side session 5g (reasoned)
🟢 **Rare** · reviewer "Rare"
❔ **uncertain** · coordinator: no trace of the restore path yet
```

Where two raters differ, show both and name the one that applies. The higher one applies until the
user decides:

```text
🟡 **Likely** applies · reviewer "Unlikely" · side session: Likely (reproduced)
```

## What a rating allows

- **Triage (step 0)** may propose deferring only 🟢 **Rare** and 🟢 **Improbable** rows, and only
  when their consequence allows it. An uncertain row is never proposed for deferral, and neither
  is a row that can lose user data, whatever its rating.
- **Rate before recommending.** A defer, accept or waive recommendation depends on the rating, so
  an unrated or blanket-rated row can carry the wrong one.
- A rating is a judgment, not a measurement, unless its basis says `measured`.

*Why:* in an early run, a finding was rated Rare across three routes when only one route supported
it. The unsupported rating produced a recommendation to defer a risk to the user's own data, and
only the user's question "What is the likelihood rating?" exposed it.
