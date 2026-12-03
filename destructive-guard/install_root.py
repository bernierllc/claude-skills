"""Install the destructive guard as an immutable root-owned release named in Claude Code managed settings.

Run through install-root.sh with sudo:
  sudo destructive-guard/install-root.sh <tag> <sha>   install or switch to the release at <sha>
  sudo destructive-guard/install-root.sh --uninstall   remove the guard's managed-settings handler

Every step is safe to rerun. Releases live in /usr/local/libexec/agent-guard/releases/<sha>/ and are
never modified once installed; going back to an older release is reinstalling its tag. The release
files are read from git objects at <sha>, and every object is re-hashed here, so a tampered checkout
cannot hand root different bytes for that sha.

Tests set AGENT_GUARD_TEST_ROOT (refused when running as root): every path is placed under that
directory, the current user stands in for root and SUDO_USER, AGENT_GUARD_TEST_CLAUDE_VERSION stands
in for `claude --version`, and <root>/home is the user's home.

Runs under `/usr/bin/python3 -I -S` (3.9): standard library only.
"""
import hashlib
import json
import os
import pwd
import re
import shlex
import shutil
import stat
import subprocess
import sys

MIN_CLAUDE = (2, 1, 295)  # first release with onFailure: "block" on hooks
RELEASES = "/usr/local/libexec/agent-guard/releases"
SETTINGS = "/Library/Application Support/ClaudeCode/managed-settings.json"
# created one level at a time when missing; existing levels are only re-checked (on a real Mac, /usr,
# /usr/local and /Library/Application Support/ClaudeCode already exist)
CREATE_LEVELS = ("/usr", "/usr/local", "/usr/local/libexec", "/usr/local/libexec/agent-guard", RELEASES,
                 "/Library", "/Library/Application Support", os.path.dirname(SETTINGS))
GUARD = "destructive-guard.py"
GUARD_CMD = "/usr/bin/python3 -I -S " + RELEASES + "/{sha}/" + GUARD
GUARD_RE = re.compile(re.escape(RELEASES) + r"/([0-9a-f]{40})/" + re.escape(GUARD))
GUARD_CMD_RE = re.compile(r"/usr/bin/python3 -I -S " + GUARD_RE.pattern)
MANIFEST = "MANIFEST.sha256"
SRC_DIR = ("destructive-guard", "scripts")  # the release is this directory of the repo at <sha>
GIT = "/usr/bin/git"
HERE = os.path.dirname(os.path.abspath(__file__))


class Refuse(Exception):
    pass


# ---------- environment: real (root via sudo) or test (temp root) ----------

TEST_ROOT = os.environ.get("AGENT_GUARD_TEST_ROOT")


def setup():
    """-> (root prefix, user name, user home, owner uid accepted for privileged paths)."""
    if TEST_ROOT:
        if os.geteuid() == 0:
            raise Refuse("AGENT_GUARD_TEST_ROOT is set while running as root")
        root = os.path.realpath(TEST_ROOT)
        return root, pwd.getpwuid(os.getuid()).pw_name, os.path.join(root, "home"), {0, os.getuid()}
    if os.geteuid() != 0:
        raise Refuse("run it with sudo")
    user = os.environ.get("SUDO_USER", "")
    if not user or user == "root":
        raise Refuse("run it with sudo from your own account (SUDO_USER must name a non-root user)")
    return "", user, pwd.getpwnam(user).pw_dir, {0}


def P(root, path):
    return root + path


def as_user(user, argv):
    """argv run as the invoking user (sudo drops back to them; in test mode we already are them)."""
    return argv if TEST_ROOT else ["/usr/bin/sudo", "-u", user, "-H", "--"] + argv


def run(argv, **kw):
    r = subprocess.run(argv, capture_output=True, cwd="/", **kw)
    if r.returncode:
        err = r.stderr.decode(errors="replace") if isinstance(r.stderr, bytes) else r.stderr
        raise Refuse(f"`{' '.join(argv)}` failed ({r.returncode}): {err.strip()[:500]}")
    return r.stdout


# ---------- preflight ----------

def claude_version(user):
    if TEST_ROOT:
        out = os.environ.get("AGENT_GUARD_TEST_CLAUDE_VERSION", "")
    else:
        out = run(["/usr/bin/sudo", "-i", "-u", user, "claude", "--version"]).decode(errors="replace")
    m = re.search(r"(\d+)\.(\d+)\.(\d+)", out)
    if not m:
        raise Refuse(f"could not read the Claude Code version from {out.strip()[:200]!r}")
    v = tuple(int(x) for x in m.groups())
    if v < MIN_CLAUDE:
        raise Refuse(f"Claude Code {'.'.join(map(str, v))} is older than {'.'.join(map(str, MIN_CLAUDE))} "
                     "(onFailure: \"block\" needs it): upgrade Claude Code first")
    return v


def check_dir(path, owners):
    """Refuse unless `path` is a real directory, owned by an accepted owner, without g/o write or an ACL."""
    st = os.lstat(path)
    if not stat.S_ISDIR(st.st_mode):
        raise Refuse(f"{path} is not a directory")
    if st.st_uid not in owners:
        raise Refuse(f"{path} is owned by uid {st.st_uid}, not root")
    if st.st_mode & 0o022:
        raise Refuse(f"{path} is group- or world-writable ({stat.filemode(st.st_mode)})")
    lines = run(["/bin/ls", "-lde", path]).decode(errors="replace").splitlines()
    if len(lines) != 1 or "+" in lines[0].split()[0]:
        raise Refuse(f"{path} has an ACL: {' / '.join(lines)}")


def check_ancestors(path, owners):
    """Check every existing ancestor of `path` (after realpath), from / down."""
    existing = path
    while not os.path.lexists(existing):
        existing = os.path.dirname(existing)
    real = os.path.realpath(existing)
    parts = [p for p in real.split("/") if p]
    for i in range(len(parts) + 1):
        level = "/" + "/".join(parts[:i])
        if os.path.isdir(level):
            check_dir(level, owners)
    return real


def ensure_dirs(root, owners, levels):
    """Create each missing level with install -d, one level at a time, re-checking it."""
    for level in levels:
        path = P(root, level)
        if not os.path.isdir(path):
            argv = ["/usr/bin/install", "-d", "-m", "0755", path]
            if not TEST_ROOT:
                argv[2:2] = ["-o", "root", "-g", "wheel"]
            run(argv)
            print(f"created {path}")
        check_dir(path, owners)


# ---------- the release, read from hash-verified git objects ----------

def git_object(repo, user, kind, oid):
    data = run(as_user(user, ["/usr/bin/env", "GIT_NO_REPLACE_OBJECTS=1", GIT, "-C", repo, "cat-file", kind, oid]))
    if hashlib.sha1(b"%s %d\0" % (kind.encode(), len(data)) + data).hexdigest() != oid:
        raise Refuse(f"git {kind} {oid} does not hash to its id: the repository at {repo} is corrupt or altered")
    return data


def tree_entries(data):
    out, i = {}, 0
    while i < len(data):
        sp, nul = data.index(b" ", i), data.index(b"\0", i)
        out[data[sp + 1:nul].decode()] = (data[i:sp].decode(), data[nul + 1:nul + 21].hex())
        i = nul + 21
    return out


def release_files(repo, user, tag, sha):
    """-> {name: bytes} for the release directory at <sha>, after checking <tag> resolves to <sha>."""
    if not re.fullmatch(r"[0-9a-f]{40}", sha):
        raise Refuse(f"<sha> must be a full 40-character lowercase commit id, got {sha!r}")
    if tag.startswith("-") or not tag:
        raise Refuse(f"bad tag {tag!r}")
    got = run(as_user(user, ["/usr/bin/env", "GIT_NO_REPLACE_OBJECTS=1", GIT, "-C", repo, "rev-parse",
                             "--verify", "--end-of-options", f"refs/tags/{tag}^{{commit}}"])).decode().strip()
    if got != sha:
        raise Refuse(f"tag {tag} is commit {got}, not {sha}")
    commit = git_object(repo, user, "commit", sha)
    tree = re.match(rb"tree ([0-9a-f]{40})\n", commit)
    if not tree:
        raise Refuse(f"commit {sha} has no tree line")
    oid = tree.group(1).decode()
    for part in SRC_DIR:
        entry = tree_entries(git_object(repo, user, "tree", oid)).get(part)
        if not entry or entry[0] != "40000":
            raise Refuse(f"commit {sha} has no {'/'.join(SRC_DIR)} directory")
        oid = entry[1]
    files = {}
    for name, (mode, boid) in tree_entries(git_object(repo, user, "tree", oid)).items():
        if mode not in ("100644", "100755") or name == MANIFEST:
            raise Refuse(f"{'/'.join(SRC_DIR)}/{name} at {sha} is not a plain file (mode {mode})")
        files[name] = git_object(repo, user, "blob", boid)
    if GUARD not in files:
        raise Refuse(f"commit {sha} has no {'/'.join(SRC_DIR)}/{GUARD}")
    return files


def file_mode(name):
    return 0o755 if name == GUARD else 0o644


def manifest_text(files):
    return "".join(f"{hashlib.sha256(files[n]).hexdigest()}  {n}\n" for n in sorted(files))


def verify_release(path, owners):
    """Refuse unless the release directory matches its manifest exactly: file set, hashes, owners and modes."""
    check_dir(path, owners)
    if stat.S_IMODE(os.lstat(path).st_mode) != 0o755:
        raise Refuse(f"{path} is not mode 0755")
    try:
        with open(os.path.join(path, MANIFEST)) as f:
            lines = f.read().splitlines()
    except FileNotFoundError:
        raise Refuse(f"{path} has no {MANIFEST}") from None
    want = {}
    for line in lines:
        m = re.fullmatch(r"([0-9a-f]{64})  ([^/\0]+)", line)
        if not m:
            raise Refuse(f"{path}/{MANIFEST} has a malformed line: {line!r}")
        want[m.group(2)] = m.group(1)
    names = set(os.listdir(path)) - {MANIFEST}
    if names != set(want):
        raise Refuse(f"{path} holds {sorted(names)}, its manifest lists {sorted(want)}")
    for name in [MANIFEST] + sorted(names):
        st = os.lstat(os.path.join(path, name))
        mode = 0o644 if name == MANIFEST else file_mode(name)
        if not stat.S_ISREG(st.st_mode) or st.st_uid not in owners or stat.S_IMODE(st.st_mode) != mode:
            raise Refuse(f"{path}/{name} is not a regular file owned by root with mode {oct(mode)}")
    for name, digest in want.items():
        with open(os.path.join(path, name), "rb") as f:
            if hashlib.sha256(f.read()).hexdigest() != digest:
                raise Refuse(f"{path}/{name} does not match its manifest")


def write_file(path, data, mode):
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, mode)
    with os.fdopen(fd, "wb") as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
    os.chmod(path, mode)  # the umask may have narrowed it
    if not TEST_ROOT:
        os.chown(path, 0, 0)


def stage_release(root, owners, user, files, sha):
    final = P(root, f"{RELEASES}/{sha}")
    if os.path.lexists(final):
        verify_release(final, owners)
        with open(os.path.join(final, MANIFEST)) as f:
            if f.read() != manifest_text(files):  # self-consistent, but not the bytes fetched for this sha
                raise Refuse(f"{final} holds files that differ from release {sha}: remove that directory, then rerun")
        print(f"release {sha} already installed and verified: reusing it")
        return
    tmp = final + ".tmp"
    if os.path.lexists(tmp):
        shutil.rmtree(tmp)  # left by an interrupted run; nothing references it
    os.mkdir(tmp, 0o755)
    os.chmod(tmp, 0o755)
    if not TEST_ROOT:
        os.chown(tmp, 0, 0)
    for name, data in files.items():
        write_file(os.path.join(tmp, name), data, file_mode(name))
    # -B: the self-test must not leave __pycache__ in the release
    out = run(as_user(user, ["/usr/bin/python3", "-I", "-S", "-B", os.path.join(tmp, GUARD), "--selftest"]))
    print(f"self-test: {out.decode(errors='replace').strip()}")
    write_file(os.path.join(tmp, MANIFEST), manifest_text(files).encode(), 0o644)
    verify_release(tmp, owners)
    os.rename(tmp, final)
    print(f"installed release {final}")


# ---------- managed settings ----------

def load_settings(path):
    try:
        with open(path) as f:
            data = json.load(f)
    except FileNotFoundError:
        return {}
    except ValueError as e:
        raise Refuse(f"{path} is not valid JSON ({e}): fix it by hand first") from None
    if not isinstance(data, dict):
        raise Refuse(f"{path} is not a JSON object")
    return data


def is_guard(handler):
    return isinstance(handler, dict) and isinstance(handler.get("command"), str) \
        and GUARD_CMD_RE.fullmatch(handler["command"]) is not None


def blocks_of(data, path):
    hooks = data.get("hooks", {})
    if not isinstance(hooks, dict):
        raise Refuse(f"{path}: `hooks` is not an object")
    blocks = hooks.get("PreToolUse", [])
    if not isinstance(blocks, list) or not all(isinstance(b, dict) and isinstance(b.get("hooks", []), list)
                                               for b in blocks):
        raise Refuse(f"{path}: `hooks.PreToolUse` is not a list of matcher blocks")
    return blocks


def find_guard(data, path):
    """-> [(block index, handler index, sha)] for exact guard handlers; refuses on any ambiguity."""
    hits = []
    for i, block in enumerate(blocks_of(data, path)):
        for j, h in enumerate(block.get("hooks", [])):
            if is_guard(h):
                hits.append((i, j, GUARD_CMD_RE.fullmatch(h["command"]).group(1)))
            elif GUARD in json.dumps(h):
                raise Refuse(f"{path}: a PreToolUse handler names {GUARD} but is not the exact guard command "
                             f"({json.dumps(h)[:300]}): fix it by hand")
    if len(hits) > 1:
        raise Refuse(f"{path}: {len(hits)} guard handlers; expected at most one: fix it by hand")
    if hits and blocks_of(data, path)[hits[0][0]].get("matcher") != "Bash":
        raise Refuse(f"{path}: the guard handler sits in a block whose matcher is not exactly \"Bash\", "
                     "which leaves Bash unguarded: fix it by hand")
    return hits


def without_guard(data):
    """A copy with the guard handler removed and any container that removal emptied dropped."""
    data = json.loads(json.dumps(data))
    blocks = data.get("hooks", {}).get("PreToolUse")
    if not isinstance(blocks, list):
        return data
    kept, removed = [], False
    for block in blocks:
        hs = block.get("hooks", [])
        rest = [h for h in hs if not is_guard(h)]
        if len(rest) < len(hs):
            removed = True
            block["hooks"] = rest
        if rest or len(rest) == len(hs):
            kept.append(block)
    data["hooks"]["PreToolUse"] = kept
    if removed and not kept:
        del data["hooks"]["PreToolUse"]
        if not data["hooks"]:
            del data["hooks"]
    return data


def guard_handler(sha):
    return {"type": "command", "command": GUARD_CMD.format(sha=sha), "timeout": 10, "onFailure": "block"}


def with_guard(data, hits, sha):
    new = json.loads(json.dumps(data))
    if hits:
        i, j, _ = hits[0]
        new["hooks"]["PreToolUse"][i]["hooks"][j] = guard_handler(sha)
    else:
        new.setdefault("hooks", {}).setdefault("PreToolUse", []).append({"matcher": "Bash",
                                                                         "hooks": [guard_handler(sha)]})
    return new


def validate(tmp, old, mode, root, owners, sha=None):
    """Re-read the written temp file; both modes require everything but the guard handler unchanged."""
    new = load_settings(tmp) if os.path.exists(tmp) else {}
    if without_guard(new) != without_guard(old):
        raise Refuse(f"{tmp}: a key or handler other than the guard's would change")
    hits = find_guard(new, tmp)
    if mode == "install":
        if len(hits) != 1 or hits[0][2] != sha:
            raise Refuse(f"{tmp}: expected exactly one guard handler naming {sha}")
        i, j, _ = hits[0]
        if new["hooks"]["PreToolUse"][i]["hooks"][j] != guard_handler(sha):
            raise Refuse(f"{tmp}: the guard handler is not exactly {json.dumps(guard_handler(sha))}")
        verify_release(P(root, f"{RELEASES}/{sha}"), owners)
    elif hits:
        raise Refuse(f"{tmp}: a guard handler is still present")


def switch(root, owners, old, new, mode, sha=None):
    path = P(root, SETTINGS)
    tmp = path + ".tmp"
    if os.path.lexists(tmp):
        os.unlink(tmp)  # left by an interrupted run; never referenced
    try:
        if new:
            write_file(tmp, (json.dumps(new, indent=2) + "\n").encode(), 0o644)
        validate(tmp, old, mode, root, owners, sha)
        if TEST_ROOT and os.environ.get("AGENT_GUARD_TEST_KILL_BEFORE_RENAME"):
            os._exit(137)  # test hook: an install killed between the temp write and the rename
        if new:
            os.rename(tmp, path)
        elif os.path.lexists(path):
            os.unlink(path)  # nothing else remained in it
            print(f"removed {path}: nothing else was in it")
        dfd = os.open(os.path.dirname(path), os.O_RDONLY)
        try:
            os.fsync(dfd)
        finally:
            os.close(dfd)
    finally:
        if os.path.lexists(tmp):
            os.unlink(tmp)


# ---------- the two commands ----------

def install(tag, sha):
    root, user, _home, owners = setup()
    v = claude_version(user)
    print(f"Claude Code {'.'.join(map(str, v))}")
    repo = run(as_user(user, [GIT, "-C", HERE, "rev-parse", "--show-toplevel"])).decode().strip()
    files = release_files(repo, user, tag, sha)
    check_ancestors(P(root, RELEASES), owners)
    check_ancestors(P(root, SETTINGS), owners)
    old = load_settings(P(root, SETTINGS))
    hits = find_guard(old, P(root, SETTINGS))  # refuses on ambiguity before anything changes
    ensure_dirs(root, owners, CREATE_LEVELS)
    stage_release(root, owners, user, files, sha)
    if hits and hits[0][2] == sha and old == with_guard(old, hits, sha):
        print(f"managed settings already run release {sha}: nothing to switch")
        return 0
    switch(root, owners, old, with_guard(old, hits, sha), "install", sha)
    print(f"managed settings now run {GUARD_CMD.format(sha=sha)}")
    return 0


def user_guard_present(home):
    """True when the user's ~/.claude/settings.json has a guard hook whose script exists."""
    try:
        with open(os.path.join(home, ".claude", "settings.json")) as f:
            data = json.load(f)
    except FileNotFoundError:
        return False
    except ValueError as e:
        raise Refuse(f"{home}/.claude/settings.json is not valid JSON ({e})") from None
    pre = data.get("hooks", {}).get("PreToolUse", []) if isinstance(data, dict) else []
    for block in pre if isinstance(pre, list) else []:
        if not isinstance(block, dict) or block.get("matcher") != "Bash":  # only an exact Bash matcher guards Bash
            continue
        for h in block.get("hooks", []):
            cmd = h.get("command") if isinstance(h, dict) else None
            if not isinstance(cmd, str) or GUARD not in cmd:
                continue
            if re.search(r"[;&|`$()<>]", cmd.replace("${HOME}", "").replace("$HOME", "")):
                continue  # shell operators could skip or override the guard's exit code
            if re.search(r"['\"\\]", cmd):
                continue  # quoting decides whether $HOME expands; only an unquoted command is read
            toks = shlex.split(cmd)
            toks = toks[1:] if toks and os.path.basename(toks[0]) == "env" else toks
            # the guard must be what runs: the hook's program, or the script a python interpreter runs
            i = next((k for k, t in enumerate(toks) if t.endswith(GUARD)), None)
            # only flags that still run the script (-V, --version, -c, -m would not); nothing after the guard
            if i is None or i != len(toks) - 1 or not (i == 0 or (
                    re.fullmatch(r"python3?(\.\d+)?", os.path.basename(toks[0]))
                    and all(t in ("-I", "-S", "-s", "-E", "-B", "-u") for t in toks[1:i]))):
                continue
            tok = toks[i].replace("$HOME", home).replace("${HOME}", home)
            tok = home + tok[1:] if tok.startswith("~/") else tok
            if os.path.isfile(tok):
                return True
    return False


def uninstall():
    root, _user, home, owners = setup()
    check_ancestors(P(root, SETTINGS), owners)
    old = load_settings(P(root, SETTINGS))
    hits = find_guard(old, P(root, SETTINGS))
    if not hits:
        print("managed settings have no guard handler: nothing to uninstall")
        return 0
    if not user_guard_present(home):
        raise Refuse("your ~/.claude/settings.json no longer has the user guard hook (or its script is gone), "
                     "so uninstalling would leave Bash unguarded")
    switch(root, owners, old, without_guard(old), "uninstall")
    print("guard handler removed from managed settings")
    return 0


def main(argv):
    try:
        if argv == ["--uninstall"]:
            return uninstall()
        if len(argv) == 2 and not argv[0].startswith("-"):
            return install(*argv)
        print(__doc__.split("\n\n")[1], file=sys.stderr)
        return 64
    except Refuse as e:
        print(f"install-root: refused: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
