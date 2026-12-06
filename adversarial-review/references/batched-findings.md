# adversarial-review reference: batched-findings

Read when a round has findings from more than one source (the primary, specialists, or the bot's first-head threads) to post. Moved verbatim from `SKILL.md` 2.9.0; every rule here binds exactly as it did there.

## Batched findings

The primary and the specialists finish first. The author merges their findings into one list, and that list is posted once as inline threads on the same head. No reviewer posts a thread mid-round on a head another reviewer in the round has not yet seen. The one exception is the GitHub bot's automatic first-head threads, which appear straight after PR creation and cannot be held: the author folds those existing threads into the batch and deduplicates them against it, and does not repost them. One push per round answers the whole batch.
