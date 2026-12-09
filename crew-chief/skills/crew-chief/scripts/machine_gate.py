#!/usr/bin/env python3
"""Measure machine load, and gate a build on it.

  machine_gate.py check [--max-pressure-level N] [--min-cpu-idle PCT] [--no-process NAME]...
                        [--disk PATH:MAX_PCT | --disk PATH:<MIN_FREE_GB>G]...

--disk PATH:90 fails at 90% used; --disk PATH:15G fails under 15 GB free. Disk use is measured
with statvfs, which on macOS sees the whole APFS container: df's figure for "/" is the sealed
system snapshot alone and reads far lower than the space really left.
--no-process NAME fails while a process of exactly that name runs. macOS pgrep never matches the
caller's own ancestors, which is right here (another session's build is never our ancestor).
  machine_gate.py report [--disk PATH]...

check: exit 0 when every given limit holds, 1 when any fails (each failure printed to stdout, one
line each, prefixed "gate:"). A measure this machine cannot take (no sysctl, no top) is reported as
"unmeasured" on stderr and does not fail the gate, so the gate never blocks forever on a platform
it cannot read.

report: one JSON object: memory pressure level, CPU idle percent, disk use per path, booted
simulator count, and counts of a few build processes. For the coordinator's load watch.

Memory pressure is macOS's kernel level (kern.memorystatus_vm_pressure_level): 1 normal,
2 warning, 4 critical. Never use a free-memory percentage or load average instead: both misread
macOS (free memory looks fine while the kernel already reports warning; load average counts
processes waiting on disk).
"""
import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import time

BUILD_PROCESSES = ["xcodebuild", "xctest", "swift-build", "swift-frontend", "vitest", "workerd"]


def note(msg):
    print(f"machine_gate: {msg}", file=sys.stderr)


def out(cmd, timeout=10):
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout).stdout
    except (OSError, subprocess.TimeoutExpired):
        return None


# sysctl lives in /usr/sbin, which the caller's PATH may lack (11/29/2026, finding 21).
SYSCTL = "/usr/sbin/sysctl" if os.path.exists("/usr/sbin/sysctl") else "sysctl"


def pressure_level():
    s = out([SYSCTL, "-n", "kern.memorystatus_vm_pressure_level"])
    try:
        return int(s.strip())
    except (AttributeError, ValueError):
        return None


def cpu_idle():
    s = out(["top", "-l", "2", "-s", "1", "-n", "0"], timeout=15)
    if s:
        idles = re.findall(r"CPU usage:.*?([\d.]+)% idle", s)
        if len(idles) >= 2:
            return float(idles[1])  # the first sample is since boot; the second is the last second
    try:  # Linux
        def sample():
            with open("/proc/stat") as f:
                v = [int(x) for x in f.readline().split()[1:]]
            return v[3] + v[4], sum(v)
        i1, t1 = sample()
        time.sleep(1)
        i2, t2 = sample()
        return round(100.0 * (i2 - i1) / max(t2 - t1, 1), 1)
    except (OSError, ValueError, IndexError):
        return None


def disk_pct(path):
    try:
        u = shutil.disk_usage(path)
        return round(100.0 * u.used / u.total, 1)
    except OSError:
        return None


def disk_free_gb(path):
    try:
        return round(shutil.disk_usage(path).free / 1e9, 1)
    except OSError:
        return None


def process_count(name):
    s = out(["pgrep", "-x", name])
    return None if s is None else len(s.split())


def booted_simulators():
    s = out(["xcrun", "simctl", "list", "devices", "booted", "-j"], timeout=20)
    try:
        devices = json.loads(s)["devices"]
    except (TypeError, ValueError, KeyError):
        return None
    return [d["name"] for group in devices.values() for d in group if d.get("state") == "Booted"]


def check(a):
    failures = []
    if a.max_pressure_level is not None:
        lvl = pressure_level()
        if lvl is None:
            note("memory pressure unmeasured")
        elif lvl > a.max_pressure_level:
            failures.append(f"memory pressure level {lvl} (limit {a.max_pressure_level})")
    if a.min_cpu_idle is not None:
        idle = cpu_idle()
        if idle is None:
            note("CPU idle unmeasured")
        elif idle < a.min_cpu_idle:
            failures.append(f"CPU idle {idle}% (needs {a.min_cpu_idle}%)")
    for name in a.no_process:
        n = process_count(name)
        if n is None:
            note(f"process count for {name} unmeasured")
        elif n:
            failures.append(f"{n} {name} process(es) already running")
    for spec in a.disk:
        path, _, limit = spec.rpartition(":")
        want_free = limit.upper().endswith("G")
        try:
            limit = float(limit[:-1] if want_free else limit)
        except ValueError:
            limit = None
        if not path or limit is None:
            print(f"gate: bad --disk {spec!r}; expected PATH:MAX_PCT or PATH:MIN_FREE_GB followed by G")
            return 2
        if want_free:
            gb = disk_free_gb(path)
            if gb is None:
                note(f"free space on {path} unmeasured")
            elif gb < limit:
                failures.append(f"disk {path} has {gb} GB free (needs {limit:g} GB)")
        else:
            pct = disk_pct(path)
            if pct is None:
                note(f"disk use for {path} unmeasured")
            elif pct >= limit:
                failures.append(f"disk {path} at {pct}% (stop at {limit:g}%)")
    for f in failures:
        print(f"gate: {f}")
    return 1 if failures else 0


def report(a):
    sims = booted_simulators()
    print(json.dumps({
        "memory_pressure_level": pressure_level(),
        "cpu_idle_pct": cpu_idle(),
        "disk_used_pct": {p: disk_pct(p) for p in a.disk},
        "disk_free_gb": {p: disk_free_gb(p) for p in a.disk},
        "booted_simulators": sims,
        "booted_simulator_count": None if sims is None else len(sims),
        "build_processes": {n: process_count(n) for n in BUILD_PROCESSES},
        "measured_at": time.strftime("%Y-%m-%d %H:%M:%S"),
    }, indent=2))
    return 0


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("check")
    c.add_argument("--max-pressure-level", type=int)
    c.add_argument("--min-cpu-idle", type=float)
    c.add_argument("--no-process", action="append", default=[])
    c.add_argument("--disk", action="append", default=[])
    r = sub.add_parser("report")
    r.add_argument("--disk", action="append", default=[])
    a = p.parse_args()
    return check(a) if a.cmd == "check" else report(a)


if __name__ == "__main__":
    sys.exit(main())
