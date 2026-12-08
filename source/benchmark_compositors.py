#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Read-only Linux process CPU/PSS benchmark for a fixed set of session PIDs."""
import argparse
import json
import math
import os
from pathlib import Path
import re
import sys
import time

def parse_stat(text):
    # The comm field can include spaces and ')' characters; split after its last ')'.
    rest = text[text.rindex(")") + 1:].split()
    if len(rest) < 20:
        raise ValueError("short proc stat record")
    ticks = int(rest[11]) + int(rest[12])
    started = int(rest[19])
    if ticks < 0 or started < 0:
        raise ValueError("invalid proc stat record")
    return ticks, started

def sample(pid, proc=Path("/proc")):
    directory = proc / str(pid)
    before = time.monotonic_ns()
    stat_text = (directory / "stat").read_text()
    after = time.monotonic_ns()
    ticks, started = parse_stat(stat_text)
    # Timestamp the CPU counter read, not the slower PSS/identity checks.
    sampled_at = before + (after - before) // 2
    pss = None
    try:
        for line in (directory / "smaps_rollup").read_text().splitlines():
            match = re.fullmatch(r"Pss:\s+(\d+)\s+kB", line)
            if match:
                pss = int(match[1])
                break
    except OSError:
        pass
    # Reject a PID recycled during the PSS read.
    if parse_stat((directory / "stat").read_text())[1] != started:
        raise ValueError("PID changed while sampling")
    return {"ticks": ticks, "started": started, "pssKiB": pss, "sampledAtNs": sampled_at}

def report(label, roles, first, last, elapsed, hz):
    if not math.isfinite(elapsed) or elapsed <= 0 or hz <= 0:
        raise ValueError("invalid measurement interval")
    rows = []
    for role, pid in roles.items():
        a, b = first[role], last[role]
        if a["started"] != b["started"] or b["ticks"] < a["ticks"]:
            raise ValueError("process exited or PID reused: " + role)
        start, end = a.get("sampledAtNs"), b.get("sampledAtNs")
        if type(start) is not int or type(end) is not int or start < 0 or end <= start:
            raise ValueError("invalid CPU sample interval: " + role)
        cpu_elapsed = (end - start) / 1_000_000_000
        rows.append({"role": role, "pid": pid,
                     "cpuElapsedSeconds": round(cpu_elapsed, 9),
                     "cpuPercent": round(100 * (b["ticks"] - a["ticks"]) / hz / cpu_elapsed, 3),
                     "pssStartKiB": a["pssKiB"], "pssEndKiB": b["pssKiB"]})
    pss = [row["pssEndKiB"] for row in rows]
    return {"schema": 1, "label": label, "elapsedSeconds": round(elapsed, 3),
            "cpuUnit": "100% = one CPU core", "processes": rows,
            "totalCpuPercent": round(sum(row["cpuPercent"] for row in rows), 3),
            "totalPssEndKiB": sum(pss) if all(v is not None for v in pss) else None}

def role_pid(raw):
    name, sep, pid = raw.partition("=")
    if not sep or not re.fullmatch(r"[a-zA-Z][a-zA-Z0-9_-]{0,31}", name) or not pid.isascii() or not pid.isdigit() or not 0 < int(pid) <= 2**31-1:
        raise argparse.ArgumentTypeError("expected role=positive_PID")
    return name, int(pid)

def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--label", required=True, help="session/workload label")
    parser.add_argument("--pid", action="append", type=role_pid, required=True, help="role=PID; repeat for all processes")
    parser.add_argument("--duration", type=float, default=60, help="seconds, 1-300")
    args = parser.parse_args(argv)
    roles = dict(args.pid)
    if len(roles) != len(args.pid) or len(set(roles.values())) != len(roles):
        parser.error("roles and PIDs must be unique")
    if not 1 <= args.duration <= 300 or len(roles) > 32:
        parser.error("duration 1-300 seconds; at most 32 PIDs")
    try:
        start = time.monotonic()
        first = {role: sample(pid) for role, pid in roles.items()}
        time.sleep(args.duration)
        last = {role: sample(pid) for role, pid in roles.items()}
        elapsed = time.monotonic() - start
        value = report(args.label, roles, first, last, elapsed, os.sysconf("SC_CLK_TCK"))
    except (OSError, ValueError) as exc:
        print("measurement failed: " + str(exc), file=sys.stderr)
        return 1
    print(json.dumps(value, ensure_ascii=False, indent=2))
    return 0

if __name__ == "__main__":
    sys.exit(main())
