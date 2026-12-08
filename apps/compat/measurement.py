# SPDX-License-Identifier: MIT
"""Explicit fixed-process PSS observations. No discovery, signals or daemon."""
import argparse
from contextlib import ExitStack
import json
import os
from pathlib import Path
import re
import stat
import sys
import time

from apps.native.processes import parse_stat, MAX_STAT
from .core import CompatError

MAX_PIDS = 16
MAX_SAMPLES = 120
MAX_DURATION = 600
MAX_ROLLUP = 8192
MAX_STATUS = 32768
MAX_COUNTER = (1 << 63) - 1
DIR_FLAGS = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC
READ_FLAGS = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC
KEYS = {"Rss", "Pss", "Private_Clean", "Private_Dirty", "SwapPss"}
REQUIRED = KEYS - {"SwapPss"}


def bounded_read(fd, name, limit):
    child = os.open(name, READ_FLAGS, dir_fd=fd)
    try:
        if not stat.S_ISREG(os.fstat(child).st_mode):
            raise ValueError("not a regular proc file")
        # A short read is not EOF. Consume at most the existing limit plus
        # one byte, so a valid prefix cannot hide duplicate or excess data.
        # Never traverse smaps mappings.
        raw = bytearray()
        while len(raw) <= limit:
            chunk = os.read(child, limit + 1 - len(raw))
            if not chunk:
                break
            raw.extend(chunk)
        if len(raw) > limit:
            raise ValueError("oversized proc file")
        # Process names in stat/status may contain arbitrary bytes. Only
        # numeric identity fields are consumed from status; malformed UID
        # or Tgid still fails exact matching.
        return raw.decode("ascii") if name == "smaps_rollup" else raw.decode("utf-8", errors="replace")
    finally:
        os.close(child)


def parse_rollup(text):
    if not isinstance(text, str) or len(text) > MAX_ROLLUP:
        return None
    values = {}
    for line in text.splitlines():
        key = line.partition(":")[0]
        if key not in KEYS:
            continue
        match = re.fullmatch(r"([A-Za-z_]+):\s+([0-9]{1,19})\s+kB\s*", line)
        if key in values or not match:
            return None
        value = int(match[2]) * 1024
        if value > MAX_COUNTER:
            return None
        values[key] = value
    if not REQUIRED.issubset(values):
        return None
    if values["Pss"] > values["Rss"] or values["Private_Clean"] + values["Private_Dirty"] > values["Rss"]:
        return None
    return {"rss_bytes": values["Rss"], "pss_bytes": values["Pss"],
            "private_clean_dirty_bytes": values["Private_Clean"] + values["Private_Dirty"],
            "swap_pss_bytes": values.get("SwapPss")}


def status_matches(text, pid, uid):
    if not isinstance(text, str) or len(text) > MAX_STATUS:
        return False
    fields = {}
    for line in text.splitlines():
        key, _, value = line.partition(":")
        if key not in ("Tgid", "Uid"):
            continue
        if key in fields:
            return False
        fields[key] = value.split()
    return (fields.get("Tgid") == [str(pid)]
            and fields.get("Uid") == [str(uid)] * 4)


def validate_pids(pids):
    if (not isinstance(pids, (list, tuple)) or not 1 <= len(pids) <= MAX_PIDS
            or any(type(p) is not int or not 1 < p <= 2**31 - 1 for p in pids)
            or len(set(pids)) != len(pids)):
        raise CompatError("중복 없는 프로세스 PID를 1~16개 지정해 주세요.")
    return tuple(pids)


def process_identity(fd, pid, uid):
    info = os.fstat(fd)
    if info.st_uid != uid or not status_matches(bounded_read(fd, "status", MAX_STATUS), pid, uid):
        raise ValueError("process owner or thread-group mismatch")
    row = parse_stat(bounded_read(fd, "stat", MAX_STAT), pid, os.sysconf("SC_PAGE_SIZE"),
                     include_cpu=True)
    if row["state"] in ("Z", "X", "x"):
        raise ValueError("exited process")
    return (info.st_dev, info.st_ino, uid, row["startTicks"]), row["cpuTicks"]


def sample_process(root_fd, fd, pid, uid, identity):
    result = {"pid": pid, "status": "unavailable", "memory": None, "cpu_ticks": None}
    try:
        before, before_cpu = process_identity(fd, pid, uid)
        if before != identity:
            return dict(result, status="identity-changed")
        memory = parse_rollup(bounded_read(fd, "smaps_rollup", MAX_ROLLUP))
        after, after_cpu = process_identity(fd, pid, uid)
        current = os.stat(str(pid), dir_fd=root_fd, follow_symlinks=False)
        if (after != before or after_cpu < before_cpu
                or (current.st_dev, current.st_ino, current.st_uid) != before[:3]):
            return dict(result, status="identity-changed")
        if memory is None:
            return dict(result, status="invalid-rollup")
        return dict(result, status="observed", memory=memory, cpu_ticks=after_cpu)
    except (OSError, ValueError, UnicodeError):
        return result


def group_sample(root_fd, entries, uid):
    rows = [sample_process(root_fd, fd, pid, uid, identity) for pid, fd, identity in entries]
    complete = all(row["status"] == "observed" for row in rows)
    total = None
    if complete:
        fields = ("rss_bytes", "pss_bytes", "private_clean_dirty_bytes", "swap_pss_bytes")
        total = {}
        for name in fields:
            values = [row["memory"][name] for row in rows]
            total[name] = sum(values) if all(v is not None for v in values) else None
    return {"status": "complete-observation" if complete else "partial-or-unavailable",
            "processes": rows, "aggregate": total,
            "verification": "explicit-process-set-not-app-scope"}


def open_set(stack, root, pids, uid):
    root_fd = os.open(root, DIR_FLAGS)
    stack.callback(os.close, root_fd)
    entries = []
    for pid in pids:
        try:
            fd = os.open(str(pid), DIR_FLAGS, dir_fd=root_fd)
            stack.callback(os.close, fd)
            identity, _ = process_identity(fd, pid, uid)
            entries.append((pid, fd, identity))
        except (OSError, ValueError, UnicodeError) as exc:
            raise CompatError("선택한 프로세스의 소유권 또는 시작 상태를 확인하지 못했습니다.") from exc
    return root_fd, entries


def caller_uid():
    uid = os.getuid()
    if uid == 0 or uid != os.geteuid():
        raise CompatError("일반 사용자 계정에서만 프로세스 계측을 지원합니다.")
    return uid


def snapshot(pids, *, root=Path("/proc")):
    pids = validate_pids(pids)
    uid = caller_uid()
    try:
        with ExitStack() as stack:
            root_fd, entries = open_set(stack, root, pids, uid)
            return group_sample(root_fd, entries, uid)
    except OSError as exc:
        raise CompatError("procfs를 열 수 없습니다.") from exc


def validate_interval(duration, interval):
    if (type(duration) is not int or type(interval) is not int
            or not 2 <= duration <= MAX_DURATION or not 1 <= interval <= 60
            or duration < interval or duration % interval
            or duration // interval + 1 > MAX_SAMPLES):
        raise CompatError("2~600초, 간격 1~60초, 나누어떨어지는 최대 120개 샘플을 지정해 주세요.")


def measure(pids, duration, interval, *, root=Path("/proc"),
            clock=time.monotonic, sleep=time.sleep, boot_clock=None):
    if boot_clock is None:
        boot_clock = lambda: time.clock_gettime(time.CLOCK_BOOTTIME)
    pids = validate_pids(pids)
    validate_interval(duration, interval)
    uid = caller_uid()
    expected = duration // interval + 1
    samples = 0
    peak = None
    initial = final = None
    try:
        with ExitStack() as stack:
            root_fd, entries = open_set(stack, root, pids, uid)
            started = clock()
            boot_started = boot_clock()

            def suspended():
                return abs((boot_clock() - boot_started) - (clock() - started)) > 1

            def interrupted():
                return {"status": "suspend-or-clock-discontinuity", "complete_samples": samples,
                        "sampled_peak_pss_bytes": None, "cpu_seconds": None}
            for index in range(expected):
                target = started + index * interval
                remaining = target - clock()
                if remaining > 0:
                    sleep(remaining)
                if suspended():
                    return interrupted()
                # Never catch up with a burst of expensive smaps reads.
                if clock() - target > min(interval / 2, 2):
                    return {"status": "sampling-deadline-missed", "complete_samples": samples,
                            "sampled_peak_pss_bytes": None, "cpu_seconds": None}
                current = group_sample(root_fd, entries, uid)
                if suspended():
                    return interrupted()
                if current["aggregate"] is None:
                    return {"status": "process-set-incomplete", "complete_samples": samples,
                            "sampled_peak_pss_bytes": None, "cpu_seconds": None,
                            "last_observation": current}
                samples += 1
                peak = max(peak or 0, current["aggregate"]["pss_bytes"])
                ticks = [row["cpu_ticks"] for row in current["processes"]]
                if final is not None and any(new < old for old, new in zip(final, ticks)):
                    return {"status": "counter-regressed", "complete_samples": samples - 1,
                            "sampled_peak_pss_bytes": None, "cpu_seconds": None}
                if initial is None:
                    initial = ticks
                final = ticks
            elapsed = clock() - started
            if elapsed > duration + min(interval / 2, 2):
                return {"status": "sampling-deadline-missed", "complete_samples": samples,
                        "sampled_peak_pss_bytes": None, "cpu_seconds": None}
            hz = os.sysconf("SC_CLK_TCK")
            if hz <= 0:
                raise CompatError("CPU clock tick 단위를 확인할 수 없습니다.")
            return {"status": "completed-observations", "complete_samples": samples,
                    "elapsed_monotonic_seconds": round(elapsed, 3),
                    "sampled_peak_pss_bytes": peak,
                    "cpu_seconds": sum(b - a for a, b in zip(initial, final)) / hz,
                    "last_observation": current,
                    "verification": "fixed-process-set-sampled-only",
                    "true_peak_verified": False, "app_scope_verified": False}
    except OSError as exc:
        raise CompatError("procfs를 열 수 없습니다.") from exc


def main(argv=None):
    parser = argparse.ArgumentParser(description="Mallow Compat explicit process-set memory measurements")
    sub = parser.add_subparsers(dest="action", required=True)
    for action in ("snapshot", "measure"):
        cmd = sub.add_parser(action)
        cmd.add_argument("--pid", type=int, action="append", required=True)
        if action == "measure":
            cmd.add_argument("--duration", type=int, required=True)
            cmd.add_argument("--interval", type=int, required=True)
    args = parser.parse_args(argv)
    try:
        result = snapshot(args.pid) if args.action == "snapshot" else measure(args.pid, args.duration, args.interval)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0
    except CompatError as exc:
        print(str(exc), file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
