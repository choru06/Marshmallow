#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Read-only Linux process CPU/PSS benchmark for a fixed set of session PIDs.

With --compositor-stats it also reads the Marshmallow compositor's per-output
frame timing for the same interval (IPC `stats reset`, then `stats`).
"""
import argparse
import json
import math
import os
from pathlib import Path
import re
import socket
import sys
import time

# Same limit as the compositor's IPC server (compositor/src/ipc.rs).
MAX_RESPONSE_BYTES = 262_144
# Fewer frame intervals than this are too few for a p99.
MIN_FRAME_SAMPLES = 30
SERIES = ("render_ms", "present_latency_ms", "frame_interval_ms")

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

def compositor_socket(explicit=None, env=None):
    """The compositor's IPC socket: an explicit path, or the session's own."""
    if explicit:
        return Path(explicit)
    env = os.environ if env is None else env
    runtime, display = env.get("XDG_RUNTIME_DIR", ""), env.get("WAYLAND_DISPLAY", "")
    if not runtime or not display:
        raise ValueError("XDG_RUNTIME_DIR and WAYLAND_DISPLAY are needed to find the compositor socket")
    if display in (".", "..") or not re.fullmatch(r"[A-Za-z0-9._-]{1,64}", display):
        raise ValueError("invalid WAYLAND_DISPLAY for the compositor socket")
    return Path(runtime) / ("marshmallow-compositor-" + display + ".sock")


def reject_constant(value):
    raise ValueError("nonfinite JSON number: " + value)


def compositor_request(path, line, timeout=2.0):
    """Send one request line and return the decoded, successful JSON reply."""
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as client:
        client.settimeout(timeout)
        client.connect(str(path))
        client.sendall(line.encode("ascii") + b"\n")
        client.shutdown(socket.SHUT_WR)
        data = b""
        while True:
            chunk = client.recv(65536)
            if not chunk:
                break
            data += chunk
            if len(data) > MAX_RESPONSE_BYTES:
                raise ValueError("compositor response too large")
    if not data.endswith(b"\n"):
        raise ValueError("incomplete compositor response")
    try:
        value = json.loads(data.decode("utf-8"), parse_constant=reject_constant)
    except UnicodeDecodeError as error:
        raise ValueError("compositor response is not UTF-8") from error
    if not isinstance(value, dict) or value.get("ok") is not True:
        error = value.get("error") if isinstance(value, dict) else None
        raise ValueError("compositor refused " + repr(line) + ": " + str(error))
    return value


def count(value):
    return type(value) is int and value >= 0


def millis(value):
    return value is None or (type(value) in (int, float) and math.isfinite(value) and value >= 0)


def frame_summary(stats, elapsed):
    """Validate a `stats` reply and keep what the evaluation evidence needs.

    frameP95Ms/frameP99Ms come from the first (primary) output's presented
    frame intervals, and stay null with fewer than MIN_FRAME_SAMPLES.
    """
    window = stats.get("window_ms")
    outputs = stats.get("outputs")
    if not count(window) or not isinstance(outputs, list):
        raise ValueError("invalid compositor frame statistics")
    # Someone else's `stats reset` during the run would cut the window short.
    if window < elapsed * 1000 * 0.9:
        raise ValueError("compositor frame statistics were reset during the measurement")
    rows = []
    for output in outputs:
        if not isinstance(output, dict) or not isinstance(output.get("name"), str):
            raise ValueError("invalid compositor output statistics")
        keys = ("frames", "render_errors", "missed_vblanks", "idle_gaps")
        if not all(count(output.get(key)) for key in keys) or type(output.get("refresh_mhz")) is not int \
                or type(output.get("hardware_timestamps")) is not bool:
            raise ValueError("invalid compositor output statistics: " + output["name"])
        series = {}
        for key in SERIES:
            item = output.get(key)
            if not isinstance(item, dict) or not count(item.get("count")) \
                    or not all(millis(item.get(p)) for p in ("p50", "p95", "p99", "max")):
                raise ValueError("invalid compositor frame series: " + key)
            series[key] = item
        interval = series["frame_interval_ms"]
        enough = interval["count"] >= MIN_FRAME_SAMPLES
        rows.append({
            "name": output["name"], "refreshMilliHz": output["refresh_mhz"],
            "frames": output["frames"], "renderErrors": output["render_errors"],
            "missedVblanks": output["missed_vblanks"], "idleGaps": output["idle_gaps"],
            "hardwareTimestamps": output["hardware_timestamps"],
            "frameIntervalSamples": interval["count"],
            "frameP95Ms": interval["p95"] if enough else None,
            "frameP99Ms": interval["p99"] if enough else None,
            "renderP95Ms": series["render_ms"]["p95"], "renderP99Ms": series["render_ms"]["p99"],
            "presentLatencyP95Ms": series["present_latency_ms"]["p95"],
            "presentLatencyP99Ms": series["present_latency_ms"]["p99"],
        })
    primary = rows[0] if rows else {}
    return {"windowMs": window, "minFrameSamples": MIN_FRAME_SAMPLES, "outputs": rows,
            "frameP95Ms": primary.get("frameP95Ms"), "frameP99Ms": primary.get("frameP99Ms")}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--label", required=True, help="session/workload label")
    parser.add_argument("--pid", action="append", type=role_pid, required=True, help="role=PID; repeat for all processes")
    parser.add_argument("--duration", type=float, default=60, help="seconds, 1-300")
    parser.add_argument("--compositor-stats", action="store_true",
                        help="also read Marshmallow compositor frame timing for the same interval")
    parser.add_argument("--compositor-socket", type=Path,
                        help="compositor IPC socket (default: from XDG_RUNTIME_DIR and WAYLAND_DISPLAY)")
    args = parser.parse_args(argv)
    roles = dict(args.pid)
    if len(roles) != len(args.pid) or len(set(roles.values())) != len(roles):
        parser.error("roles and PIDs must be unique")
    if not 1 <= args.duration <= 300 or len(roles) > 32:
        parser.error("duration 1-300 seconds; at most 32 PIDs")
    if args.compositor_socket and not args.compositor_stats:
        parser.error("--compositor-socket needs --compositor-stats")
    try:
        stats_socket = None
        if args.compositor_stats:
            stats_socket = compositor_socket(args.compositor_socket)
            compositor_request(stats_socket, "stats reset")
        start = time.monotonic()
        first = {role: sample(pid) for role, pid in roles.items()}
        time.sleep(args.duration)
        last = {role: sample(pid) for role, pid in roles.items()}
        elapsed = time.monotonic() - start
        value = report(args.label, roles, first, last, elapsed, os.sysconf("SC_CLK_TCK"))
        if stats_socket is not None:
            value["compositorFrames"] = frame_summary(compositor_request(stats_socket, "stats"), elapsed)
    except (OSError, ValueError) as exc:
        print("measurement failed: " + str(exc), file=sys.stderr)
        return 1
    print(json.dumps(value, ensure_ascii=False, indent=2))
    return 0

if __name__ == "__main__":
    sys.exit(main())
