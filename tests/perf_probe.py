#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Read-only, same-user Linux process-tree sampler for Marshmallow soak tests.

Outputs JSONL, without PIDs, command lines, file names or user paths.
CPU is an interval estimate (100% = one fully occupied logical CPU).
Summed RSS counts shared pages in each process; this is not unique memory.
"""
import argparse
import json
import os
from pathlib import Path
import sys
import time

PROC = Path("/proc")


def read_stat(path):
    # comm can contain spaces and closing parentheses. All numeric fields follow
    # the final closing parenthesis; never parse or report the command name.
    try:
        value = path.read_text(encoding="utf-8", errors="replace")
        end = value.rindex(")")
        fields = value[end + 1:].split()
        result = {
            "parent": int(fields[1]),
            "ticks": int(fields[11]) + int(fields[12]),
            "threads": int(fields[17]),
            "start": int(fields[19]),
            "rss_pages": max(0, int(fields[21])),
        }
        if min(result.values()) < 0:
            return None
        return result
    except (OSError, ValueError, IndexError):
        return None


def process_tree(pid, proc=PROC, uid=None):
    """Snapshot the target and currently visible descendants with the same UID."""
    uid = os.getuid() if uid is None else uid
    processes = {}
    by_parent = {}
    for entry in proc.iterdir():
        if not entry.name.isascii() or not entry.name.isdecimal():
            continue
        try:
            if entry.stat().st_uid != uid:
                continue
        except OSError:
            continue
        record = read_stat(entry / "stat")
        if record is None:
            continue
        number = int(entry.name)
        processes[number] = record
        by_parent.setdefault(record["parent"], []).append(number)
    if pid not in processes:
        return {}
    selected, pending = {}, [pid]
    while pending:
        number = pending.pop()
        if number in selected:
            continue
        entry = proc / str(number)
        record = processes[number]
        # Verify identity again around fd inspection. A reused PID must never
        # silently become part of the previous process's measurement.
        current = read_stat(entry / "stat")
        if current is None or current["start"] != record["start"]:
            continue
        try:
            with os.scandir(entry / "fd") as handles:
                count = sum(1 for _ in handles)
        except OSError:
            count = None
        after = read_stat(entry / "stat")
        if after is None or after["start"] != record["start"]:
            continue
        selected[number] = {**after, "fds": count}
        pending.extend(by_parent.get(number, ()))
    return selected if pid in selected else {}


def sample(current, previous, elapsed, interval, page_size, clock_ticks):
    ticks = 0
    if previous is not None and interval > 0:
        for pid, record in current.items():
            old = previous.get(pid)
            if old is not None and old["start"] == record["start"]:
                ticks += max(0, record["ticks"] - old["ticks"])
    counts = [record["fds"] for record in current.values()]
    return {
        "type": "sample",
        "elapsed_seconds": round(elapsed, 3),
        "processes": len(current),
        "children": max(0, len(current) - 1),
        "threads": sum(record["threads"] for record in current.values()),
        "fds": None if any(count is None for count in counts) else sum(counts),
        "rss_mib": round(sum(record["rss_pages"] for record in current.values()) * page_size / 1048576, 3),
        "cpu_percent": None if previous is None or interval <= 0 else round(100 * ticks / clock_ticks / interval, 3),
    }


def summarize(first, last, peak, samples, reason):
    return {
        "type": "summary",
        "reason": reason,
        "samples": samples,
        "elapsed_seconds": last["elapsed_seconds"] if last else 0,
        "rss_start_mib": first["rss_mib"] if first else None,
        "rss_end_mib": last["rss_mib"] if last else None,
        "rss_peak_mib": peak,
        "rss_delta_mib": round(last["rss_mib"] - first["rss_mib"], 3) if last and first else None,
    }


def collect(pid, duration, interval, emit, *, snapshot=process_tree, clock=time.monotonic,
            sleep=time.sleep, page_size=None, clock_ticks=None):
    page_size = os.sysconf("SC_PAGE_SIZE") if page_size is None else page_size
    clock_ticks = os.sysconf("SC_CLK_TCK") if clock_ticks is None else clock_ticks
    start = clock()
    previous, last_at, identity = None, start, None
    first, last, peak, count = None, None, None, 0
    reason = "completed"
    try:
        while True:
            current = snapshot(pid)
            now = clock()
            root = current.get(pid)
            if root is None:
                reason = "process-unavailable" if identity is None else "process-exited"
                break
            if identity is not None and root["start"] != identity:
                reason = "process-replaced"
                break
            identity = root["start"]
            last = sample(current, previous, now - start, now - last_at, page_size, clock_ticks)
            first = last if first is None else first
            peak = last["rss_mib"] if peak is None else max(peak, last["rss_mib"])
            count += 1
            emit(last)
            if now - start >= duration:
                break
            previous, last_at = current, now
            sleep(min(interval, max(0, duration - (now - start))))
    except KeyboardInterrupt:
        reason = "interrupted"
    except OSError:
        reason = "sampling-error"
    emit(summarize(first, last, peak, count, reason))
    return 0 if reason in ("completed", "interrupted") else 1


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pid", required=True, type=int, help="explicit PID of your running shell")
    parser.add_argument("--duration", type=int, default=3600, help="seconds (1–172800, default 3600)")
    parser.add_argument("--interval", type=int, default=30, help="seconds between samples (1–3600)")
    args = parser.parse_args(argv)
    if args.pid < 1 or not 1 <= args.duration <= 172800 or not 1 <= args.interval <= 3600:
        parser.error("pid must be positive; duration 1–172800; interval 1–3600")
    return collect(args.pid, args.duration, args.interval,
                   lambda record: print(json.dumps(record, separators=(",", ":")), flush=True))


if __name__ == "__main__":
    sys.exit(main())
