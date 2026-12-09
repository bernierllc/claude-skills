#!/usr/bin/env python3
"""Re-measure a side session's READY note, so the coordinator does not redo step 5 by hand.

  measure_ready.py check NOTE [--config CONFIG] [--no-fingerprint]
  measure_ready.py worktree-hash WORKTREE
  measure_ready.py brief BRIEF [--config CONFIG]
  measure_ready.py run-state RUN_STATE [--session ID ...] [--card TASK_ID ...]
  measure_ready.py carry CARRY [--config CONFIG] [--chunk NAME]
  measure_ready.py overlap --row LABEL WORKTREE [OWNED ...] [--row ...] [--stack A,B] [--ignore GLOB]
                           [--config CONFIG]
  measure_ready.py discard-check WORKTREE --ref REF [--base COMMIT] [--patch PATCH ...] [--ignore GLOB]
  measure_ready.py trial-merge WORKTREE --ref REF [--ignore GLOB]

check reads the note and measures what it claims, printing one line per check:
  PASS / FAIL  a claim measured now (exit 1 if any FAIL; exit 3 if nothing at all passed)
  INFO         a reading the coordinator must judge (processes, slots, the note's file stamp)
  SKIP         a check the note or config gives nothing to measure with

Checks:
  hashes       every absolute path in backticks paired on the same line with a 64-hex SHA-256 (in
               backticks, or as a "<hash>  <path>" line) is hashed now and compared
  hash list    a hashed file that is itself a per-file list ("<sha256>  <path>" lines) has every
               entry measured too; relative entries resolve against the note's worktree
  worktree     the note's "Worktree fingerprint:" line against worktree-hash of the worktree path
               on the note's "Worktree" line; catches any edit made after the note was written.
               FAIL when either line is missing, so a note cannot skip this check by leaving it out
  fingerprint  the note's "Fingerprint" line against the config's review.fingerprint_command run
               for the path on the note's "Handoff" line (read-only; skipped with --no-fingerprint)
  processes    config `processes` still running (INFO: they may be another session's)
  slots        build slots held (INFO), read through build_slot.py status --config
  stamp        the note file's modification time (use this, not times written in the note)
  likelihood   every row of the note's "Open decisions" table has a Likelihood cell naming a level
               from the scale (config `likelihood_levels`, else references/likelihood.md's words);
               FAIL names each row that does not. A clean table reports INFO, not PASS, so it never
               turns an otherwise unmeasured note into a pass
  other-worktrees  the note's "Paths, hashes, ids" table has the "Other worktrees I made" row, naming
               each worktree beyond its own or "none" (FAIL when the row is missing; INFO when it is
               there, so it never turns an otherwise unmeasured note into a pass). On 12/02/2026 three
               of five notes left the row out, gave the fact in prose, and passed (R4-2)
  tests        WARN when the worktree, against the note's Base (else HEAD), removes a test
               definition or adds a skip marker (config `test_patterns`: "definition" and "skip"
               regex lists; Swift, Python and JavaScript defaults); never a FAIL on its own, since
               some skips are deliberate; INFO when there is neither
  checkpoint   INFO only: the context reading at which the side session first wrote its checkpoint
               file (the note's "checkpoint first written at <tokens>") against the config's
               checkpoint_from_tokens (default 200000); says how late it was, or that the note
               reached the figure without naming one (R1-d, 11/30/2026)

Not checked here (stay manual, step 5): whose a running process is, and claims about code.

worktree-hash prints "worktree-hash <sha256> files=<n> head=<commit>": a SHA-256 over HEAD and
every changed, added, deleted or untracked (not ignored) file with its content hash. A side session
writes it into its note as its last act; any later edit changes it.

overlap lists the files each running row has changed (git status: changed, added, deleted, renamed
both ways, untracked) and compares them with the files the row owns and with every other row, so a
row whose file set grew mid-run is caught at the next wake, not at landing (SKILL.md step 4a):
  files        INFO per row: how many files it changed, and which
  outside      FAIL names each changed file the row was not given (OWNED entries may be globs,
               or folders ending in "/", which cover everything under them);
               SKIP for a row given with no OWNED list. A stacked partner's files and the config's
               single_writer_files count as given
  shared       FAIL names each file changed in two rows, unless the pair was passed as --stack or
               the file is in single_writer_files (then INFO); PASS when no file is in two rows
--ignore leaves out files the worktree setup adds (e.g. ".claude/*", or the folder form ".claude/").
Untracked files under .claude/ are left out by default (an INFO line counts them); a tracked file
there still counts. --no-default-ignore counts them too. discard-check has no such default.
Exit 1 on any FAIL, 3 when nothing was measured.

brief checks a brief before it is started or put on a card (SKILL.md step 3), so a brief copied
from an earlier one cannot miss a line the template gained since:
  required     FAIL names each line of references/brief.md's fixed text (BRIEF_REQUIRED below) that
               the brief lacks; whitespace and line breaks are ignored
  placeholder  FAIL names each one-line template field ("<short name>", "<commit>") left unfilled
  never        FAIL names each item of SKILL.md's shared Never list the brief does not carry as
               SKILL.md words it now (a brief copied from an older brief carries an older list)
  test scope   with --config: FAIL when the config's `test_scope` text is not in the brief word for
               word, and FAIL for each config `brief_rules` entry whose "forbid" pattern (a regular
               expression, case ignored) matches the brief, naming the rule it breaks. On
               12/02/2026 five briefs ordered both platforms' full suites per chunk against the
               project's rule of full suites once per round, and nothing checked the wording
Exit 1 on any FAIL. Before 11/27/2026, 11 of 12 successor briefs copied from older briefs lacked the
READY-by-SendMessage paragraph.

run-state checks that a coordinator's run-state file names every session it started and every
card it proposed (SKILL.md step 0a), so a successor's overlap check is not built from a file that
missed one (finding 5, 11/30/2026):
  sessions     FAIL names each --session id (from list_sessions: every side session this
               coordinator started, finished ones included) the file does not contain
  cards        FAIL names each --card task id the file does not contain
  times        FAIL names each clock time written as a placeholder ("06:4x", "6:5?"), which
               means a time was typed instead of read from `date` (12/02/2026: five such times in
               one run-state file, some ahead of the real time); always run
Exit 1 on any FAIL.

carry checks a chunked row's carry-forward file before a successor's brief points at it (SKILL.md
step 8), so a successor reads a short summary instead of the whole file:
  summary      FAIL unless the file starts (after its title) with a "## Takeover summary" section
  size         FAIL when that section is longer than config `carry_summary_max_lines` (default 40)
  current      with --chunk: FAIL unless the section's "As of:" line names that chunk, so a summary
               not rewritten after the last chunk is caught
Exit 1 on any FAIL.

discard-check says whether a worktree of a landed row's chain (a builder's, a rebase, a
negative-control scratch copy) holds anything that exists nowhere else, before it is offered for
discard (SKILL.md step 6, item 6; R3-4, 12/01/2026). Every file the worktree changed since its base
(committed on its branch or not, untracked included) is compared by content:
  on-main      PASS: the file's content equals REF's (the remote's main), or both lack it
  in-patch     PASS: the content equals what the recorded patches, applied in order on --base (default:
               the merge base of HEAD and REF), produce
  unique       FAIL: neither; the file is work found nowhere else, so the worktree is held
  size         INFO: the worktree's size on disk
Exit 0 when nothing is unique (a candidate for discard), 1 when anything is (held), 2 on a usage
error. The patches are applied in a temporary index and object folder, never the repository's.

trial-merge says, before a landing is relayed, whether the worktree's work merges onto REF (the
remote's main) without a conflict (12/06/2026, from ravenseat: a conflicting landing stops partway
and leaves conflict markers in the project's main checkout). Its HEAD plus every uncommitted change
(untracked files included, except untracked .claude/ files and --ignore matches) is built into a
commit in a temporary index and object folder, and `git merge-tree --write-tree` (git 2.38+) merges
it onto REF there:
  merge        PASS: merges cleanly; FAIL: would conflict, naming each file
Exit 0 clean, 1 on a conflict, 2 when the merge could not be tried. Nothing in the worktree, its
index or the repository's objects is written.

Every git call here is read-only: git runs with --no-optional-locks, so even git status does not
refresh a side session's index.
"""
import argparse
import fnmatch
import hashlib
import json
import os
import re
import subprocess
import sys
import time

HEX64 = r"[0-9a-f]{64}"
BACKTICK_PATH = re.compile(r"`(/[^`]+)`")
BACKTICK_HASH = re.compile(rf"`({HEX64})`")
# A path written shortened ("…/name.md", ".../name.md") cannot be measured. Before 11/26/2026 a
# line pairing one with a hash was passed over without a word.
SHORT_PATH = re.compile(r"`((?:…|\.\.\.)/?[^`]*)`")
SUM_LINE = re.compile(rf"^\s*({HEX64})\s+\*?(/.+?)\s*$")
LIST_LINE = re.compile(rf"^\s*({HEX64})\s+\*?(\S.*?)\s*$")
# A note may carry the bare hash or worktree-hash's whole output line ("worktree-hash <sha> files=N
# head=..."); both are read. Before 11/26/2026 the whole line was skipped as "no fingerprint line".
WT_FP = re.compile(rf"Worktree fingerprint:\**\s*`?(?:worktree-hash\s+)?({HEX64})")
FINGERPRINT = re.compile(r"\*\*Fingerprint[^`\n]*`([^`]+)`")

# Fixed text every brief carries, whatever its mode, tier or kind. A test checks each is in
# references/brief.md, so the template and this list cannot drift apart.
BRIEF_REQUIRED = [
    "If a message says you are stood down, stop",
    "take your baseline: one get_usage reading of your own context",
    'write the note with "handoff: context"',
    "If your context is compacted, read that file first, then do the same at once",
    "Do not edit any other file.",
    "send the coordinator one line naming the file and why before editing it",
    "Run every build or test command through the build slot, never directly",
    "A restart of your session ends background commands without a word",
    "A quiet test run is not a stuck one",
    "Keep build and test output out of your context",
    "Also never edit any ledger or review log",
    'put the hash in the note\'s "Worktree fingerprint" line',
    "send your coordinator the note's path in one line with SendMessage, by its id",
    "Do not rely on your turn ending to tell it",
    "Measure it before your first change",
    'never with a shell "&": only a tracked run reports its end to you',
    "wait idle: read nothing and plan nothing ahead",
    "Chain each round's test steps into one job",
    "say in one line what runs and about how long it takes",
    "name each one beyond your own",
    "A destructive step the user asks you for directly",
    "name each skipped one and why",
    "Give every run your own estimate with --expect-minutes",
    "Run only what this line names for each chunk",
    "Run every break-the-fix check (a negative control) with break_check.py",
    "never repair it a third time",
    "Every clock time you write in a note, a checkpoint or a results file comes from `date`",
]
PLACEHOLDER = re.compile(r"<[^<>\n]{1,80}>")
# Fields the side session fills, or that stay literal in the batch paragraph's per-row commands.
SIDE_SESSION_FIELDS = {"<your command>", "<your worktree>", "<row>", "<the new commit>",
                       "<your estimate>", "<the file your command writes>", "<check name>",
                       "<the file to break>", "<exact text>", "<broken text>",
                       "<compile-only command>", "<one test that should catch it>",
                       "<the run that should catch it>"}
BRIEF_TEMPLATE = os.path.join(os.path.dirname(os.path.abspath(__file__)), os.pardir,
                              "references", "brief.md")
SKILL_MD = os.path.join(os.path.dirname(os.path.abspath(__file__)), os.pardir, "SKILL.md")

results = []


def report(kind, check, detail):
    results.append(kind)
    print(f"{kind:4} {check}: {detail}")


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def git(worktree, *args):
    # --no-optional-locks: a read must never write a side session's index (git status would
    # otherwise refresh it).
    return subprocess.run(["git", "--no-optional-locks", "-C", worktree, *args],
                          capture_output=True, check=True).stdout


DEFAULT_UNTRACKED_IGNORE = ".claude/"


def status_entries(worktree):
    """(code, path, source) for every changed, added, deleted or untracked (not ignored) path;
    source is the old path of a rename or copy, else None."""
    raw = git(worktree, "status", "--porcelain=v1", "-z", "--untracked-files=all")
    out = []
    parts = raw.split(b"\0")
    i = 0
    while i < len(parts):
        item = parts[i].decode("utf-8", "surrogateescape")
        i += 1
        if not item:
            continue
        code, path, source = item[:2], item[3:], None
        if code[0] in "RC":  # a rename or copy carries its source path next
            source = parts[i].decode("utf-8", "surrogateescape")
            i += 1
        out.append((code, path, source))
    return out


def worktree_hash(worktree):
    head = git(worktree, "rev-parse", "HEAD").decode().strip()
    entries = []
    for code, path, _ in status_entries(worktree):
        full = os.path.join(worktree, path)
        content = sha256(full) if os.path.isfile(full) else "absent"
        entries.append(f"{path}\t{code}\t{content}")
    entries.sort()
    digest = hashlib.sha256(("head " + head + "\n" + "\n".join(entries)).encode("utf-8", "surrogateescape"))
    return digest.hexdigest(), len(entries), head


def load_config(path):
    if not path:
        return {}
    with open(os.path.expanduser(path), encoding="utf-8") as f:
        return json.load(f)


DEFAULT_LIKELIHOOD_LEVELS = ["Probable", "Likely", "Unlikely", "Rare", "Improbable", "uncertain", "n/a"]


def has_level(cell, levels):
    """Whether a table cell names one of the levels as a whole word ("Unlikely" is not "Likely")."""
    return any(re.search(rf"(?<![\w/-]){re.escape(lv)}(?![\w/-])", cell, re.IGNORECASE) for lv in levels)


# A cell may cite another row's rating instead of repeating it, if it names that row: "per A858",
# "same as W-3 and W-4", "rated in CX-1". "per those rows" names none and still fails (run 6, W-4:
# a coordinator recorded a note whose cells said "per those rows", against step 5's rule).
ROW_ID = r"[A-Z]{1,5}-?\d+[a-z]?"
LIKELIHOOD_CITATION = re.compile(
    rf"\b(?:per|see|same as|as in|rated (?:in|at|on)|from)\s+(?:rows?\s+)?({ROW_ID}"
    rf"(?:\s*(?:,|and|&)\s*{ROW_ID})*)(?![\w-])")


def check_likelihood(text, cfg):
    levels = cfg.get("likelihood_levels") or DEFAULT_LIKELIHOOD_LEVELS
    section = re.search(r"^## Open decisions[^\n]*\n(.*?)(?=^## |\Z)", text, re.MULTILINE | re.DOTALL)
    if not section:
        report("SKIP", "likelihood", "note has no '## Open decisions' section")
        return
    table = [ln.strip() for ln in section.group(1).splitlines() if ln.strip().startswith("|")]
    if not table:
        report("SKIP", "likelihood", "no table under 'Open decisions'")
        return
    header = [c.strip().lower() for c in table[0].strip("|").split("|")]
    if "likelihood" not in header:
        report("FAIL", "likelihood", "the 'Open decisions' table has no Likelihood column")
        return
    col = header.index("likelihood")
    rows = [r for r in table[1:] if not set(r.replace("|", "").strip()) <= set("-: ")]
    if not rows:
        report("SKIP", "likelihood", "the 'Open decisions' table has no rows")
        return
    bad, cited = [], []
    for r in rows:
        cells = [c.strip() for c in r.strip("|").split("|")]
        cell = cells[col] if col < len(cells) else ""
        if has_level(cell, levels):
            continue
        citation = LIKELIHOOD_CITATION.search(cell)
        if citation:
            cited.append(f"{cells[0] or '?'}: {citation.group(1)}")
        else:
            bad.append(f"{cells[0] or '?'}: {cell or '(empty)'}")
    if cited:
        report("INFO", "likelihood", f"{len(cited)} row(s) cite another row's rating; check each "
               "cited row has one: " + "; ".join(cited))
    if bad:
        report("FAIL", "likelihood", f"{len(bad)} of {len(rows)} row(s) name no level from "
               f"{', '.join(levels)}: " + "; ".join(bad))
    else:
        report("INFO", "likelihood", f"{len(rows)} row(s), each on the scale or citing a row")


def check_other_worktrees(text):
    section = re.search(r"^## Paths, hashes, ids[^\n]*\n(.*?)(?=^## |\Z)", text, re.MULTILINE | re.DOTALL)
    if not section:
        report("SKIP", "other-worktrees", "note has no '## Paths, hashes, ids' section")
        return
    rows = [ln.strip() for ln in section.group(1).splitlines() if ln.strip().startswith("|")]
    row = next((r for r in rows if r.strip("| ").lower().startswith("other worktrees i made")), None)
    if row is None:
        report("FAIL", "other-worktrees", "the 'Paths, hashes, ids' table has no 'Other worktrees I made' "
               "row; add it, naming each worktree beyond your own, or \"none\"")
        return
    cells = [c.strip() for c in row.strip("|").split("|")]
    body = " ".join(cells[1:]).strip()
    report("INFO", "other-worktrees", f"other worktrees: {body[:160] or '(empty)'}")


def line_path_after(text, label):
    """The first absolute path in backticks on the first line that starts a table row or field
    with this label ("| Handoff", "Handoff:")."""
    for line in text.splitlines():
        s = line.strip().lstrip("|").strip().lstrip("*").strip()
        if s.lower().startswith(label.lower()):
            m = BACKTICK_PATH.search(line)
            if m:
                return m.group(1)
    return None


def check_hashes(text):
    seen = set()
    unpaired = 0
    for line in text.splitlines():
        pairs = []
        m = SUM_LINE.match(line)
        if m:
            pairs.append((m.group(2), m.group(1)))
        else:
            paths, hashes = BACKTICK_PATH.findall(line), BACKTICK_HASH.findall(line)
            short = SHORT_PATH.findall(line)
            if hashes and short and not paths:
                unpaired += 1
                report("FAIL", "hashes", f"shortened path {short[0][:60]!r} beside a hash: write the "
                       f"absolute path so it can be measured: {line.strip()[:120]}")
                continue
            if len(paths) == 1 and len(hashes) == 1:
                pairs.append((paths[0], hashes[0]))
            elif paths and hashes:
                # Several paths or hashes on one line: which hash belongs to which path is a
                # guess, so measure none of them and say so.
                unpaired += 1
                report("SKIP", "hashes", f"could not pair {len(paths)} path(s) with {len(hashes)} "
                       f"hash(es) on one line; measure by hand or put one per line: {line.strip()[:120]}")
        for path, want in pairs:
            if (path, want) in seen:
                continue
            seen.add((path, want))
            if not os.path.isfile(path):
                report("FAIL", "hashes", f"{path}: missing")
                continue
            got = sha256(path)
            report("PASS" if got == want else "FAIL", "hashes",
                   f"{path}" + ("" if got == want else f": note {want[:12]}, now {got[:12]}"))
            if got == want:
                check_hash_list(path, line_path_after(text, "Worktree"))
    if not seen and not unpaired:
        report("SKIP", "hashes", "no absolute path paired with a full SHA-256 on one line")


def check_hash_list(path, worktree):
    """If a hashed file is itself a per-file hash list ("<sha256>  <path>" on every line), measure
    each entry too. Relative entries resolve against the note's worktree, else the list's folder."""
    try:
        with open(path, encoding="utf-8") as f:
            lines = [line for line in f.read().splitlines() if line.strip()]
    except (OSError, UnicodeDecodeError):
        return
    entries = [LIST_LINE.match(line) for line in lines]
    if not lines or not all(entries):
        return
    bases = [b for b in (worktree, os.path.dirname(path)) if b]
    ok, changed, missing = 0, [], []
    for m in entries:
        want, name = m.group(1), m.group(2)
        candidates = [name] if os.path.isabs(name) else [os.path.join(b, name) for b in bases]
        found = next((c for c in candidates if os.path.isfile(c)), None)
        if found is None:
            missing.append(name)
        elif sha256(found) == want:
            ok += 1
        else:
            changed.append(name)
    detail = f"{path}: {ok} of {len(entries)} files match"
    if changed:
        detail += f"; changed: {', '.join(changed[:5])}"
    if missing:
        detail += f"; missing: {', '.join(missing[:5])}"
    if missing and len(missing) == len(entries):
        # Every entry missing usually means the list was written relative to some other folder
        # (11/27-28/2026: entries relative to an evidence subfolder read "missing" while
        # shasum -c gave 18/18 OK). Say how entries resolve, so the side session fixes its list.
        detail += ("; no entry was found: write each entry as an absolute path, or relative to "
                   "the note's worktree or to the list's own folder " f"({os.path.dirname(path)})")
    report("FAIL" if changed or missing else "PASS", "hash list", detail)


def check_worktree(text):
    m = WT_FP.search(text)
    wt = line_path_after(text, "Worktree")
    if not m or not wt:
        # 12/03/2026 (release review, finding 13): this was a SKIP, so leaving the line out skipped
        # the strongest check and the note could still exit 0. The template always carries both.
        missing = " and ".join(x for x, ok in (("'Worktree fingerprint:' line", m),
                                               ("Worktree path", wt)) if not ok)
        report("FAIL", "worktree", f"note has no {missing}; add it (measure_ready.py worktree-hash "
               "<worktree>, as your last act) and send the note again")
        return
    if not os.path.isdir(wt):
        report("FAIL", "worktree", f"{wt}: missing")
        return
    try:
        got, n, head = worktree_hash(wt)
    except (subprocess.CalledProcessError, OSError) as e:
        err = getattr(e, "stderr", b"") or b""
        report("FAIL", "worktree", f"{wt}: cannot read it as a git worktree "
               f"({err.decode(errors='replace').strip()[:120] or e})")
        return
    ok = got == m.group(1)
    report("PASS" if ok else "FAIL", "worktree",
           f"{wt} ({n} changed files, head {head[:8]})" + ("" if ok else ": changed since the note"))


def check_fingerprint(text, cfg, skip):
    m = FINGERPRINT.search(text)
    cmd = (cfg.get("review") or {}).get("fingerprint_command")
    handoff = line_path_after(text, "Handoff")
    if skip or not m or not cmd or not handoff:
        why = "--no-fingerprint" if skip else "no fingerprint line, no handoff path, or no fingerprint_command"
        report("SKIP", "fingerprint", why)
        return
    argv = [os.path.expanduser(a.replace("{handoff}", handoff)) for a in cmd]
    try:
        r = subprocess.run(argv, capture_output=True, text=True, timeout=120,
                           cwd=os.path.dirname(handoff))
    except (OSError, subprocess.TimeoutExpired) as e:
        report("FAIL", "fingerprint", f"command failed: {e}")
        return
    lines = [line.strip() for line in r.stdout.splitlines() if line.strip()]
    now = lines[-1] if lines else ""
    ok = r.returncode == 0 and now == m.group(1).strip()  # exactly, as SKILL.md step 5 says
    detail = m.group(1).strip() if ok else f"note `{m.group(1).strip()}`, now `{(now or r.stderr.strip())[:200]}`"
    report("PASS" if ok else "FAIL", "fingerprint", detail)


def info_processes(cfg):
    names = cfg.get("processes") or []
    if not names:
        report("SKIP", "processes", "config lists no processes")
        return
    running = []
    for n in names:
        out = subprocess.run(["pgrep", "-x", n], capture_output=True, text=True).stdout.split()
        if out:
            running.append(f"{n} x{len(out)} (pids {' '.join(out[:5])})")
    report("INFO", "processes", "; ".join(running) if running else "none of the configured processes running")


def info_slots(config_path):
    """Ask build_slot.py itself, so the reading always follows the slot format it writes."""
    if not config_path:
        report("SKIP", "slots", "no --config, so no lock folder to read")
        return
    script = os.path.join(os.path.dirname(os.path.abspath(__file__)), "build_slot.py")
    r = subprocess.run([sys.executable, "-I", script, "status", "--config", config_path],
                       capture_output=True, text=True, timeout=60)
    if r.returncode != 0:
        report("SKIP", "slots", f"build_slot status failed: {(r.stderr or r.stdout).strip()[:160]}")
        return
    held = [line.strip() for line in r.stdout.splitlines() if ": held" in line]
    report("INFO", "slots", "; ".join(held) if held else "no slots held")


def matches(path, patterns):
    """A pattern ending in "/" is a folder: it matches every path under it. Anything else is a
    glob. Before 11/27/2026 "Sources/Module/" and "--ignore .claude/" matched nothing, so a row
    that owned a new folder got a false FAIL outside."""
    for p in patterns:
        if p.endswith("/") and path.startswith(p):
            return True
        if fnmatch.fnmatchcase(path, p):
            return True
    return False


def overlap(a):
    cfg = load_config(a.config)
    shared = list(cfg.get("single_writer_files") or [])
    rows = []
    for spec in a.row:
        if len(spec) < 2:
            print(f"--row needs a label and a worktree: {' '.join(spec)}", file=sys.stderr)
            return 2
        rows.append((spec[0], spec[1], spec[2:]))
    partners = {}
    for pair in a.stack:
        x, _, y = pair.partition(",")
        partners.setdefault(x, set()).add(y)
        partners.setdefault(y, set()).add(x)
    owned = {label: list(own) for label, _, own in rows}
    changed = {}
    for label, wt, _ in rows:
        if not os.path.isdir(wt):
            report("FAIL", "files", f"{label}: {wt}: missing")
            continue
        try:
            entries = status_entries(wt)
        except (subprocess.CalledProcessError, OSError) as e:
            err = getattr(e, "stderr", b"") or b""
            report("FAIL", "files", f"{label}: {wt}: cannot read it as a git worktree "
                   f"({err.decode(errors='replace').strip()[:120] or e})")
            continue
        setup = set()
        if not a.no_default_ignore:
            # Untracked files under .claude/ are the app's own worktree setup, never a row's work
            # (run 6, W-2: 23 of them read FAIL outside when a coordinator left out --ignore).
            setup = {path for code, path, _ in entries
                     if code == "??" and path.startswith(DEFAULT_UNTRACKED_IGNORE)
                     and not matches(path, a.ignore)}
        paths = {p for _, path, src in entries for p in (path, src) if p} - setup
        paths = sorted(p for p in paths if not matches(p, a.ignore))
        if setup:
            report("INFO", "files", f"{label}: left out {len(setup)} untracked file(s) under "
                   f"{DEFAULT_UNTRACKED_IGNORE} (default; --no-default-ignore keeps them)")
        changed[label] = set(paths)
        listed = ", ".join(paths[:10]) + (f", and {len(paths) - 10} more" if len(paths) > 10 else "")
        report("INFO", "files", f"{label}: {len(paths)} changed" + (f": {listed}" if paths else ""))
    for label, _, own in rows:
        if label not in changed:
            continue
        if not own:
            report("SKIP", "outside", f"{label}: no owned files given")
            continue
        given = own + shared + [g for p in partners.get(label, ()) for g in owned.get(p, [])]
        extra = sorted(p for p in changed[label] if not matches(p, given))
        if extra:
            report("FAIL", "outside", f"{label} changed {len(extra)} file(s) it was not given: "
                   + ", ".join(extra))
        else:
            report("PASS", "outside", f"{label}: every changed file is one it owns")
    labels = list(changed)
    collided = False
    for i, x in enumerate(labels):
        for y in labels[i + 1:]:
            both = changed[x] & changed[y]
            if not both:
                continue
            stacked = y in partners.get(x, ())
            expected = sorted(p for p in both if stacked or matches(p, shared))
            unexpected = sorted(both - set(expected))
            if expected:
                why = "stacked" if stacked else "single_writer_files"
                report("INFO", "shared", f"{x} and {y} both changed ({why}): " + ", ".join(expected))
            if unexpected:
                collided = True
                report("FAIL", "shared", f"{x} and {y} both changed: " + ", ".join(unexpected))
    if len(labels) > 1 and not collided:
        report("PASS", "shared", f"no file changed in two of {len(labels)} rows, beyond stacks and "
               "single_writer_files")
    fails, passes = results.count("FAIL"), results.count("PASS")
    print(f"---- {fails} failed, {passes} passed, {results.count('SKIP')} skipped")
    if fails:
        return 1
    if not passes:
        print("---- nothing was measured (exit 3)")
        return 3
    return 0


def discard_check(a):
    wt = a.worktree
    if not os.path.isdir(wt):
        report("FAIL", "worktree", f"{wt}: missing")
        return 1
    try:
        git(wt, "rev-parse", "--verify", "--quiet", a.ref + "^{commit}")
    except subprocess.CalledProcessError:
        report("FAIL", "ref", f"{a.ref}: not found in {wt} (fetch first)")
        return 1
    except OSError as e:
        report("FAIL", "worktree", f"{wt}: {e}")
        return 1
    base = a.base or git(wt, "merge-base", "HEAD", a.ref).decode().strip()
    changed = set(git(wt, "diff", "--name-only", "-z", base).decode("utf-8", "surrogateescape").split("\0"))
    changed |= {path for code, path, _ in status_entries(wt) if code == "??"}
    changed = sorted(p for p in changed if p and not matches(p, a.ignore))

    def blob_at(tree_ish, path, env=None):
        r = subprocess.run(["git", "--no-optional-locks", "-C", wt, "ls-tree", "-z", tree_ish, "--", path],
                           capture_output=True, env=env)
        out = r.stdout.decode("utf-8", "surrogateescape").split("\t", 1)[0].split()
        return out[2] if len(out) == 3 else None

    def blob_of_file(path):
        full = os.path.join(wt, path)
        if not os.path.isfile(full):
            return None
        return git(wt, "hash-object", "--no-filters", "--", full).decode().strip()

    patched = None
    tmp = None
    if a.patch:
        import shutil
        import tempfile
        tmp = tempfile.mkdtemp(prefix="discard-check-")
        common = git(wt, "rev-parse", "--path-format=absolute", "--git-common-dir").decode().strip()
        env = dict(os.environ, GIT_INDEX_FILE=os.path.join(tmp, "index"),
                   GIT_OBJECT_DIRECTORY=os.path.join(tmp, "objects"),
                   GIT_ALTERNATE_OBJECT_DIRECTORIES=os.path.join(common, "objects"))
        os.makedirs(env["GIT_OBJECT_DIRECTORY"])
        try:
            run = lambda *args: subprocess.run(["git", "--no-optional-locks", "-C", wt, *args],
                                               capture_output=True, env=env, check=True)
            run("read-tree", base)
            for patch in a.patch:
                run("apply", "--cached", os.path.abspath(patch))
            patched = run("write-tree").stdout.decode().strip()
        except subprocess.CalledProcessError as e:
            report("FAIL", "patch", f"the patches do not apply on {base[:12]}: "
                   f"{e.stderr.decode(errors='replace').strip()[:160]}")
            shutil.rmtree(tmp, ignore_errors=True)
            return 1
        patch_env = env
    unique = 0
    for path in changed:
        mine = blob_of_file(path)
        if mine == blob_at(a.ref, path):
            report("PASS", "on-main", path)
        elif patched and mine == blob_at(patched, path, patch_env):
            report("PASS", "in-patch", path)
        else:
            unique += 1
            report("FAIL", "unique", path)
    if tmp:
        import shutil
        shutil.rmtree(tmp, ignore_errors=True)
    if not changed:
        report("PASS", "on-main", "the worktree changed nothing since its base")
    size = subprocess.run(["du", "-sh", wt], capture_output=True, text=True).stdout.split("\t")[0].strip()
    report("INFO", "size", f"{wt}: {size or 'unmeasured'}")
    print(f"---- {unique} unique, {len(changed) - unique} carried: "
          + ("held" if unique else "a candidate for discard"))
    return 1 if unique else 0


def trial_merge(a):
    """Merge the worktree's state (HEAD plus every uncommitted change) onto REF with
    `git merge-tree --write-tree`, in a temporary index and object folder: the worktree, its index
    and the repository's own objects are never written. A conflict names the files."""
    import shutil
    import tempfile
    wt = a.worktree
    if not os.path.isdir(wt):
        report("FAIL", "worktree", f"{wt}: missing")
        return 1
    try:
        git(wt, "rev-parse", "--verify", "--quiet", a.ref + "^{commit}")
    except subprocess.CalledProcessError:
        report("FAIL", "ref", f"{a.ref}: not found in {wt} (fetch first)")
        return 1
    except OSError as e:
        report("FAIL", "worktree", f"{wt}: {e}")
        return 1
    tmp = tempfile.mkdtemp(prefix="trial-merge-")
    try:
        common = git(wt, "rev-parse", "--path-format=absolute", "--git-common-dir").decode().strip()
        env = dict(os.environ, GIT_INDEX_FILE=os.path.join(tmp, "index"),
                   GIT_OBJECT_DIRECTORY=os.path.join(tmp, "objects"),
                   GIT_ALTERNATE_OBJECT_DIRECTORIES=os.path.join(common, "objects"),
                   GIT_AUTHOR_NAME="trial-merge", GIT_AUTHOR_EMAIL="trial-merge@localhost",
                   GIT_COMMITTER_NAME="trial-merge", GIT_COMMITTER_EMAIL="trial-merge@localhost")
        os.makedirs(env["GIT_OBJECT_DIRECTORY"])

        def run(*args, check=True):
            return subprocess.run(["git", "--no-optional-locks", "-C", wt, *args],
                                  capture_output=True, env=env, check=check)

        head = git(wt, "rev-parse", "HEAD").decode().strip()
        run("read-tree", head)
        changed = set(git(wt, "diff", "--name-only", "-z", "HEAD").decode("utf-8", "surrogateescape").split("\0"))
        changed |= {path for code, path, _ in status_entries(wt)
                    if code == "??" and not path.startswith(DEFAULT_UNTRACKED_IGNORE)}
        changed = sorted(p for p in changed if p and not matches(p, a.ignore))
        for path in changed:
            full = os.path.join(wt, path)
            if os.path.isfile(full) and not os.path.islink(full):
                blob = run("hash-object", "-w", "--no-filters", "--", full).stdout.decode().strip()
                mode = "100755" if os.access(full, os.X_OK) else "100644"
                run("update-index", "--add", "--cacheinfo", f"{mode},{blob},{path}")
            else:
                run("update-index", "--force-remove", "--", path)
        tree = run("write-tree").stdout.decode().strip()
        state = run("commit-tree", tree, "-p", head, "-m", "trial merge").stdout.decode().strip()
        r = run("merge-tree", "--write-tree", "--name-only", "--no-messages", a.ref, state, check=False)
        out = r.stdout.decode("utf-8", "surrogateescape").splitlines()
        where = f"{wt} ({len(changed)} uncommitted file(s) on head {head[:8]}) onto {a.ref}"
        if r.returncode == 0:
            report("PASS", "merge", f"{where}: merges cleanly")
            return 0
        if r.returncode == 1:
            files = sorted(set(out[1:]))
            report("FAIL", "merge", f"{where}: would conflict in {len(files)} file(s): " + ", ".join(files)
                   + ". Relay no landing; take it to the decision place")
            return 1
        report("FAIL", "merge", f"git merge-tree failed (exit {r.returncode}): "
               f"{r.stderr.decode(errors='replace').strip()[:160]} (needs git 2.38 or later)")
        return 2
    except subprocess.CalledProcessError as e:
        report("FAIL", "merge", f"cannot build the worktree's state: "
               f"{(e.stderr or b'').decode(errors='replace').strip()[:160]}")
        return 2
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def squash(text):
    return " ".join(text.split())


def template_block(path=BRIEF_TEMPLATE):
    with open(path, encoding="utf-8") as f:
        text = f.read()
    m = re.search(r"```text\n(.*?)\n```", text, re.S)
    return m.group(1) if m else ""


def shared_never_items(path=SKILL_MD):
    """SKILL.md's shared Never list, one entry per item, as the brief must copy it."""
    with open(path, encoding="utf-8") as f:
        skill = f.read()
    start = skill.index("The shared list binds")
    start = skill.index("\n- ", start) + 1
    block = skill[start:skill.index("\n\nCoordinator only", start)]
    items = [squash(i) for i in re.split(r"(?m)^- ", block) if i.strip()]
    return [i.rstrip(";.") for i in items]


def check_test_scope(text, flat, cfg):
    """The brief's test wording against the project's own rule (proposal 4, 12/02/2026)."""
    scope = (cfg.get("test_scope") or "").strip()
    rules = cfg.get("brief_rules") or []
    if not scope and not rules:
        report("SKIP", "test scope", "the config has no test_scope or brief_rules: the brief's "
               "Test scope line is not checked")
        return
    if scope:
        if squash(scope) in flat:
            report("PASS", "test scope", "the config's test_scope is in the brief word for word")
        else:
            report("FAIL", "test scope", "the brief does not carry config test_scope word for word: "
                   f"{scope[:120]}")
    broken = []
    for r in rules:
        pattern = r.get("forbid")
        if not pattern:
            continue
        try:
            m = re.search(pattern, flat, re.IGNORECASE)
        except re.error as e:
            report("FAIL", "test scope", f"brief_rules entry {r.get('name') or pattern!r} is not a "
                   f"valid pattern: {e}")
            continue
        if m:
            broken.append(f"{r.get('name') or 'rule'}: \"{m.group(0)[:80]}\" breaks "
                          f"\"{(r.get('rule') or '').strip()[:120]}\"")
    if broken:
        report("FAIL", "test scope", "; ".join(broken))
    elif rules:
        report("PASS", "test scope", f"no wording breaks the {len(rules)} brief rule(s)")


def brief(a):
    with open(a.brief, encoding="utf-8") as f:
        text = f.read()
    flat = squash(text)
    missing = [line for line in BRIEF_REQUIRED if squash(line) not in flat]
    if missing:
        report("FAIL", "required", f"{len(missing)} template line(s) missing; rebuild the brief from "
               "references/brief.md: " + " | ".join(missing))
    else:
        report("PASS", "required", f"all {len(BRIEF_REQUIRED)} template lines present")
    # A brief copied from an earlier brief can carry a Never list older than SKILL.md's (11/29/2026,
    # finding 19: 3 of the run's last 5 briefs were built from an earlier brief).
    try:
        never = shared_never_items()
    except (OSError, ValueError) as e:
        report("FAIL", "never", f"cannot read the shared Never list from {SKILL_MD}: {e}")
    else:
        stale = [i for i in never if i not in flat]
        if stale:
            report("FAIL", "never", f"{len(stale)} of {len(never)} shared Never item(s) not copied as "
                   "SKILL.md words them now; copy the list from SKILL.md: "
                   + " | ".join(s[:70] for s in stale))
        else:
            report("PASS", "never", f"all {len(never)} shared Never items match SKILL.md")
    if getattr(a, "config", None):
        check_test_scope(text, flat, load_config(a.config))
    try:
        block = template_block()
        problem = "" if block else "it has no ```text block"
    except OSError as e:
        block, problem = "", str(e)
    fields = set(PLACEHOLDER.findall(block)) - SIDE_SESSION_FIELDS
    left = sorted(f for f in fields if f in text)
    if problem:
        report("FAIL", "placeholder", f"cannot compare with the template {BRIEF_TEMPLATE}: {problem}")
    elif left:
        report("FAIL", "placeholder", "unfilled template field(s): " + ", ".join(left))
    else:
        report("PASS", "placeholder", "no template field left unfilled")
    fails, passes = results.count("FAIL"), results.count("PASS")
    print(f"---- {fails} failed, {passes} passed, {results.count('SKIP')} skipped")
    return 1 if fails else 0


DEFAULT_CHECKPOINT_FROM_TOKENS = 200000
CHECKPOINT_AT = re.compile(r"checkpoint first written at:?\s*([\d,]+)", re.IGNORECASE)
CONTEXT_NOW = re.compile(r"\bnow\s+([\d,]+)")


def info_checkpoint(text, cfg):
    """INFO only: whether the side session started its checkpoint file near the configured figure.
    Readings are taken at steps, so a first write somewhat past the figure is normal; the
    coordinator judges how late is too late."""
    figure = cfg.get("checkpoint_from_tokens") or DEFAULT_CHECKPOINT_FROM_TOKENS
    m = CHECKPOINT_AT.search(text)
    if m:
        at = int(m.group(1).replace(",", ""))
        late = at - figure
        report("INFO", "checkpoint", f"first written at {at:,} (figure {figure:,})"
               + (f": {late:,} past the figure" if late > 0 else ""))
        return
    ctx = next((line for line in text.splitlines() if "**Context:**" in line), "")
    now = CONTEXT_NOW.search(ctx)
    if now and int(now.group(1).replace(",", "")) >= figure:
        report("INFO", "checkpoint", f"context reached {now.group(1)} (figure {figure:,}) but the "
               "note does not say when its checkpoint file was first written")


PLACEHOLDER_TIME = re.compile(r"(?<![\w:])\d{1,2}:[0-5]?[xX?]{1,2}(?![\w])")


def check_times(text, where):
    found = sorted(set(PLACEHOLDER_TIME.findall(text)))
    if found:
        report("FAIL", "times", f"{len(found)} placeholder time(s) in {where}: {', '.join(found[:10])}; "
               "write times from `date` in the same command that writes the line")
    else:
        report("PASS", "times", f"no placeholder times in {where}")


def run_state(a):
    with open(a.run_state, encoding="utf-8") as f:
        text = f.read()
    check_times(text, "the run-state file")
    for kind, ids in (("sessions", a.session), ("cards", a.card)):
        if not ids:
            continue
        missing = [i for i in ids if i not in text]
        report("FAIL" if missing else "PASS", kind,
               f"{len(ids) - len(missing)} of {len(ids)} named"
               + (f"; not in the file: {', '.join(missing)}" if missing else ""))
    if not (a.session or a.card):
        print("---- no sessions or cards compared: pass --session or --card")
        return 1 if "FAIL" in results else 3
    return 1 if "FAIL" in results else 0


DEFAULT_CARRY_SUMMARY_MAX_LINES = 40
AS_OF = re.compile(r"^\s*\**As of:?\**:?\s*(.+?)\s*$", re.M)


def carry(a):
    with open(a.carry, encoding="utf-8") as f:
        text = f.read()
    cfg = load_config(a.config)
    limit = int(cfg.get("carry_summary_max_lines") or DEFAULT_CARRY_SUMMARY_MAX_LINES)
    sections = [m.start() for m in re.finditer(r"(?m)^## ", text)]
    first = sections[0] if sections else -1
    if first < 0 or not text[first:].startswith("## Takeover summary"):
        report("FAIL", "summary", "the file does not start with a \"## Takeover summary\" section; "
               "write one at the top so a successor reads it instead of the whole file")
    else:
        end = sections[1] if len(sections) > 1 else len(text)
        body = [l for l in text[first:end].splitlines()[1:] if l.strip()]
        report("PASS", "summary", f"Takeover summary present ({len(body)} lines)")
        report("FAIL" if len(body) > limit else "PASS", "size",
               f"{len(body)} lines (limit {limit})"
               + ("; shorten it: move settled detail below" if len(body) > limit else ""))
        if a.chunk:
            m = AS_OF.search(text[first:end])
            if not m:
                report("FAIL", "current", "the summary has no \"As of:\" line naming its chunk")
            elif a.chunk.lower() in m.group(1).lower():
                report("PASS", "current", f"as of {m.group(1)}")
            else:
                report("FAIL", "current", f"the summary is as of {m.group(1)!r}, not {a.chunk}: "
                       "rewrite it for the chunk just recorded")
    print(f"---- {results.count('FAIL')} failed, {results.count('PASS')} passed")
    return 1 if "FAIL" in results else 0


# Weakened tests (12/06/2026, from ravenseat): a side session can delete a failing test or add a skip
# and still report green. These are WARN lines, never a FAIL on their own: some skips are deliberate.
DEFAULT_TEST_PATTERNS = {
    "definition": [r"^\s*@Test\b", r"^\s*(?:override\s+)?func\s+test\w*\s*\(",
                   r"^\s*(?:async\s+)?def\s+test\w*\s*\(", r"^\s*(?:it|test)\s*\(\s*['\"`]"],
    "skip": [r"\bXCTSkip", r"@Test\s*\(\s*\.disabled", r"\.disabled\s*\(", r"pytest\.mark\.skip",
             r"unittest\.skip", r"\b(?:it|test|describe)\.skip\s*\(", r"^\s*x(?:it|describe)\s*\("],
}
BASE_LINE = re.compile(r"^\W*Base:\W*([0-9a-f]{7,40})\b", re.MULTILINE)
MAX_UNTRACKED_BYTES = 1_000_000


def changed_lines(wt, base):
    """(removed, added) lines of the worktree against base: committed and uncommitted changes to
    tracked files, plus every line of an untracked file as added."""
    diff = git(wt, "diff", "--no-color", "--no-ext-diff", "-U0", base).decode("utf-8", "replace")
    removed, added = [], []
    for line in diff.splitlines():
        if line.startswith(("--- a/", "--- /dev/null", "+++ b/", "+++ /dev/null")):
            continue
        if line.startswith("-"):
            removed.append(line[1:])
        elif line.startswith("+"):
            added.append(line[1:])
    for code, path, _ in status_entries(wt):
        full = os.path.join(wt, path)
        if code == "??" and os.path.isfile(full) and os.path.getsize(full) <= MAX_UNTRACKED_BYTES:
            with open(full, encoding="utf-8", errors="replace") as f:
                added.extend(f.read().splitlines())
    return removed, added


def check_tests(text, cfg):
    wt = line_path_after(text, "Worktree")
    if not wt or not os.path.isdir(wt):
        report("SKIP", "tests", "no readable Worktree path (the worktree check says why)")
        return
    m = BASE_LINE.search(text)
    base = m.group(1) if m else "HEAD"
    pats = dict(DEFAULT_TEST_PATTERNS, **(cfg.get("test_patterns") or {}))
    try:
        definition = [re.compile(p) for p in pats["definition"]]
        skip = [re.compile(p) for p in pats["skip"]]
    except re.error as e:
        report("FAIL", "tests", f"config test_patterns has a bad pattern: {e}")
        return
    try:
        removed, added = changed_lines(wt, base)
    except (subprocess.CalledProcessError, OSError) as e:
        err = getattr(e, "stderr", b"") or b""
        report("SKIP", "tests", f"cannot diff {wt} against {base[:8]} "
               f"({err.decode(errors='replace').strip()[:120] or e})")
        return
    kept = {ln.strip() for ln in added}
    gone = [ln.strip() for ln in removed if any(p.search(ln) for p in definition) and ln.strip() not in kept]
    was = {ln.strip() for ln in removed}
    skips = [ln.strip() for ln in added if any(p.search(ln) for p in skip) and ln.strip() not in was]
    where = f"against {base[:8]}" + ("" if m else " (the note names no Base, so HEAD)")
    if gone:
        report("WARN", "tests", f"{len(gone)} test definition(s) removed {where}: "
               + "; ".join(g[:80] for g in gone[:5]) + (" ..." if len(gone) > 5 else "")
               + ". Ask the side session why before recording")
    if skips:
        report("WARN", "tests", f"{len(skips)} skip marker(s) added {where}: "
               + "; ".join(s[:80] for s in skips[:5]) + (" ..." if len(skips) > 5 else "")
               + ". Ask the side session why before recording")
    if not gone and not skips:
        report("INFO", "tests", f"no test definition removed and no skip marker added {where}")


def check(a):
    with open(a.note, encoding="utf-8") as f:
        text = f.read()
    cfg = load_config(a.config)
    check_hashes(text)
    check_worktree(text)
    check_fingerprint(text, cfg, a.no_fingerprint)
    check_likelihood(text, cfg)
    check_other_worktrees(text)
    check_tests(text, cfg)
    info_checkpoint(text, cfg)
    info_processes(cfg)
    info_slots(a.config)
    stamp = time.strftime("%m/%d/%Y %H:%M:%S %Z", time.localtime(os.stat(a.note).st_mtime))
    report("INFO", "stamp", f"note file modified {stamp}")
    fails, passes = results.count("FAIL"), results.count("PASS")
    print(f"---- {fails} failed, {passes} passed, {results.count('SKIP')} skipped")
    if fails:
        return 1
    if not passes:
        print("---- nothing was measured: re-measure this note by hand (exit 3)")
        return 3
    return 0


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("check")
    c.add_argument("note")
    c.add_argument("--config")
    c.add_argument("--no-fingerprint", action="store_true")
    w = sub.add_parser("worktree-hash")
    w.add_argument("worktree")
    b = sub.add_parser("brief")
    b.add_argument("brief")
    b.add_argument("--config", help="the project config: its test_scope and brief_rules are checked")
    cy = sub.add_parser("carry")
    cy.add_argument("carry")
    cy.add_argument("--config")
    cy.add_argument("--chunk", help="the chunk just recorded; the summary's As of line must name it")
    o = sub.add_parser("overlap")
    o.add_argument("--row", action="append", nargs="+", required=True, metavar="ITEM",
                   help="LABEL WORKTREE [OWNED ...]: one per running row; OWNED are repo-relative "
                        "paths, globs, or folders ending in /")
    o.add_argument("--stack", action="append", default=[], metavar="A,B",
                   help="two rows stacked on purpose (step 2.3); files they share are expected")
    o.add_argument("--ignore", action="append", default=[], metavar="GLOB",
                   help="leave out matching paths, e.g. files the worktree setup adds: "
                        "\".claude/*\" or the folder \".claude/\"")
    o.add_argument("--no-default-ignore", action="store_true",
                   help="count untracked files under .claude/ too (left out by default)")
    o.add_argument("--config")
    dc = sub.add_parser("discard-check")
    dc.add_argument("worktree")
    dc.add_argument("--ref", required=True, help="the remote's main, e.g. origin/main (fetch first)")
    dc.add_argument("--base", help="the commit the patches apply on (default: merge base of HEAD and REF)")
    dc.add_argument("--patch", action="append", default=[], help="a recorded patch, in landing order")
    dc.add_argument("--ignore", action="append", default=[], metavar="GLOB",
                    help="leave out matching paths, e.g. \".claude/\" or \"build/\"")
    tm = sub.add_parser("trial-merge")
    tm.add_argument("worktree")
    tm.add_argument("--ref", required=True, help="the remote's main, e.g. origin/main (fetch first)")
    tm.add_argument("--ignore", action="append", default=[], metavar="GLOB",
                    help="leave out matching uncommitted paths, e.g. \"build/\"")
    rs = sub.add_parser("run-state")
    rs.add_argument("run_state")
    rs.add_argument("--session", action="append", default=[], metavar="ID",
                    help="a side session this coordinator started (list_sessions), finished ones too")
    rs.add_argument("--card", action="append", default=[], metavar="TASK_ID",
                    help="a card this coordinator proposed")
    a = p.parse_args()
    if a.cmd == "discard-check":
        return discard_check(a)
    if a.cmd == "trial-merge":
        return trial_merge(a)
    if a.cmd == "run-state":
        return run_state(a)
    if a.cmd == "carry":
        return carry(a)
    if a.cmd == "overlap":
        return overlap(a)
    if a.cmd == "brief":
        return brief(a)
    if a.cmd == "worktree-hash":
        got, n, head = worktree_hash(a.worktree)
        print(f"worktree-hash {got} files={n} head={head}")
        return 0
    return check(a)


if __name__ == "__main__":
    sys.exit(main())
