# carry-on: when a handed-off session is archived

*Read by carry-on's step 7 (steps are SKILL.md's) when it offers to archive an earlier session.
Desktop app only: elsewhere there is no archive, and step 7 offers no archive choice.*

Not at its own handoff. That is when the least is known about what the next session will need from
it: a path only it found, a passage only it holds, a reason only it remembers. A session is kept
through two handoffs after its own and is offered for archiving at the third, counting its own as
the first. Only the user's words naming it archive it.

**The count, by example.** 12c hands off to 12d (12c's first handoff). 12d hands off to 12e (second).
When 12e hands off to 12f (third), 12e's step 7 offers to archive 12c. By then two whole sessions
have worked after 12c, so anything they needed from it has had time to surface.

**Finding the candidates.** In the continuation file, count handoff blocks newest first, the block
just written being the first; a "taken back" line does not count as a handoff. The session that wrote
the third block, and any older handed-off session still open, is a candidate. A candidate that is
archived already, or is working right now (`list_sessions` with `include_archived: true`), is left
out: the app would refuse to archive a working session anyway.

**Measure each candidate, then give it a verdict.** Every reason shown to the user is one of these
checks, measured during this handoff; never "looks fine" from memory.

| Check | How | Fails when |
|---|---|---|
| Uncommitted work | `git -C <its folder> status --porcelain`, when the folder is a worktree of its own (`cwd` from `list_sessions`) | Files nothing carries (no commit, saved copy, plan line or ledger row names them). In a shared checkout, skip the check and say so: the files there are not attributable, and archiving does not remove that folder |
| Still in use | The snippet below, on its transcript, with its handoff block's time. Without a transcript line, use `list_sessions`' `lastActivityAt` and say it may count its own stand-down turn | Someone wrote to it after its handoff |
| Open questions | Its block's "Questions" list, against the later blocks | A question not marked answered or dropped in a later block |
| Linked sessions | `list_sessions`: any unarchived session whose `startedBy` is this one | One is still attached; detach it first if it should live on, or it is archived along with this one |
| Can be found later | Its block has a "Made or found" list and a transcript line, and the transcript file exists (`ls`) | Not a Hold. Shown as a note: older blocks lack these lists, and its transcript can still be searched |

**"Still in use", measured.** A transcript logs much more than the user's words as `"type": "user"`:
every tool result (in one tested transcript, 153 of 187 such records), skill text the app loads, and
app notices. Counting those would mark every candidate in use, starting with its own stand-down turn.
This prints only what a person wrote after the handoff; no output means not used:
```bash
python3 -I - "<transcript .jsonl>" "<handoff block's date and time, as YYYY-MM-DD HH:MM local>" <<'EOF'
import json, sys
from datetime import datetime, timezone
path, since = sys.argv[1], datetime.strptime(sys.argv[2], "%Y-%m-%d %H:%M").astimezone(timezone.utc)
NOTICES = ("<system-reminder>", "<side-sessions-event>", "<ci-monitor-event>", "<task-notification>")
for line in open(path, encoding="utf-8"):
    try: rec = json.loads(line)
    except ValueError: continue
    if rec.get("type") != "user" or rec.get("isMeta") or not rec.get("timestamp"):
        continue
    if datetime.fromisoformat(rec["timestamp"].replace("Z", "+00:00")) <= since:
        continue
    c = (rec.get("message") or {}).get("content")
    parts = [c] if isinstance(c, str) else [p.get("text", "") for p in (c or []) if isinstance(p, dict) and p.get("type") == "text"]
    text = " ".join(t for t in parts if t).strip()
    if text and not text.startswith(NOTICES):
        print(rec["timestamp"], "|", text[:120].replace("\n", " "))
EOF
```
A slash command the user typed in that session (`<command-message>…`) counts as use.

- **Safe:** every check passes. Offered with a button to archive it.
- **Hold:** any check fails. Shown with each failure and what would clear it, but **with no button**,
  so it cannot be archived by a click meant for another. The user can still archive it by naming it
  ("archive 1b anyway"). It is checked and shown again at the next handoff.

**The offer**, inside step 7's one question (after the commit and next-session choices), one entry
per candidate, then the closing note:

```
Archive earlier handed-off sessions?  (checked 11/18 09:42)

MyApp 12c · handed off → 12d on 11/14 (third handoff since)
  ✅ Safe to archive
     · nothing uncommitted (its worktree will be removed; its branch is kept)
     · its handoff block lists the 4 files it made and its transcript
     · no question it asked is still waiting for an answer
     · not used since its handoff

MyApp 12b · handed off → 12c on 11/12
  ⏸ Hold
     · written to on 11/17 at 21:40, after its handoff: someone is still using it
     · 2 uncommitted files in .claude/worktrees/x that nothing carries
       (clears when they are committed or saved)

Archived sessions can be restored from the Archived list, and their
transcripts stay searchable, but transcripts are not kept forever.

[ Archive MyApp 12c ]   [ Keep both for now ]
```

"Safe" means safe to archive, not safe to forget: the closing note says what archiving keeps and
what it does not. A general "yes" or "archive them" is not approval; the user names the session or
presses its button. A session the user keeps is offered again at the next handoff, or not at all if
the user says to stop offering it.

**What archiving does** (Claude Code desktop app, from the app's own tool descriptions, checked
11/13/2026):
- stops the session; its conversation is kept and it can be restored from the Archived list;
- removes the session's worktree when the worktree is clean (the branch is kept, and restoring the
  session checks it out again), and keeps it on disk when it holds uncommitted changes, until the
  user discards it on an approval card;
- also archives sessions it started that share its worktree or have finished, which is why the next
  session is detached at handoff;
- is refused for a session that is still working, or has background work running.

The app also archives inactive sessions on its own after the number of days set in its settings
(`auto_archive_inactive_days`), under the same rules. The three-handoff window is therefore the
longest a session stays open, not a promise.

A transcript outlives archiving but not deletion, and it is not kept forever: on the machine where
this was tested, nothing older than about 50 days remained. Anything needed for longer goes in the
handoff block's lists or the kept-passages file (step 4).
