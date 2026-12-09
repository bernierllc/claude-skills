#!/usr/bin/env python3
"""UserPromptSubmit hook: suggest /crew-chief when a prompt describes its job.

The Crew Chief skill sets disable-model-invocation, so Claude cannot see or load it. This hook
reads each prompt and, when it matches the skill's phrases, adds a note asking Claude to suggest
that the user type /crew-chief. It never starts anything.

Silent (prints nothing, exits 0) unless all of these hold:
- this Crew Chief skill is installed at $CREW_CHIEF_SKILL_DIR, else $SESSION_HERDER_SKILL_DIR or
  $ORCHESTRATOR_SKILL_DIR (earlier names), else ~/.claude/skills/crew-chief, then the folders of the
  earlier names, ~/.claude/skills/session-herder and ~/.claude/skills/orchestrator,
  and its SKILL.md carries MARKER, so another skill of the same name never triggers it;
- the prompt does not already start with /crew-chief (or an earlier name's command);
- the prompt is not a side-session brief (briefs name a "-READY-" note file);
- the prompt does not hand over a run (it names a "-RUN-STATE.md" file): SKILL.md lets a successor
  coordinator resume from its predecessor's run-state file without the typed command, so a note
  telling it to ask the user to type /crew-chief would contradict that;
- a phrase matches.

Register in ~/.claude/settings.json under hooks.UserPromptSubmit as:
  python3 -I "<path to this file>"
Any error is swallowed: a broken hook must never block a prompt.
"""
import json
import os
import re
import sys

MARKER = "it never invokes itself"
# A bare mention of the skill's name (or an earlier one, "orchestrator") or "overnight" is not enough: talk about the skill itself, or an
# overnight build, matched before 11/26/2026. Each phrase now asks for coordination work.
WORK = r"(?:rows|blockers|backlog|sessions|tasks|tickets|issues|items)"
PHRASES = [
    r"\b(?:use|run|start|try) (?:the |an |a )?orchestrat\w*",
    r"\b(?:use|run|start|try) (?:the |a |my )?(?:crew[- ]chief|session[- ]herder)\b",
    r"\borchestrat\w* (?:the|these|those|my|some|all)\b",
    r"\bcoordinat\w* (?:the|these|those|my|some|all)\b",
    r"\bwhile (?:i'?m|i am) (?:away|out|gone|asleep|sleeping)\b",
    r"\bwhile i sleep\b",
    rf"\b{WORK}\b[^.\n]{{0,60}}\bovernight\b",
    rf"\bovernight\b[^.\n]{{0,60}}\b{WORK}\b",
    r"\brun (?:the|these|my) blockers\b",
    r"\bone session per row\b",
    r"\bwork through (?:the|these|those) rows\b",
    r"\bkeep going without me\b",
]
NOTE = (
    "This prompt matches the Crew Chief skill's phrases (matched: {hit!r}). That skill is "
    "installed but only the user can start it. If the user is asking for work to be coordinated "
    "across side sessions, ask in one line whether they want to type /crew-chief, and do not "
    "coordinate by hand meanwhile. If the match is incidental, ignore this note and do not "
    "mention it."
)


def skill_dir() -> str:
    """The current name first, then the earlier ones, so a machine mid-rename still works."""
    for var in ("CREW_CHIEF_SKILL_DIR", "SESSION_HERDER_SKILL_DIR", "ORCHESTRATOR_SKILL_DIR"):
        if os.environ.get(var):
            return os.environ[var]
    for name in ("crew-chief", "session-herder", "orchestrator"):
        path = os.path.expanduser(f"~/.claude/skills/{name}")
        if os.path.isdir(path):
            return path
    return os.path.expanduser("~/.claude/skills/crew-chief")


def installed() -> bool:
    try:
        with open(os.path.join(skill_dir(), "SKILL.md"), encoding="utf-8") as f:
            return MARKER in f.read()
    except OSError:
        return False


def main() -> None:
    try:
        prompt = (json.load(sys.stdin).get("prompt") or "").strip()
    except (ValueError, AttributeError):
        return
    if (not prompt or prompt.lower().startswith(("/crew-chief", "/session-herder", "/orchestrator")) or "-READY-" in prompt
            or "-RUN-STATE.md" in prompt):
        return
    lowered = prompt.lower().replace("’", "'")
    hit = next((m.group(0) for p in PHRASES if (m := re.search(p, lowered))), None)
    if not hit or not installed():
        return
    print(json.dumps({
        "hookSpecificOutput": {
            "hookEventName": "UserPromptSubmit",
            "additionalContext": NOTE.format(hit=hit),
        }
    }))


if __name__ == "__main__":
    try:
        main()
    except Exception:
        pass
    sys.exit(0)
