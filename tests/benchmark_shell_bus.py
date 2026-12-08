#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Compare two real daemon binaries with an isolated D-Bus and synthetic qs."""
import argparse
import concurrent.futures
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time

SERVICE = "org.marshmallow.Shell"
METHODS = ("ToggleApps", "ToggleControls", "ToggleWindows", "ToggleNotifications",
           "ToggleIsland", "ToggleDock", "LockScreen")
FAKE_QS = """#!/usr/bin/env python3
import fcntl, os, sys, time
assert sys.argv[1:3] == ["ipc", "--path"]
assert sys.argv[4:6] == ["call", "marshmallow"]
def record(event):
    with open(os.environ["MM_BENCH_TRACE"], "a") as log:
        fcntl.flock(log, fcntl.LOCK_EX)
        log.write(f"{event} {os.getpid()} {time.monotonic_ns()} {sys.argv[-1]}\\n")
        log.flush()
record("start")
time.sleep(float(os.environ["MM_BENCH_DELAY"]))
record("end")
"""


def busctl(*args):
    return subprocess.run(["busctl", "--user", "--timeout=6s", *args],
                          capture_output=True, text=True, timeout=8)


def read_trace(path):
    active = set()
    peak = starts = finishes = 0
    first = last = None
    for line in path.read_text().splitlines():
        parts = line.split()
        if len(parts) != 4:
            continue
        event, pid, timestamp, _ = parts
        stamp = int(timestamp)
        if event == "start":
            active.add(pid)
            starts += 1
            first = stamp if first is None else min(first, stamp)
            peak = max(peak, len(active))
        elif event == "end":
            active.discard(pid)
            finishes += 1
            last = stamp if last is None else max(last, stamp)
    return dict(starts=starts, finishes=finishes, peak_children=peak,
                active=len(active), work_ms=(last-first)/1e6 if last is not None and first is not None else None)


def worker(binary, count, delay):
    with tempfile.TemporaryDirectory(prefix="mm-shell-ipc-") as folder:
        root = Path(folder)
        shell = root / "shell.qml"
        shell.touch()
        trace = root / "trace"
        trace.touch()
        fake = root / "qs"
        fake.write_text(FAKE_QS)
        fake.chmod(0o700)
        env = dict(os.environ, PATH=f"{root}:{os.environ['PATH']}",
                   MM_BENCH_TRACE=str(trace), MM_BENCH_DELAY=str(delay))
        daemon = subprocess.Popen([binary, "--shell-bus", str(shell)], env=env,
                                  stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        stop = threading.Event()
        thread_peak = [0]

        def sample():
            while not stop.is_set():
                try:
                    status = Path(f"/proc/{daemon.pid}/status").read_text()
                    value = next(int(line.split()[1]) for line in status.splitlines() if line.startswith("Threads:"))
                    thread_peak[0] = max(thread_peak[0], value)
                except (OSError, StopIteration):
                    return
                stop.wait(0.005)

        monitor = threading.Thread(target=sample)
        try:
            until = time.monotonic() + 5
            while time.monotonic() < until:
                if busctl("introspect", SERVICE, "/Shell", SERVICE).returncode == 0:
                    break
                if daemon.poll() is not None:
                    raise RuntimeError("daemon exited before registration")
                time.sleep(0.02)
            else:
                raise RuntimeError("daemon did not register")
            monitor.start()
            gate = threading.Barrier(count)
            def invoke(index):
                gate.wait(timeout=10)
                start = time.monotonic_ns()
                reply = busctl("call", SERVICE, "/Shell", SERVICE, METHODS[index % len(METHODS)])
                return reply.returncode, (time.monotonic_ns()-start)/1e6, reply.stderr.strip()
            with concurrent.futures.ThreadPoolExecutor(max_workers=count) as pool:
                replies = list(pool.map(invoke, range(count)))
            ok = sum(code == 0 for code, _, _ in replies)
            until = time.monotonic() + 6
            while time.monotonic() < until:
                stats = read_trace(trace)
                if stats["finishes"] >= ok and not stats["active"]:
                    break
                time.sleep(0.02)
            # The baseline replies before starting the process. Require all
            # successful calls to produce a complete fixture event pair.
            stats = read_trace(trace)
            if stats["starts"] != stats["finishes"] or stats["finishes"] != ok:
                raise RuntimeError(f"unaccounted synthetic operations: {stats}, replies={ok}/{count}")
            ordered = sorted(ms for _, ms, _ in replies)
            return dict(requests=count, successful=ok, rejected=count-ok,
                        errors=sorted(set(err for code, _, err in replies if code)),
                        reply_p50_ms=ordered[len(ordered)//2],
                        reply_max_ms=ordered[-1], peak_daemon_threads_sampled=thread_peak[0], **stats)
        finally:
            stop.set()
            if monitor.ident is not None:
                monitor.join()
            if daemon.poll() is None:
                daemon.terminate()
                try:
                    daemon.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    daemon.kill()
                    daemon.wait()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--baseline", type=Path)
    parser.add_argument("--candidate", type=Path)
    parser.add_argument("--worker", type=Path, help=argparse.SUPPRESS)
    parser.add_argument("--count", type=int, default=8)
    parser.add_argument("--delay", type=float, default=0.15)
    args = parser.parse_args()
    if not 1 <= args.count <= 64 or not 0.01 <= args.delay <= 0.25:
        parser.error("count 1–64 and delay 0.01–0.25 seconds required")
    if args.worker:
        print(json.dumps(worker(str(args.worker.resolve()), args.count, args.delay)))
        return
    if not args.baseline or not args.candidate:
        parser.error("--baseline and --candidate are required")
    script = str(Path(__file__).resolve())
    reports = {}
    for count in (8, 32):
        for label, binary in (("baseline", args.baseline), ("candidate", args.candidate)):
            command = ["dbus-run-session", "--", sys.executable, script, "--worker",
                       str(binary.resolve()), "--count", str(count), "--delay", str(args.delay)]
            output = subprocess.check_output(command, text=True, timeout=40)
            reports[f"{label}-{count}"] = json.loads(output)
    print(json.dumps(reports, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
