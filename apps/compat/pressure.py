# SPDX-License-Identifier: MIT
"""One-shot current-process cgroup v2 and PSI diagnostics, never policy writes."""
import argparse
from contextlib import ExitStack
import json
import os
from pathlib import Path
import re
import stat
import sys

from .core import CompatError
from .resources import checked_mib, read_host_memory

LIMIT = 65536
MOUNT_LIMIT = 1024 * 1024
MAX_DEPTH = 64
MIB = 1024 * 1024
U64 = (1 << 64) - 1
ROOT = "/sys/fs/cgroup"
DIR_FLAGS = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC
READ_FLAGS = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC
EVENTS = ("low", "high", "max", "oom", "oom_kill", "oom_group_kill")


def read_text(path, *, dir_fd=None, limit=LIMIT):
    """Bound pseudo-file reads; distinguish missing from malformed/unreadable."""
    try:
        fd = os.open(path, READ_FLAGS, dir_fd=dir_fd)
        with os.fdopen(fd, "rb") as stream:
            if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
                return "invalid", None
            raw = stream.read(limit + 1)
        if len(raw) > limit:
            return "limit", None
        return "ok", raw.decode("ascii")
    except FileNotFoundError:
        return "missing", None
    except (OSError, UnicodeError):
        return "unavailable", None


def uint(text):
    if not isinstance(text, str) or not re.fullmatch(r"[0-9]{1,20}", text):
        return None
    value = int(text)
    return value if value <= U64 else None


def scalar(result, *, allow_max=False):
    status, raw = result
    if status != "ok":
        return {"status": status, "bytes": None}
    value = raw.strip()
    if allow_max and value == "max":
        return {"status": "unlimited", "bytes": None}
    number = uint(value)
    return {"status": "ok" if number is not None else "invalid", "bytes": number}


def parse_events(raw):
    if not isinstance(raw, str) or len(raw) > LIMIT:
        return None
    result = {}
    seen = set()
    for line in raw.splitlines():
        fields = line.split()
        if len(fields) != 2 or fields[0] in seen or uint(fields[1]) is None:
            return None
        seen.add(fields[0])
        if fields[0] in EVENTS:
            result[fields[0]] = int(fields[1])
    return result if all(k in result for k in EVENTS[:5]) else None


def parse_psi(raw, *, require_full=True):
    if not isinstance(raw, str) or len(raw) > LIMIT:
        return None
    result = {}
    for line in raw.splitlines():
        fields = line.split()
        if len(fields) != 5 or fields[0] not in ("some", "full") or fields[0] in result:
            return None
        values = {}
        for item in fields[1:]:
            key, sep, value = item.partition("=")
            if not sep or key in values:
                return None
            if key == "total":
                parsed = uint(value)
            elif key in ("avg10", "avg60", "avg300") and re.fullmatch(r"[0-9]{1,3}\.[0-9]{2}", value):
                parsed = float(value)
                if parsed > 100:
                    return None
            else:
                return None
            if parsed is None:
                return None
            values[key] = parsed
        if set(values) != {"avg10", "avg60", "avg300", "total"}:
            return None
        result[fields[0]] = {"avg10_pct": values["avg10"], "avg60_pct": values["avg60"],
                              "avg300_pct": values["avg300"], "total_stall_us": values["total"]}
    if "some" not in result or (require_full and "full" not in result):
        return None
    return result


def parsed(result, parser):
    status, raw = result
    if status != "ok":
        return {"status": status, "data": None}
    data = parser(raw)
    return {"status": "ok" if data is not None else "invalid", "data": data}


def membership(raw):
    """Accept only a single unified membership with safe relative components."""
    if not isinstance(raw, str) or len(raw) > LIMIT:
        return None
    matches = [line[3:] for line in raw.splitlines() if line.startswith("0::")]
    if len(matches) != 1:
        return None
    path = matches[0]
    if path == "/":
        return ()
    if not path.startswith("/") or len(path) > 4096:
        return None
    parts = tuple(path[1:].split("/"))
    if (len(parts) > MAX_DEPTH or any(not part or part in (".", "..")
            or len(part) > 255 or "\\" in part or any(ord(c) < 32 or ord(c) == 127 for c in part)
            for part in parts)):
        return None
    return parts


def mount_evidence(raw, parts):
    """Only the conventional full-root mount; refuse ambiguous/subtree mounts.

    A cgroup namespace can still hide ancestors. This is a visible hierarchy,
    not proof of the global hierarchy or ownership.
    """
    if not isinstance(raw, str) or len(raw) > MOUNT_LIMIT:
        return None
    target = ROOT + ("/" + "/".join(parts) if parts else "")
    matches = []
    for line in raw.splitlines():
        left, sep, right = line.partition(" - ")
        fields, fs = left.split(), right.split()
        if not sep or len(fields) < 6 or len(fs) < 3:
            return None
        mountpoint = fields[4]
        # Escaped paths are not decoded into paths used for I/O. Reject any
        # submount below the conventional root conservatively.
        if mountpoint == ROOT:
            matches.append((fields, fs))
        elif mountpoint.startswith(ROOT + "/"):
            return None
    if len(matches) != 1:
        return None
    fields, fs = matches[0]
    if fields[3] != "/" or fs[0] != "cgroup2":
        return None
    if not re.fullmatch(r"[0-9]+:[0-9]+", fields[2]):
        return None
    return fields[0], fields[2]


def read_level(fd):
    def read(name):
        return read_text(name, dir_fd=fd)
    return {"current": scalar(read("memory.current")),
            "max": scalar(read("memory.max"), allow_max=True),
            "high": scalar(read("memory.high"), allow_max=True)}


def summarize_levels(levels):
    """Minimum visible hard-limit slack; high is a separate throttle threshold."""
    margins, highs = [], []
    complete, high_complete = True, True
    for i, level in enumerate(levels):
        current, maximum, high = (level[k] for k in ("current", "max", "high"))
        for limit, values, key in ((maximum, margins, "max"), (high, highs, "high")):
            # The true root normally has no memory controller limit files.
            # A missing non-root limit is unknown, not unlimited.
            known = limit["status"] == "unlimited" or (
                i == 0 and limit["status"] == "missing" and current["status"] == "missing")
            if limit["status"] == "ok" and current["status"] == "ok":
                values.append(limit["bytes"] - current["bytes"])
                known = True
            if not known:
                if key == "max":
                    complete = False
                else:
                    high_complete = False
    return {"visible_hard_margin_bytes": min(margins) if margins else None,
            "visible_high_margin_bytes": min(highs) if highs else None,
            "visible_hard_limits_complete": complete and bool(levels),
            "visible_high_limits_complete": high_complete and bool(levels),
            "visible_finite_hard_limits": len(margins),
            "visible_finite_high_limits": len(highs)}


def cgroup_snapshot(proc=Path("/proc/self"), root=Path(ROOT)):
    """Read our own visible hierarchy, not arbitrary PIDs or external scopes."""
    def evidence():
        member_status, raw = read_text(proc / "cgroup")
        mount_status, mounts = read_text(proc / "mountinfo", limit=MOUNT_LIMIT)
        parts = membership(raw) if member_status == "ok" else None
        if parts is None or mount_status != "ok":
            return None
        mount = mount_evidence(mounts, parts)
        return (parts, mount) if mount else None

    before = evidence()
    if before is None:
        return {"status": "unsupported-or-unavailable"}
    parts, mount = before
    try:
        with ExitStack() as stack:
            fd = os.open(root, DIR_FLAGS)
            stack.callback(os.close, fd)
            device = os.fstat(fd).st_dev
            if f"{os.major(device)}:{os.minor(device)}" != mount[1]:
                return {"status": "mount-changed-or-unavailable"}
            chain = [(None, root, fd)]
            levels = [read_level(fd)]
            for part in parts:
                child = os.open(part, DIR_FLAGS, dir_fd=fd)
                stack.callback(os.close, child)
                if os.fstat(child).st_dev != device:
                    return {"status": "mount-changed-or-unavailable"}
                chain.append((fd, part, child))
                fd = child
                levels.append(read_level(fd))
            def read(name):
                return read_text(name, dir_fd=fd)
            leaf = {"memory_peak": scalar(read("memory.peak")),
                    "swap_current": scalar(read("memory.swap.current")),
                    "swap_max": scalar(read("memory.swap.max"), allow_max=True),
                    "events": parsed(read("memory.events"), parse_events),
                    "pressure": parsed(read("memory.pressure"), parse_psi)}
            for parent, path, opened in chain:
                a = os.fstat(opened)
                b = os.stat(path, dir_fd=parent, follow_symlinks=False)
                if (a.st_dev, a.st_ino) != (b.st_dev, b.st_ino):
                    return {"status": "hierarchy-changed"}
            if evidence() != before:
                return {"status": "hierarchy-changed"}
            summary = summarize_levels(levels)
            return {"status": "visible-snapshot", "visible_levels": len(levels),
                    "leaf": {**levels[-1], **leaf}, **summary,
                    "global_ancestry_verified": False, "app_scope_verified": False}
    except OSError:
        return {"status": "hierarchy-unavailable"}


def advisory(host, cgroup, peak=None, reserve=None):
    if peak is not None:
        checked_mib(peak, "예상 추가 최대 메모리")
    if reserve is not None:
        checked_mib(reserve, "보존할 여유 메모리")
    required = (peak + reserve) * MIB if peak is not None and reserve is not None else None
    host_available = host[1] * MIB if host is not None else None
    group_margin = cgroup.get("visible_hard_margin_bytes")
    known = [v for v in (host_available, group_margin) if v is not None]
    minimum = min(known) if known else None
    # Incomplete information can still warn on a known tight bound; it
    # cannot turn a partial observation into a green-light guarantee.
    if required is None or minimum is None:
        status = "unknown"
    elif minimum < required:
        status = "warn-known-headroom"
    elif host_available is None or not cgroup.get("visible_hard_limits_complete"):
        status = "incomplete-headroom"
    else:
        status = "visible-estimate-only"
    return {"status": status, "required_bytes": required, "host_available_bytes_floor": host_available,
            "known_minimum_margin_bytes": minimum,
            "advisory_only": True, "launch_allowed": None, "automatic_action": None}


def snapshot(peak=None, reserve=None):
    # Validate user input before touching pseudo-files.
    if peak is not None:
        checked_mib(peak, "예상 추가 최대 메모리")
    if reserve is not None:
        checked_mib(reserve, "보존할 여유 메모리")
    host = read_host_memory()
    group = cgroup_snapshot()
    pressure = {name: parsed(read_text("/proc/pressure/" + name),
                             lambda raw, n=name: parse_psi(raw, require_full=n != "cpu"))
                for name in ("cpu", "memory", "io")}
    return {"verification": "one-shot-nonatomic-observations",
            "host_memory_mib": None if host is None else {"total": host[0], "available": host[1]},
            "host_pressure": pressure, "current_process_cgroup": group,
            "budget": advisory(host, group, peak, reserve),
            "warning": "현재 진단 프로세스의 보이는 cgroup입니다. 앱 소유 scope, 숨은 상위 제한, GPU, 전력 또는 실행 가능 상태를 증명하지 않습니다."}


def main(argv=None):
    parser = argparse.ArgumentParser(description="Mallow Compat read-only pressure and memory diagnostics")
    parser.add_argument("--peak-mib", type=int)
    parser.add_argument("--reserve-mib", type=int)
    args = parser.parse_args(argv)
    try:
        print(json.dumps(snapshot(args.peak_mib, args.reserve_mib), ensure_ascii=False, indent=2))
        return 0
    except CompatError as exc:
        print(str(exc), file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
