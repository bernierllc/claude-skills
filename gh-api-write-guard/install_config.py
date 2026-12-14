#!/usr/bin/env python3
"""Write the gh-api-write-guard installation file: the five values that switch ruleset creation on.

  python3 install_config.py --doppler-project P --doppler-config C --owner O --ask-repository O/R --authority-key K
                            [--gh-path /abs/gh] [--aec-path /abs/aec]

The file is <home>/.config/gh-api-write-guard/install.json, mode 0600, in a directory of mode 0700. It is written
only for the current user, never read from PATH or the environment, and checked with the hook's own validation and
trust check before it replaces the old file: a value the hook would refuse, or a gh or aec path that fails the trust
check, leaves the existing file as it was. Safe to rerun. `--remove` deletes the file, which turns creation off.
"""
import argparse
import importlib.util
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))


def load_hook():
    spec = importlib.util.spec_from_file_location("gh_api_write_guard", os.path.join(HERE, "scripts", "gh-api-write-guard.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def install(values, config_path=None, hook=None):
    """-> None on success, else the reason the file was not written."""
    g = hook or load_hook()
    path = config_path or g.CONFIG_PATH
    d = os.path.dirname(path)
    os.makedirs(d, mode=0o700, exist_ok=True)
    os.chmod(d, 0o700)
    for key, system in (("gh_path", g.SYSTEM_GH), ("aec_path", g.SYSTEM_AEC)):
        if key in values:
            found, why = g.resolve_binary(values[key], system)
            if found is None:
                return f"{key}: {why}"
    tmp = path + ".new"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump(values, f, indent=2, sort_keys=True)
        f.write("\n")
    old, g.CONFIG_PATH = g.CONFIG_PATH, tmp
    try:
        _, why = g.load_config()
    finally:
        g.CONFIG_PATH = old
    if why:
        os.remove(tmp)
        return why
    os.replace(tmp, path)
    return None


def main(argv=None, config_path=None):
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("--doppler-project")
    p.add_argument("--doppler-config")
    p.add_argument("--owner")
    p.add_argument("--ask-repository")
    p.add_argument("--authority-key")
    p.add_argument("--gh-path")
    p.add_argument("--aec-path")
    p.add_argument("--remove", action="store_true")
    a = p.parse_args(argv)
    g = load_hook()
    path = config_path or g.CONFIG_PATH
    if a.remove:
        if os.path.exists(path):
            os.remove(path)
        print(f"removed {path}: ruleset creation is off")
        return 0
    values = {"doppler_project": a.doppler_project, "doppler_config": a.doppler_config, "owner": a.owner,
              "ask_repository": a.ask_repository, "authority_key": a.authority_key}
    missing = [k for k, v in values.items() if v is None]
    if missing:
        print("missing: " + ", ".join(missing), file=sys.stderr)
        return 2
    for k, v in (("gh_path", a.gh_path), ("aec_path", a.aec_path)):
        if v is not None:
            values[k] = v
    why = install(values, path, g)
    if why:
        print(f"not written: {why}", file=sys.stderr)
        return 1
    print(f"wrote {path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
