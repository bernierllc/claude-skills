# Standing approvals (coordinator only)

Read in full before the first landing or send a recorded standing approval would cover (SKILL.md
step 7). Both are exceptions on the shared Never list; neither covers anything this file does not
name.

**Standing landing approval (coordinator only).** The user may approve landings ahead of time, in
their own words, so routine chunks land while they are away. It must name the row, the phase or
chunk range, and the paths the chunks may change; any condition the user adds joins the defaults.
Record the words verbatim, with the date and where they were said, in the config's
`standing_permissions_source` file and the run-state file. A general "go ahead", or an approval
missing any of the three, is not one: ask per landing, as before. Before relaying each landing,
measure every condition now, in the coordinator: step 5 passed with 0 FAIL and every file hash
matching; the worktree changes only inside the named paths; tests passed on every configured
platform on the final bytes; negative controls ran, with each miss explained; no changed assertion
in an existing test; no stored-model, schema or project-file change; no open decision in the note
marked as the user's; a routed row's round, if it has one, accepted; the base re-measured on the
remote, the push a fast-forward, and `measure_ready.py trial-merge` onto the remote's main clean
(SKILL.md step 7). Then relay the landing quoting the approval word for word and
listing the checks it passed, and report each landing with its commit and checks (present mode: a
line in the reply; away mode: the morning file). Any failed check, or anything outside the named
row, phase or paths: ask, exactly as without it. One word from the user ends it; a new phase ends
it unless the approval named that phase. It never covers tags, deploys, reviewer sends, ledger
status changes, feature flags or anything on the coordinator-only list. *Why:* in a run on 11/28-29/2026,
chunks waited about 28 of 69 hours to land, mostly overnight, and a standing approval
the user picked could not be honored (`references/history.md`).

**Standing send approval (coordinator only).** A review skill may let the user approve sends ahead
of time for one item, up to a round they name. Use one only when the config names the review skill's
own standing path (`review.standing_authorize_command`) and the review skill holds the record, written
from the user's verbatim words: never record, widen or infer one here. Before each standing send,
run every check the card path runs (the fingerprint recomputed and equal to the latest verified READY
note's, the round cap, the release scope), and check that no question about that round is open in any
session. Then run that command and the review skill's own send step, and nothing else. Any refusal,
a round past the cap, a new item, or a failed check: ask with the ordinary send card. Report each
standing send with its item, round, fingerprint, the review skill's record id and its run id (present
mode: a line in the reply; away mode: the morning file). It never covers answering a send question a
side session asked the user, and one word from the user ends it through the review skill's own
revocation. *Why:* nearly every prepared round was sent, so the per-round card was mostly a wait,
overnight above all; the bounds and the record live in the review skill, so this skill can never
send by a route the review skill does not provide (`references/history.md`).
