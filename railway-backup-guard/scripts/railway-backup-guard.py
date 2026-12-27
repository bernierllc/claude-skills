#!/usr/bin/env python3
"""PreToolUse guard: no Railway data-store delete without a verified local backup.

Matt's rule (2026-12-02): back up a Redis or Postgres before deleting it. The nevar-billing Postgres
was deleted without a pg_dump the same day because nothing enforced it; this hook does.

Deletes go through the Railway MCP tools, which name their target:
  mcp__railway__delete-service, mcp__railway__delete-volume, mcp__railway__delete-bucket
  (a delete must say staged: false; a staged one applies later without another check). Those are checked.
Bash is not a checked path: any command line holding both the words `railway` and `delete` (after
quotes and backslashes are dropped), a GraphQL serviceDelete / volumeDelete / projectDelete /
environmentDelete mutation call, or a request to backboard.railway.* whose body comes from a file is
blocked outright, with a pointer to the MCP tools. The hook does not parse shell: three review rounds
of a parser each found a form it missed (wrappers, redirections, combined shell flags), so the rule is
crude on purpose. It also blocks prose that names both words; put such text in a file
(gh ... --body-file). It guards against an agent's honest mistake; a deliberately hidden request (a
script file, an encoded body) is out of its reach.

A target is a data store when Railway reports a volume mounted on it (the API's own answer). Each one
needs a verified backup at
  ~/backups/railway/<project name>/<environment name>/<service name>/<YYYY-MM-DD>/<file>
a volume delete (mcp__railway__delete-volume) always uses <service name> = volume-<volumeId>; a bucket uses
  ~/backups/railway/<project name>/<environment name>/bucket-<bucketId>/<YYYY-MM-DD>/<file>.tar.gz or .tgz
(a bucket is per environment: a delete naming no environment needs one for every environment)
The project is read with `railway api`, so the hook holds no token and uses whatever login the CLI has.
The file must be a regular file and every directory from ~/backups/railway down a real directory (no
symlinks), dirs mode 700, file mode 600, under 24 h old, of the store's format (a service named
*postgres* or *pg* needs .dump, *redis* needs .rdb), and read back whole: .dump lists at least one
entry and `pg_restore --file /dev/null` reads every block, .rdb has the REDIS header, the EOF opcode and
a matching CRC-64 checksum, a tarball is read whole (gzip CRC-32). All checks of one call share a DEADLINE below the hook's
registered timeout; running out blocks. Register it with "onFailure": "block" and "timeout": 600, so a
hook that is killed or cannot start blocks too (Claude Code otherwise lets the call through).

There is no override marker: a missing backup is fixed by taking one. Any failure, including an
unreadable API, an unexpected event or an internal error, blocks (exit 2; stderr is what the agent sees).

Self-test: python3 railway-backup-guard.py --selftest
"""
import datetime
import json
import os
import re
import stat
import subprocess
import sys
import time

ROOT = os.path.expanduser("~/backups/railway")
MAX_AGE = 24 * 3600
MCP_TOOLS = {"mcp__railway__delete-service", "mcp__railway__delete-volume", "mcp__railway__delete-bucket"}
# a mutation call, not prose: the name followed by its argument list
GQL_DELETE = re.compile(r"\b(serviceDelete|volumeDelete|projectDelete|environmentDelete)\s*\(")
BACKBOARD = re.compile(r"backboard\.railway\.(com|app)")
# buckets and volumes can also be removed by an environment patch, so any mutation to the API is blocked
MUTATION = re.compile(r"\bmutation\b", re.I)
RAILWAY_API = re.compile(r"\brailway\s+api\b")
# file, stdin, variable or command-substitution input hides the query text from this check
API_INPUT = re.compile(r"[<@`$]|--file\b|\s-f\s")
FILE_BODY = re.compile(r"(?:-d|--data(?:-binary|-raw|-urlencode)?|--json|-T|--upload-file)[\s=]*['\"]?@")
# both words anywhere in the line, once quoting is gone: `rail"way" de\\lete` is still caught
# (`railway volume` also accepts remove and rm)
CLI_WORDS = (re.compile(r"(?<![\w.-])railway(?![\w./-])"),re.compile(r"\b(delete|remove|rm)\b"))
HOOK_BUDGET = 540  # seconds; the hook is registered with "timeout": 600
# Allow list: the only railway subcommands Bash may run. `api` passes here and is then held to an inline
# read query by RAILWAY_API above. A path such as ~/backups/railway/x is not a command word.
READ_ONLY = {"whoami", "status", "logs", "list", "version", "help", "docs", "api"}
RAILWAY_CMD = re.compile(r"(?<![\w.-])railway(?![\w./-])((?:\s+-\S+)*)\s*(\S*)")


def cli_delete(cmd):
    bare = re.sub(r"[\\'\"]", "", cmd)
    return all(w.search(bare) for w in CLI_WORDS)


def cli_not_read_only(cmd):
    """True when any `railway <word>` in the line names a subcommand outside READ_ONLY (empty is help)."""
    bare = re.sub(r"[\\'\"]", "", cmd)
    # a flag before the subcommand (`railway -s api redeploy`) hides it behind the flag's value: not allowed
    return any((m.group(1).strip() and m.group(2)) or (m.group(2) and m.group(2) not in READ_ONLY)
               for m in RAILWAY_CMD.finditer(bare))


class Deadline:
    """Seconds left for this call's checks; raises Unreadable (so the call blocks) when they run out."""

    def __init__(self, budget=HOOK_BUDGET):
        self.end = time.monotonic() + budget

    def left(self):
        left = self.end - time.monotonic()
        if left <= 0:
            raise Unreadable("ran out of time verifying the backup; check it by hand or retry")
        return left

PROJECT_Q = """query($id:String!){project(id:$id){name
 environments{edges{node{id name}}}
 services{edges{node{id name}}}
 volumes{edges{node{id name volumeInstances{edges{node{serviceId environmentId}}}}}}}}"""


class Unreadable(Exception):
    pass


def gql(query, variables, cli="railway"):
    """Read through `railway api`: the CLI holds the login (env token, config file, or a wrapper on PATH),
    so the hook never sees, stores or sends a token. Any failure blocks the delete: fail closed."""
    try:
        r = subprocess.run([cli, "api", "--compact", "--variables", json.dumps(variables), query],
                           capture_output=True, text=True, timeout=30)
        body = json.loads(r.stdout)
    except Exception as e:  # not installed, timeout, not JSON; class name only, never the text
        raise Unreadable(f"`railway api` failed to run ({e.__class__.__name__}); check `railway whoami`")
    if r.returncode != 0 or not isinstance(body, dict) or body.get("errors") or not body.get("data"):
        raise Unreadable("`railway api` returned an error or no data; check `railway whoami`")
    return body["data"]


def project(pid, read=gql):
    p = read(PROJECT_Q, {"id": pid}).get("project")
    if not p:
        raise Unreadable(f"project {pid} not found")
    edges = lambda k: [e["node"] for e in p[k]["edges"]]
    return {"name": p["name"], "envs": {e["id"]: e["name"] for e in edges("environments")},
            "services": {s["id"]: s["name"] for s in edges("services")},
            "volumes": {v["id"]: [(x["node"]["serviceId"], x["node"]["environmentId"])
                                  for x in v["volumeInstances"]["edges"]] for v in edges("volumes")}}


def data_targets(p, service=None, volume=None, env=None):
    """(service id, env id) pairs that hold a volume and fall inside the delete."""
    out = set()
    for vid, insts in p["volumes"].items():
        for sid, eid in insts:
            if (volume and vid != volume) or (service and sid != service) or (env and eid != env):
                continue
            out.add((sid, eid))
    return sorted(out)


def formats(store):
    """Backup suffixes acceptable for a store, from its name."""
    n = store.lower()
    if n.startswith("bucket-"):
        return (".tar.gz", ".tgz")  # gzip carries a CRC-32 over the whole stream; a plain .tar checks no data
    if "postgres" in n or re.search(r"(^|[-_ ])pg($|[-_ ])", n):
        return (".dump",)
    if "redis" in n:
        return (".rdb",)
    return (".dump", ".rdb", ".tar.gz", ".tgz")  # a plain .tar carries no checksum, so it is not accepted


def _crc64_table():
    poly, table = 0x95AC9329AC4BC9B5, []  # Redis's CRC-64/Jones, reflected
    for i in range(256):
        c = i
        for _ in range(8):
            c = (c >> 1) ^ poly if c & 1 else c >> 1
        table.append(c)
    return table


CRC64 = _crc64_table()


def crc64(data, crc=0):
    for b in data:
        crc = CRC64[(crc ^ b) & 0xFF] ^ (crc >> 8)
    return crc


def rdb_ok(path, deadline):
    """REDISnnnn header, EOF opcode, and the trailing CRC-64 matching the whole file before it.

    Redis writes the checksum last, over every byte, so a truncated or corrupted record fails it.
    A zero checksum (rdbchecksum no) cannot be verified and is refused.
    shortcut: a pure-Python CRC runs at a few MB/s; fine for the stores we back up, use
    redis-check-rdb if a backup grows past a few hundred MB.
    """
    with open(path, "rb") as f:
        data = f.read()
    if len(data) < 18 or re.fullmatch(rb"REDIS\d{4}", data[:9]) is None or data[-9:-8] != b"\xff":
        return False
    want, crc, body = int.from_bytes(data[-8:], "little"), 0, memoryview(data)[:-8]
    for i in range(0, len(body), 1 << 20):
        deadline.left()
        crc = crc64(body[i:i + (1 << 20)], crc)
    return want != 0 and crc == want


def verify_file(path, now, allowed, deadline):
    st = os.lstat(path)
    if not stat.S_ISREG(st.st_mode) or st.st_size == 0:
        return "empty, a symlink, or not a regular file"
    if stat.S_IMODE(st.st_mode) & 0o077:
        return "mode is not 600"
    if now - st.st_mtime > MAX_AGE:
        return "older than 24 h"
    name = path.lower()
    if not name.endswith(allowed):
        return f"wrong backup type for this store (want {' / '.join(allowed)})"
    if name.endswith(".dump"):
        r = subprocess.run(["pg_restore", "--list", path], capture_output=True, text=True, timeout=deadline.left())
        toc = [l for l in r.stdout.splitlines() if l.strip() and not l.startswith(";")]
        if r.returncode != 0 or not toc:
            return "pg_restore --list failed or listed nothing"
        # pg_dump --schema-only lists tables but no TABLE DATA entries, so it holds no rows
        if not any(" TABLE DATA " in l for l in toc):
            return "dump has no TABLE DATA entries (schema-only, or no tables)"
        # --list reads only the TOC; a dump cut off after it still lists, so read every data block too
        r = subprocess.run(["pg_restore", "--file", os.devnull, path], capture_output=True, text=True,
                           timeout=deadline.left())
        return None if r.returncode == 0 else "pg_restore cannot read the whole archive (truncated or corrupt)"
    if name.endswith(".rdb"):
        return None if rdb_ok(path, deadline) else "not a complete RDB file (header, EOF opcode or CRC-64 checksum)"
    # extract to nowhere: reads every byte, so gzip's CRC-32 catches a corrupt or truncated archive
    # `gzip -t` checks the CRC-32 and rejects a plain tar named .tgz (bsdtar accepts both)
    r = subprocess.run(["gzip", "-t", path], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                       timeout=deadline.left())
    if r.returncode != 0:
        return "not a valid gzip file (truncated, corrupt, or not gzip)"
    r = subprocess.run(["tar", "-xzOf", path], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                       timeout=deadline.left())
    return None if r.returncode == 0 else "tar cannot read the whole archive"


def real_dir(path):
    """None for a real (not symlinked) directory with mode 700, else the reason it is not."""
    st = os.lstat(path)
    if stat.S_ISLNK(st.st_mode) or not stat.S_ISDIR(st.st_mode):
        return "a symlink or not a directory"
    if stat.S_IMODE(st.st_mode) & 0o077:
        return "not mode 700"
    return None


def backup_ok(root, parts, now, deadline, allowed=None):
    """(ok, detail) for the newest verifiable file under root/<parts...>/<date>/."""
    for part in parts:
        if not part or part in (".", "..") or "/" in part or "\0" in part:
            return False, f"unsafe path component {part!r}"
    d = root
    for part in ["", *parts]:
        d = os.path.join(d, part) if part else d
        if not os.path.lexists(d):
            return False, f"{d}: no directory"
        bad = real_dir(d)
        if bad:
            return False, f"{d}: {bad}"
    allowed, why = allowed or formats(parts[-1]), f"{d}: no backup file"
    for day in sorted(os.listdir(d), reverse=True):
        sub = os.path.join(d, day)
        if real_dir(sub):
            continue
        for fn in sorted(os.listdir(sub)):
            bad = verify_file(os.path.join(sub, fn), now, allowed, deadline)
            if bad is None:
                return True, os.path.join(sub, fn)
            why = f"{os.path.join(sub, fn)}: {bad}"
    return False, why


def check_targets(p, targets, now, root, deadline):
    problems = []
    for sid, eid in targets:
        svc, env = p["services"].get(sid, sid), p["envs"].get(eid, eid)
        ok, detail = backup_ok(root, [p["name"], env, svc], now, deadline)
        if not ok:
            problems.append(f"{p['name']}/{env}/{svc} holds data; {detail}")
    return problems


def check_mcp(tool, inp, now, read, root, deadline):
    pid = inp.get("projectId")
    if not pid:
        raise Unreadable("no projectId in the call")
    p = project(pid, read)
    if tool.endswith("delete-bucket"):
        b = inp.get("bucketId")
        if not b:
            raise Unreadable("no bucketId in the call")
        # a bucket is per environment: the backup must cover the environment being deleted, or every one
        env = inp.get("environmentId")
        envs = [p["envs"].get(env, env)] if env else sorted(p["envs"].values())
        if not envs:
            raise Unreadable("the project has no environments to check the bucket against")
        out = []
        for name in envs:
            ok, detail = backup_ok(root, [p["name"], name, f"bucket-{b}"], now, deadline)
            if not ok:
                out.append(f"bucket {b} in {p['name']}/{name}: {detail}")
        return out
    if tool.endswith("delete-volume"):
        v = inp.get("volumeId")
        if not v:
            raise Unreadable("no volumeId in the call")
        env = inp.get("environmentId")
        # keyed by the volume id, never the service name: a replacement volume on the same service must not
        # inherit the old one's backup, and a detached instance (serviceId null) has no service name
        insts = {(p["envs"].get(eid, eid), p["services"].get(sid)) for sid, eid in p["volumes"].get(v, [])
                 if not env or eid == env}
        out = []
        for name, svc in sorted(insts, key=str) or [(p["envs"].get(env, env) if env else "unattached", None)]:
            # the format is the attached service's (a Redis export must not clear a Postgres volume)
            ok, detail = backup_ok(root, [p["name"], name, f"volume-{v}"], now, deadline,
                                   formats(svc) if svc else None)
            if not ok:
                out.append(f"volume {v} in {p['name']}/{name} holds data; {detail}")
        return out
    s = inp.get("serviceId")
    if not s:
        raise Unreadable("no serviceId in the call")
    if s not in p["services"]:  # unknown here would otherwise read as "holds no volume" and pass
        raise Unreadable(f"service {s} is not in project {pid}")
    return check_targets(p, data_targets(p, service=s, env=inp.get("environmentId")), now, root, deadline)


def check_bash(cmd):
    # `railway api` takes the same GraphQL as a direct backboard call: only an inline read query is let through
    if (cli_delete(cmd) or cli_not_read_only(cmd) or GQL_DELETE.search(cmd)
            or (BACKBOARD.search(cmd) and (FILE_BODY.search(cmd) or MUTATION.search(cmd)))
            # single-quoted text is literal to the shell, so `$id` there is a GraphQL variable, not an expansion
            or (RAILWAY_API.search(cmd) and (MUTATION.search(cmd) or API_INPUT.search(re.sub(r"'[^']*'", "''", cmd))))):
        return ["Railway deletes from Bash are not checked, so they are blocked. Use mcp__railway__delete-service "
                "/ delete-volume / delete-bucket, which name their target and are checked for a backup "
                "(for a whole project: delete its data stores that way first, then the project in the dashboard)"]
    return []


def decide(data, now=None, read=gql, root=ROOT, budget=HOOK_BUDGET):
    now = now or time.time()
    deadline = Deadline(budget)
    try:
        if not isinstance(data, dict):
            raise Unreadable("the hook event is not a JSON object")
        tool, inp = data.get("tool_name"), data.get("tool_input")
        if tool not in MCP_TOOLS and tool != "Bash":
            return 0, ""
        if not isinstance(inp, dict):
            raise Unreadable("tool_input is not an object")
        if tool in MCP_TOOLS and inp.get("staged") is not False:
            # a staged delete is applied later (accept-deploy) with no further hook input, after the backup
            # has aged or the data changed; delete unstaged so the backup is checked when the delete runs
            raise Unreadable("a staged delete is applied later without a re-check, and Railway may default to staged; "
                             "call it with staged: false")
        if tool == "Bash":
            problems = check_bash(str(inp.get("command", "")))
        else:
            problems = check_mcp(tool, inp, now, read, root, deadline)
            deadline.left()  # the last check can overrun the budget (a CRC chunk); never allow after it
    except Unreadable as e:
        return 2, f"railway-backup-guard: blocked, cannot verify the delete is backed up: {e}."
    except Exception as e:  # a guard that crashes must not let the delete run: block on any other failure
        return 2, f"railway-backup-guard: blocked on an internal error ({e.__class__.__name__}: {e})."
    if not problems:
        return 0, ""
    return 2, ("railway-backup-guard: blocked. Back up every data store before deleting it (Matt, 2026-12-02):\n- "
               + "\n- ".join(problems)
               + "\nTake the backup (pg_dump -Fc / redis-cli --rdb / tar) into that path, "
                 "chmod 700 the dirs and 600 the file, then retry. There is no override marker; if a "
                 "backup is impossible, that is Matt's call.")


def main():
    if sys.argv[1:] == ["--selftest"]:
        sys.exit(selftest())
    try:
        data = json.load(sys.stdin)
    except Exception as e:
        print(f"railway-backup-guard: blocked, unreadable hook event ({e.__class__.__name__}).", file=sys.stderr)
        sys.exit(2)
    code, msg = decide(data)
    if code:
        print(msg, file=sys.stderr)
    sys.exit(code)


def selftest():
    import shutil
    import tarfile
    import tempfile
    fails = []
    P, S_PG, S_RD, S_API, E, V_PG, V_RD, V_FREE = ("%08d-1111-1111-1111-111111111111" % n for n in range(1, 9))
    proj = {"project": {"name": "demo", "environments": {"edges": [{"node": {"id": E, "name": "staging"}}]},
                        "services": {"edges": [{"node": {"id": S_PG, "name": "Postgres"}},
                                               {"node": {"id": S_RD, "name": "Redis"}},
                                               {"node": {"id": S_API, "name": "api"}}]},
                        "volumes": {"edges": [
                            {"node": {"id": V_PG, "name": "pg", "volumeInstances": {"edges": [
                                {"node": {"serviceId": S_PG, "environmentId": E}}]}}},
                            {"node": {"id": V_RD, "name": "rd", "volumeInstances": {"edges": [
                                {"node": {"serviceId": S_RD, "environmentId": E}}]}}},
                            {"node": {"id": V_FREE, "name": "free", "volumeInstances": {"edges": []}}}]}}}

    def read(q, v):
        if v.get("id") == P:
            return proj
        raise Unreadable("not found")

    def down(q, v):
        raise Unreadable("Railway API read failed (URLError)")

    def broken(q, v):
        return {"project": {"name": "demo"}}  # missing keys: KeyError inside project()

    root = tempfile.mkdtemp()
    try:
        def run(name, data, want, r=read):
            code, msg = decide(data, read=r, root=root)
            if code != want:
                fails.append(f"{name}: got {code} want {want} {msg}")

        mcp = lambda t, **k: {"tool_name": "mcp__railway__" + t, "tool_input": {"projectId": P, "staged": False, **k}}
        bash = lambda c: {"tool_name": "Bash", "tool_input": {"command": c}}

        run("stateless service delete passes", mcp("delete-service", serviceId=S_API, environmentId=E), 0)
        run("pg delete without backup blocks", mcp("delete-service", serviceId=S_PG, environmentId=E), 2)
        run("staged pg delete blocks", mcp("delete-service", serviceId=S_PG, environmentId=E, staged=True), 2)
        run("volume delete without backup blocks", mcp("delete-volume", volumeId=V_RD), 2)
        run("unattached volume without backup blocks", mcp("delete-volume", volumeId=V_FREE), 2)
        run("delete that omits staged blocks", {"tool_name": "mcp__railway__delete-service",
                                                "tool_input": {"projectId": P, "serviceId": S_API}}, 2)
        patch = 'curl https://backboard.railway.com/graphql/v2 -d \'{"query":"mutation{environmentPatchCommit(id:1)}"}\''
        run("bucket removed by a graphql environment patch blocks", bash(patch), 2)
        run("staged bucket delete blocks", mcp("delete-bucket", bucketId="b1", staged=True), 2)
        run("bucket delete without backup blocks", mcp("delete-bucket", bucketId="b1"), 2)
        run("API down blocks", mcp("delete-service", serviceId=S_API), 2, down)
        run("internal error blocks", mcp("delete-service", serviceId=S_API), 2, broken)
        run("non-object event blocks", ["x"], 2)
        run("non-object tool_input blocks", {"tool_name": "mcp__railway__delete-service", "tool_input": "x"}, 2)
        run("missing serviceId blocks", mcp("delete-service"), 2)

        gq = 'curl -s https://backboard.railway.com/graphql/v2 -d \'{"query":"mutation{%s(id:\\"x\\")}"}\''
        for m in ("projectDelete", "serviceDelete", "volumeDelete", "environmentDelete"):
            run(f"bash graphql {m} blocks", bash(gq % m), 2)
        run("bash graphql body from a file blocks",
            bash("curl https://backboard.railway.com/graphql/v2 --data-binary @q.json"), 2)
        run("bash graphql read passes", bash(gq.replace("mutation{%s(id:", "query{%s(id:") % "me"), 0)
        run("railway api mutation blocks", bash("railway api 'mutation{environmentPatchCommit(id:1)}'"), 2)
        run("railway api query from a file blocks", bash("railway api -f q.graphql"), 2)
        run("railway api query from stdin blocks", bash("railway api < q.graphql"), 2)
        run("railway api inline read passes", bash("railway api 'query{me{id}}'"), 0)
        run("railway api read with a graphql variable passes",
            bash("railway api --variables '{\"id\":\"1\"}' 'query($id:String!){project(id:$id){name}}'"), 0)
        run("railway api double-quoted shell variable blocks", bash('railway api "query{x(id:$ID)}"'), 2)
        run("railway api command substitution in single quotes then outside blocks",
            bash("railway api 'query{x}' $(cat q)"), 2)
        for c in ("railway delete -y", "cd x && railway volume delete -v pg", "FOO=1 npx railway delete",
                  "true; /usr/local/bin/railway delete", "railway service delete s", "env railway delete",
                  "env FOO=1 railway volume delete", "if true; then railway volume delete; fi",
                  "railway \\\nvolume delete", "bash -c 'railway delete -y'", "echo $(railway delete)",
                  "x=`railway delete`", 'echo "$(railway delete)"', "sudo railway delete",
                  "railway delete 'unbalanced", "bash -lc 'railway volume delete -v postgres'",
                  "sh -ec 'railway delete -y'", "railway 2>/dev/null volume delete -v postgres",
                  'rail"way" delete', "railway de\\lete",
                  # crude on purpose: prose and unrelated deletes that name railway block too
                  "railway logs; git branch --delete x",
                  "gh issue comment 1 --body 'MCP deletes, railway delete and GraphQL'"):
            run(f"cli delete blocks: {c!r}", bash(c), 2)
        run("railway without the delete word passes", bash("railway logs --deleted-only"), 0)
        run("comment mentioning projectDelete passes", bash("gh issue comment 1 --body 'then projectDelete it'"), 0)
        run("unrelated bash passes", bash("railway logs"), 0)
        run("service id from another project blocks", mcp("delete-service", serviceId="no-such-service"), 2)
        for c in ("git worktree remove .worktrees/railway-backup-guard", "rm -rf ~/backups/railway/demo/old",
                  "git push origin --delete feat/railway-backup-guard"):
            run(f"path or branch named railway passes: {c!r}", bash(c), 0)
        for c in ("railway up", "railway -s api redeploy", "npx railway variables set A=1", "/usr/local/bin/railway run x",
                  "cd x && railway link", "railway environment edit"):
            run(f"allow list blocks non-read-only: {c!r}", bash(c), 2)
        for c in ("railway whoami", "railway status && railway logs", "ls ~/backups/railway/demo/staging",
                  "mkdir -p ~/backups/railway/demo", "railway"):
            run(f"allow list passes: {c!r}", bash(c), 0)
        run("other tool passes", {"tool_name": "Read", "tool_input": {}}, 0)

        today = datetime.date.today().isoformat()

        def mkdirs(*parts):
            d = root
            for part in parts:
                d = os.path.join(d, part)
                os.makedirs(d, exist_ok=True)
                os.chmod(d, 0o700)
            return d

        def put(path, data, mode=0o600):
            with open(path, "wb") as f:
                f.write(data)
            os.chmod(path, mode)
            return path

        if crc64(b"123456789") != 0xE9C6D914C4B8D9CA:  # the check value in Redis's own crc64.c test
            fails.append("crc64 does not match Redis's CRC-64/Jones test vector")
        body = b"REDIS0011" + b"\xfa\x09redis-ver\x057.2.4" + b"\xff"  # header, one complete AUX field, EOF
        good_rdb = body + crc64(body).to_bytes(8, "little")
        rd_day = mkdirs("demo", "staging", "Redis", today)
        put(os.path.join(rd_day, "x.sql"), b"select 1;")
        run("wrong backup type blocks", mcp("delete-service", serviceId=S_RD), 2)
        os.remove(os.path.join(rd_day, "x.sql"))
        rdb = put(os.path.join(rd_day, "dump.rdb"), b"REDIS")
        run("truncated rdb blocks", mcp("delete-service", serviceId=S_RD), 2)
        put(rdb, b"REDIS0011" + b"\x00" * 9)
        run("rdb with no EOF opcode blocks", mcp("delete-service", serviceId=S_RD), 2)
        put(rdb, body.replace(b"7.2.4", b"7.2.5") + good_rdb[-8:])
        run("rdb whose checksum does not match blocks", mcp("delete-service", serviceId=S_RD), 2)
        put(rdb, body + b"\x00" * 8)
        run("rdb with checksums disabled blocks", mcp("delete-service", serviceId=S_RD), 2)
        put(rdb, good_rdb, 0o644)
        run("world-readable backup blocks", mcp("delete-service", serviceId=S_RD), 2)
        os.chmod(rdb, 0o600)
        run("valid backup passes", mcp("delete-service", serviceId=S_RD, environmentId=E), 0)
        run("volume delete with only the service's backup blocks", mcp("delete-volume", volumeId=V_RD), 2)
        vdir = mkdirs("demo", "staging", f"volume-{V_RD}", today)
        put(os.path.join(vdir, "dump.rdb"), good_rdb)
        run("volume delete with its own backup passes", mcp("delete-volume", volumeId=V_RD), 0)
        run("replacement volume on the same service blocks", mcp("delete-volume", volumeId=V_PG), 2)
        code, msg = decide(mcp("delete-volume", volumeId=V_RD), read=read, root=root, budget=0)
        if code != 2 or "ran out of time" not in msg:
            fails.append(f"valid backup past the deadline blocks: got {code} {msg}")
        fast = globals()["crc64"]
        globals()["crc64"] = lambda data, crc=0: (time.sleep(0.2), fast(data, crc))[1]  # overruns in the last chunk
        try:
            code, msg = decide(mcp("delete-volume", volumeId=V_RD), read=read, root=root, budget=0.1)
        finally:
            globals()["crc64"] = fast
        if code != 2 or "ran out of time" not in msg:
            fails.append(f"deadline passing during the last CRC chunk blocks: got {code} {msg}")
        old = time.time() - MAX_AGE - 60
        os.utime(rdb, (old, old))
        run("stale backup blocks", mcp("delete-service", serviceId=S_RD), 2)
        os.utime(rdb, None)

        # a valid rdb is the wrong format for Postgres, and a symlink to another store's backup never counts
        pg_day = mkdirs("demo", "staging", "Postgres", today)
        put(os.path.join(pg_day, "dump.rdb"), good_rdb)
        run("rdb for a postgres store blocks", mcp("delete-service", serviceId=S_PG), 2)
        os.remove(os.path.join(pg_day, "dump.rdb"))
        os.symlink(rdb, os.path.join(pg_day, "db.dump"))
        run("symlinked backup file blocks", mcp("delete-service", serviceId=S_PG), 2)
        shutil.rmtree(os.path.join(root, "demo", "staging", "Postgres"))
        os.symlink(os.path.join(root, "demo", "staging", "Redis"), os.path.join(root, "demo", "staging", "Postgres"))
        run("symlinked store directory blocks", mcp("delete-service", serviceId=S_PG), 2)

        b_day = mkdirs("demo", "staging", "bucket-b1", today)
        put(os.path.join(b_day, "dump.rdb"), good_rdb)
        run("bucket with a non-tarball blocks", mcp("delete-bucket", bucketId="b1"), 2)
        os.remove(os.path.join(b_day, "dump.rdb"))
        tgz = os.path.join(b_day, "b1.tgz")
        with tarfile.open(tgz, "w:gz") as t:
            t.add(rdb, arcname="obj")
        os.chmod(tgz, 0o600)
        run("bucket with a verified tarball passes", mcp("delete-bucket", bucketId="b1"), 0)
        bad = os.path.join(b_day, "bad.tgz")
        data = open(tgz, "rb").read()
        put(bad, data[:len(data) // 2])
        os.remove(tgz)
        run("truncated bucket tarball blocks", mcp("delete-bucket", bucketId="b1"), 2)
        os.remove(bad)
        put(tgz, data)
        plain = os.path.join(b_day, "plain.tgz")
        with tarfile.open(plain, "w") as t:
            t.add(rdb, arcname="obj")
        os.chmod(plain, 0o600)
        os.remove(tgz)
        run("plain tar named .tgz blocks", mcp("delete-bucket", bucketId="b1"), 2)
        os.remove(plain)
        flipped = bytearray(data)
        flipped[-5] ^= 0xFF  # inside the CRC-32 trailer
        put(tgz, bytes(flipped))
        run("gzip with a damaged CRC blocks", mcp("delete-bucket", bucketId="b1"), 2)
        put(tgz, data)
        run("bucket id with a path separator blocks", mcp("delete-bucket", bucketId="../staging"), 2)
        run("bucket delete in an environment with no backup blocks",
            mcp("delete-bucket", bucketId="b1", environmentId="99999999-1111-1111-1111-111111111111"), 2)
        run("bucket delete scoped to the backed-up environment passes", mcp("delete-bucket", bucketId="b1", environmentId=E), 0)
        run("volume rm alias blocks", bash("railway volume rm -v pg"), 2)
        run("volume remove alias blocks", bash("railway volume remove -v pg"), 2)
        # the real gql path against a fake `railway` CLI: success, and every failure blocks with no output echoed
        fake = os.path.join(root, "fake-railway")

        def gql_case(name, script, want):
            with open(fake, "w") as f:
                f.write("#!/bin/sh\n" + script + "\n")
            os.chmod(fake, 0o700)
            try:
                got = gql("query{x}", {"id": "1"}, cli=fake)
            except Unreadable as e:
                got = "unreadable"
                if "SECRET" in str(e):
                    fails.append(f"gql {name}: CLI output leaked into the error text")
            except Exception as e:  # anything but Unreadable is the bug this pins
                got = e.__class__.__name__
            if got != want:
                fails.append(f"gql {name}: got {got!r} want {want!r}")

        gql_case("data is returned", "echo '{\"data\":{\"project\":1}}'", {"project": 1})
        gql_case("not logged in (non-zero exit) is unreadable", "echo SECRET >&2; exit 1", "unreadable")
        gql_case("non-JSON output is unreadable", "echo SECRET", "unreadable")
        gql_case("errors array is unreadable", "echo '{\"errors\":[{\"message\":\"SECRET\"}]}'", "unreadable")
        gql_case("empty data is unreadable", "echo '{\"data\":null}'", "unreadable")
        try:
            gql("query{x}", {}, cli=os.path.join(root, "no-such-cli"))
            fails.append("gql with a missing CLI did not raise")
        except Unreadable:
            pass
    finally:
        shutil.rmtree(root)
    for f in fails:
        print("FAIL", f)
    print("selftest:", "ok" if not fails else f"{len(fails)} failed")
    return 1 if fails else 0


if __name__ == "__main__":
    main()
