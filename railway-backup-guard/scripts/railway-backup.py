#!/usr/bin/env python3
"""Take a backup of a Railway data store and write the record the delete guard checks.

The guard (railway-backup-guard.py) never inspects what is inside a backup; it trusts the record this script
writes next to the file, because this script is the one place that knows what it dumped. Usage:

  railway-backup.py postgres --project P --env E --env-id EID --store NAME --service-id ID [--volume-id ID ...] --url-env VAR
  railway-backup.py redis    --project P --env E --env-id EID --store NAME --service-id ID [--volume-id ID ...] --url-env VAR
  railway-backup.py postgres|redis --project P --env E --env-id EID --for-volume-id VID --url-env VAR   (for delete-volume)
  railway-backup.py volume   --project P --env E --env-id EID --volume-id ID --source DIR
  railway-backup.py volume   --project P --env E --env-id EID --store NAME --service-id ID --volume-id ID ... --source DIR   (for delete-service)
  railway-backup.py bucket   --project P --env E --env-id EID --bucket-id ID --source DIR

--env-id is the environment's id: resource ids span environments and a name can be reused or swapped, so the
guard matches the id recorded here against the one in the delete call.

--url-env names an environment variable holding the connection URL (its value is never printed). `volume` and
`bucket` archive a directory you already downloaded or mounted. Files land under
  ~/backups/railway/<project>/<env>/<store>/<YYYY-MM-DD>/ (dirs 700, files 600)
with <backup>.json beside each: kind, ids, row/key/object count taken at backup time, bytes, sha256, created
time, and for an empty source `empty: true` plus the count query that proved it.

Self-test: python3 railway-backup.py --selftest
"""
import argparse
import datetime
import hashlib
import json
import os
import re
import subprocess
import sys
import tarfile
import tempfile
import time
import urllib.parse

ROOT = os.path.expanduser("~/backups/railway")
PG_COUNT = ("select coalesce(sum((xpath('/row/c/text()', query_to_xml(format('select count(*) as c from %I.%I', "
            "schemaname, tablename), false, true, '')))[1]::text::bigint), 0) from pg_tables "
            "where schemaname not in ('pg_catalog', 'information_schema')")
PG_OTHER_DBS = "select datname from pg_database where datname <> 'template0' and datname <> current_database()"
# relations, routines, extra schemas, extensions, enum/domain types or large objects in a database the dump does not
# cover (template1 included, template0 is not connectable)
PG_OBJECTS = ("select (select count(*) from pg_class c join pg_namespace n on n.oid = c.relnamespace where n.nspname "
              "not in ('pg_catalog', 'information_schema', 'pg_toast')) + (select count(*) from pg_proc p join "
              "pg_namespace n on n.oid = p.pronamespace where n.nspname not in ('pg_catalog', 'information_schema')) "
              "+ (select count(*) from pg_namespace where nspname !~ '^pg_' and nspname not in ('information_schema', "
              "'public')) + (select count(*) from pg_extension where extname <> 'plpgsql') + (select count(*) from pg_type t "
              "join pg_namespace n on n.oid = t.typnamespace where t.typtype in ('e', 'd') and n.nspname not in "
              "('pg_catalog', 'information_schema')) + (select count(*) from pg_largeobject_metadata)")
SUFFIX = {"postgres": ".dump", "redis": ".rdb", "volume": ".tar.gz", "bucket": ".tar.gz"}


def sha256_of(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def safe(part):
    if not part or part in (".", "..") or "/" in part or "\0" in part:
        raise SystemExit(f"railway-backup: unsafe path component {part!r}")
    return part


def store_dir(root, project, env, store, day):
    # makedirs applies the mode to the leaf only, and the guard rejects a root open to group or other
    os.makedirs(root, mode=0o700, exist_ok=True)
    os.chmod(root, 0o700)
    d = root
    for part in (safe(project), safe(env), safe(store), day):
        d = os.path.join(d, part)
        os.makedirs(d, mode=0o700, exist_ok=True)
        os.chmod(d, 0o700)
    return d


def write_record(path, kind, project, env, store, ids, count, proof, extra=None):
    """Write <path>.json. The file must already exist; count is taken from the source at backup time."""
    rec = {"version": 1, "kind": kind, "project": project, "environment": env, "store": store, "ids": ids,
           "count": count, "empty": count == 0, "empty_proof": proof if count == 0 else "",
           "bytes": os.path.getsize(path), "sha256": sha256_of(path),
           "created": datetime.datetime.now(datetime.timezone.utc).isoformat(), **(extra or {})}
    os.chmod(path, 0o600)
    with open(path + ".json", "w") as f:
        json.dump(rec, f, indent=1)
    os.chmod(path + ".json", 0o600)
    return rec


def run_out(argv, env=None):
    try:
        r = subprocess.run(argv, capture_output=True, text=True, env=env, timeout=3600)
    except (subprocess.SubprocessError, OSError) as e:  # its message carries the argv, which holds the URL
        raise SystemExit(f"railway-backup: {argv[0]} could not complete ({type(e).__name__})")
    if r.returncode != 0:
        raise SystemExit(f"railway-backup: {argv[0]} failed (exit {r.returncode})")  # its output may hold the URL
    return r.stdout


def take(kind, root, project, env, store, ids, url=None, source=None):
    day = datetime.date.today().isoformat()
    d = store_dir(root, project, env, store, day)
    # nanoseconds and pid, created exclusively, so a retry or an overlapping run never overwrites a backup
    path = os.path.join(d, f"{store}-{time.time_ns()}-{os.getpid()}{SUFFIX[kind]}")
    os.close(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))
    extra = None
    if kind == "postgres":
        run_out(["pg_dump", "-Fc", "--file", path, "--dbname", url])
        count, proof = int(run_out(["psql", "--no-psqlrc", "-At", "--dbname", url, "-c", PG_COUNT]).strip()), PG_COUNT
        # pg_dump covers one database, but deleting the service or volume removes them all
        others = [n for n in run_out(["psql", "--no-psqlrc", "-At", "--dbname", url, "-c", PG_OTHER_DBS]).splitlines()
                  if n]  # by line: names may hold spaces
        for name in others:  # a database with connections disabled cannot be inspected, so its psql fails: no record
            u = urllib.parse.urlsplit(url)
            other_url = urllib.parse.urlunsplit(u._replace(path="/" + urllib.parse.quote(name, safe="")))
            if int(run_out(["psql", "--no-psqlrc", "-At", "--dbname", other_url, "-c", PG_OBJECTS]).strip()) > 0:
                os.remove(path)
                raise SystemExit(f"railway-backup: database {name!r} holds objects this dump does not cover; "
                                 "back it up separately before certifying a delete")
        # roles and other cluster globals are not in a pg_dump archive; a restore elsewhere needs them
        gpath = path + ".globals.sql"
        os.close(os.open(gpath, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))
        run_out(["pg_dumpall", "--globals-only", "--file", gpath, "--dbname", url])
        os.chmod(gpath, 0o600)
        extra = {"globals_sha256": sha256_of(gpath)}
    elif kind == "redis":
        run_out(["redis-cli", "-u", url, "--rdb", path])
        count, proof = int(re.search(r"\d+", run_out(["redis-cli", "-u", url, "dbsize"])).group()), "redis-cli dbsize"
    else:
        def unreadable(e):  # os.walk skips an unreadable directory silently, which would certify a partial archive
            raise SystemExit(f"railway-backup: cannot read {e.filename or source} under the source ({type(e).__name__})")
        source = os.path.realpath(source)  # tarfile would store a symlinked root as a link, not its contents
        files = [os.path.join(b, n) for b, _, ns in os.walk(source, onerror=unreadable) for n in ns]
        with tarfile.open(path, "w:gz") as t:
            t.add(source, arcname=".")  # recursive: keeps empty directories, symlinks, modes and owners
        count, proof = len(files), f"regular files under {source}"
    return path, write_record(path, kind, project, env, store, ids, count, proof, extra)


def main(argv):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("kind", choices=sorted(SUFFIX))
    ap.add_argument("--project", required=True)
    ap.add_argument("--env", required=True)
    ap.add_argument("--env-id", required=True, help="the environment's id (the name can be reused or swapped)")
    ap.add_argument("--store")
    ap.add_argument("--service-id")
    ap.add_argument("--volume-id", action="append", default=[])
    ap.add_argument("--bucket-id")
    ap.add_argument("--for-volume-id", help="postgres/redis: file the dump as the backup of this volume "
                    "(what a delete-volume call is checked against)")
    ap.add_argument("--url-env")
    ap.add_argument("--source")
    a = ap.parse_args(argv)
    url = source = None
    if a.kind in ("postgres", "redis"):
        if not a.url_env or not (a.for_volume_id or (a.store and a.service_id)):
            ap.error("postgres and redis need --url-env and either --for-volume-id or --store with --service-id")
        url = os.environ.get(a.url_env)
        if not url:
            ap.error(f"environment variable {a.url_env} is not set")
        if a.for_volume_id:
            store, ids = f"volume-{a.for_volume_id}", {"volume_id": a.for_volume_id}
        else:
            store, ids = a.store, {"service_id": a.service_id, "volume_ids": sorted(a.volume_id)}
    else:
        if not a.source or not os.path.isdir(a.source):
            ap.error("volume and bucket need --source DIR")
        source = a.source
        if a.kind == "volume" and a.service_id:  # the backup a delete-service call is checked against
            if not a.store or not a.volume_id:
                ap.error("a service-scoped volume backup needs --store, --service-id and at least one --volume-id")
            store, ids = a.store, {"service_id": a.service_id, "volume_ids": sorted(a.volume_id)}
        elif a.kind == "volume":
            if len(a.volume_id) != 1:
                ap.error("volume needs exactly one --volume-id")
            store, ids = f"volume-{a.volume_id[0]}", {"volume_id": a.volume_id[0]}
        else:
            if not a.bucket_id:
                ap.error("bucket needs --bucket-id")
            store, ids = f"bucket-{a.bucket_id}", {"bucket_id": a.bucket_id}
    ids["environment_id"] = a.env_id  # resource ids span environments; the guard matches this id, not the name
    path, rec = take(a.kind, ROOT, a.project, a.env, store, ids, url, source)
    print(f"backup: {path} ({rec['count']} {'empty, proof recorded' if rec['empty'] else 'counted'})")
    return 0


def selftest():
    fails = []
    root = tempfile.mkdtemp()
    src = os.path.join(root, "src")
    os.makedirs(src)
    with open(os.path.join(src, "a.txt"), "w") as f:
        f.write("x")
    path, rec = take("bucket", root, "p", "e", "bucket-b1", {"bucket_id": "b1"}, source=src)
    if rec["count"] != 1 or rec["empty"] or rec["sha256"] != sha256_of(path) or rec["kind"] != "bucket":
        fails.append(f"bucket record wrong: {rec}")
    if oct(os.stat(path + ".json").st_mode & 0o777) != "0o600" or oct(os.stat(path).st_mode & 0o777) != "0o600":
        fails.append("record or backup is not mode 600")
    empty = os.path.join(root, "empty")
    os.makedirs(empty)
    _, rec = take("volume", root, "p", "e", "volume-v1", {"volume_id": "v1"}, source=empty)
    if not (rec["empty"] and rec["count"] == 0 and rec["empty_proof"]):
        fails.append(f"empty source must record empty with proof: {rec}")
    keep = os.path.join(root, "keep")
    os.makedirs(os.path.join(keep, "emptydir"))
    open(os.path.join(keep, "f"), "w").close()
    p1, _ = take("volume", root, "p", "e", "volume-v3", {"volume_id": "v3"}, source=keep)
    p2, _ = take("volume", root, "p", "e", "volume-v3", {"volume_id": "v3"}, source=keep)
    if p1 == p2:
        fails.append("two backups in the same second must not share a path")
    with tarfile.open(p1) as t:
        if "./emptydir" not in t.getnames():
            fails.append(f"empty directories must be archived: {t.getnames()}")
    # an unreadable directory must abort, never certify a partial archive as complete or empty
    locked = os.path.join(root, "locked")
    os.makedirs(os.path.join(locked, "sub"))
    os.chmod(os.path.join(locked, "sub"), 0)
    try:
        take("volume", root, "p", "e", "volume-v2", {"volume_id": "v2"}, source=locked)
        if os.geteuid() != 0:
            fails.append("an unreadable source directory must abort the backup")
    except SystemExit:
        pass
    finally:
        os.chmod(os.path.join(locked, "sub"), 0o700)
    # postgres and redis through fake CLIs on PATH
    bindir = os.path.join(root, "bin")
    os.makedirs(bindir)
    for name, body in (("pg_dumpall", 'while [ "$1" != "--file" ]; do shift; done; echo globals > "$2"'),
                       ("pg_dump", 'while [ "$1" != "--file" ]; do shift; done; echo dump > "$2"'),
                       ("psql", 'case "$*" in *pg_database*) echo ${RBG_OTHER_DB:-};; *) echo ${RBG_OTHER_COUNT:-7};; esac'), ("redis-cli", 'case "$*" in *dbsize*) echo 3;; *) echo rdb > "$4";; esac')):
        p = os.path.join(bindir, name)
        with open(p, "w") as f:
            f.write("#!/bin/sh\n" + body + "\n")
        os.chmod(p, 0o700)
    old = os.environ["PATH"]
    os.environ["PATH"] = bindir + os.pathsep + old
    try:
        _, rec = take("postgres", root, "p", "e", "Postgres", {"service_id": "s1", "volume_ids": ["v1"]}, url="postgres://x")
        if rec["count"] != 7 or rec["ids"]["service_id"] != "s1":
            fails.append(f"postgres record wrong: {rec}")
        _, rec = take("redis", root, "p", "e", "Redis", {"service_id": "s2", "volume_ids": []}, url="redis://x")
        if rec["count"] != 3:
            fails.append(f"redis record wrong: {rec}")
        os.environ["RBG_OTHER_DB"] = "other"
        try:
            take("postgres", root, "p", "e", "Postgres2", {"service_id": "s3", "volume_ids": []}, url="postgres://x/main")
            fails.append("a second database holding rows must refuse the record")
        except SystemExit:
            pass
        del os.environ["RBG_OTHER_DB"]
        link = os.path.join(root, "link")
        os.symlink(src, link)
        lp, lrec = take("volume", root, "p", "e", "volume-v4", {"volume_id": "v4"}, source=link)
        with tarfile.open(lp) as t:
            if "./a.txt" not in t.getnames():
                fails.append(f"a symlinked source must archive its contents: {t.getnames()}")
        # a database dump filed for a volume carries the volume-target record a delete-volume call is checked against
        global ROOT
        old_root, old_umask = ROOT, os.umask(0o022)
        ROOT = os.path.join(root, "fresh", "railway")
        os.environ["RBG_TEST_URL"] = "postgres://x"
        try:
            main(["postgres", "--project", "p", "--env", "e", "--env-id", "e1", "--for-volume-id", "v9",
                  "--url-env", "RBG_TEST_URL"])
        finally:
            ROOT = old_root
            os.umask(old_umask)
        ROOT = os.path.join(root, "svc")
        main(["volume", "--project", "p", "--env", "e", "--env-id", "e1", "--store", "Files", "--service-id", "s5",
              "--volume-id", "v5", "--source", src])
        sdir = os.path.join(root, "svc", "p", "e", "Files", datetime.date.today().isoformat())
        sr = [n for n in os.listdir(sdir) if n.endswith(".json")]
        if len(sr) != 1 or json.load(open(os.path.join(sdir, sr[0])))["ids"] != {
                "service_id": "s5", "volume_ids": ["v5"], "environment_id": "e1"}:
            fails.append("a service-scoped volume backup must carry {service_id, volume_ids, environment_id}")
        ROOT = os.path.join(root, "fresh", "railway")
        day = os.path.join(root, "fresh", "railway", "p", "e", "volume-v9", datetime.date.today().isoformat())
        recs = [n for n in os.listdir(day) if n.endswith(".json")]
        if len(recs) != 1 or json.load(open(os.path.join(day, recs[0])))["ids"] != {
                "volume_id": "v9", "environment_id": "e1"}:
            fails.append("--for-volume-id must file the dump under volume-<id> with ids {volume_id, environment_id}")
        if oct(os.stat(os.path.join(root, "fresh", "railway")).st_mode & 0o777) != "0o700":
            fails.append("a fresh backup root must be mode 700 whatever the umask")
    finally:
        os.environ["PATH"] = old
    try:
        safe("../x")
        fails.append("path traversal accepted")
    except SystemExit:
        pass
    for f in fails:
        print("FAIL", f)
    print("selftest:", "ok" if not fails else f"{len(fails)} failed")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(selftest() if sys.argv[1:] == ["--selftest"] else main(sys.argv[1:]))
