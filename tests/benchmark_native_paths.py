#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Measure helper-process paths against compositor-native paths on one headless compositor.

Each case runs alternately ``--rounds`` times against the same
``marshmallow-compositor --backend headless`` instance and reports wall-clock
latency from the request to its observable completion:

* process cases: spawn until exit (exit code and output are checked)
* ``ipc screenshot``: IPC ``action screenshot`` until the PNG file is complete
* ``ipc outputs``: one IPC request/response

The compositor binary is only executed; nothing from it is imported.

    python3 -B tests/benchmark_native_paths.py --compositor PATH [--daemon PATH] [--tools-bin DIR] [--rounds 40]
"""
import argparse
import json
import os
from pathlib import Path
import socket
import statistics
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
CAPTURE = ROOT / "companion-shell" / "capture.py"
SOCKET_NAME = "wayland-bench"
TIMEOUT = 15.0
PNG_END = b"IEND\xaeB`\x82"


def percentile(values, fraction):
    ordered = sorted(values)
    return ordered[round((len(ordered) - 1) * fraction)]


def summarize(samples):
    return {
        "n": len(samples),
        "p50Ms": round(percentile(samples, 0.5), 3),
        "p95Ms": round(percentile(samples, 0.95), 3),
        "maxMs": round(max(samples), 3),
        "meanMs": round(statistics.fmean(samples), 3),
    }


def wait_for(path, process, what):
    deadline = time.monotonic() + TIMEOUT
    while not path.exists():
        if process.poll() is not None:
            raise RuntimeError(f"compositor exited before {what}: {process.returncode}")
        if time.monotonic() > deadline:
            raise RuntimeError(f"{what} did not appear")
        time.sleep(0.01)


def ipc(path, request):
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as stream:
        stream.settimeout(TIMEOUT)
        stream.connect(str(path))
        stream.sendall(request.encode() + b"\n")
        stream.shutdown(socket.SHUT_WR)
        chunks = []
        while chunk := stream.recv(65536):
            chunks.append(chunk)
    return b"".join(chunks).decode()


class Bench:
    def __init__(self, compositor, tools_bin, workdir):
        self.dir = workdir
        self.runtime = workdir / "runtime"
        self.runtime.mkdir(mode=0o700)
        self.home = workdir / "home"
        self.shots = workdir / "native-shots"
        for folder in (self.home, self.shots):
            folder.mkdir()
        path = os.environ.get("PATH", "/usr/bin:/bin")
        self.env = {
            "PATH": f"{tools_bin}:{path}" if tools_bin else path,
            "HOME": str(self.home),
            "XDG_RUNTIME_DIR": str(self.runtime),
            "XDG_CONFIG_HOME": str(self.home / ".config"),
            "XDG_PICTURES_DIR": str(self.home / "Pictures"),
            "WAYLAND_DISPLAY": SOCKET_NAME,
            "MARSHMALLOW_STANDALONE": "1",
            "MARSHMALLOW_COMPOSITOR": "marshmallow",
            "LANG": "C.UTF-8",
        }
        compositor_env = dict(self.env, RUST_LOG="error", MARSHMALLOW_SCREENSHOT_DIR=str(self.shots))
        del compositor_env["WAYLAND_DISPLAY"]
        self.process = subprocess.Popen(
            [compositor, "--backend", "headless", "--socket", SOCKET_NAME, "--size", "1280x800",
             "--no-autostart", "--exit-after", "900"],
            env=compositor_env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL)
        wait_for(self.runtime / SOCKET_NAME, self.process, "Wayland socket")
        self.ipc_path = self.runtime / f"marshmallow-compositor-{SOCKET_NAME}.sock"
        wait_for(self.ipc_path, self.process, "IPC socket")
        outputs = json.loads(ipc(self.ipc_path, "outputs"))
        self.output = outputs["outputs"][0]["name"]

    def close(self):
        self.process.kill()
        self.process.wait()

    def run(self, argv, accept=(0,)):
        start = time.perf_counter()
        result = subprocess.run(argv, env=self.env, stdin=subprocess.DEVNULL, capture_output=True,
                                timeout=TIMEOUT)
        elapsed = (time.perf_counter() - start) * 1000
        if result.returncode not in accept:
            raise RuntimeError(f"{argv[0]} exited {result.returncode}: {result.stderr[-400:]!r}")
        return elapsed, result

    def native_screenshot(self):
        before = set(self.shots.iterdir())
        start = time.perf_counter()
        reply = ipc(self.ipc_path, "action screenshot")
        if '"ok":true' not in reply.replace(" ", ""):
            raise RuntimeError(f"screenshot action failed: {reply}")
        deadline = time.monotonic() + TIMEOUT
        while True:
            for path in set(self.shots.iterdir()) - before:
                if path.suffix == ".png":
                    try:
                        data = path.read_bytes()
                    except OSError:
                        continue
                    if data.endswith(PNG_END):
                        elapsed = (time.perf_counter() - start) * 1000
                        path.unlink()
                        return elapsed
            if time.monotonic() > deadline:
                raise RuntimeError("native screenshot file did not complete")
            time.sleep(0.0002)

    def ipc_outputs(self):
        start = time.perf_counter()
        reply = ipc(self.ipc_path, "outputs")
        elapsed = (time.perf_counter() - start) * 1000
        if self.output not in reply:
            raise RuntimeError("outputs reply misses the output")
        return elapsed


def cases(bench, notes, daemon):
    python = sys.executable
    grim_target = bench.dir / "grim.png"
    scales = iter(int(i % 2 == 0) for i in range(10**9))

    def grim():
        elapsed, _ = bench.run(["grim", str(grim_target)])
        grim_target.unlink()
        return elapsed

    def capture_with(command):
        def run():
            elapsed, result = bench.run([*command, "capture-wayland", "full", "false", bench.output])
            reply = json.loads(result.stdout)
            if reply.get("ok") is not True:
                raise RuntimeError(f"{command[-1]} failed: {reply}")
            Path(reply["value"]["path"]).unlink()
            return elapsed
        return run

    def wlr_randr_query():
        return bench.run(["wlr-randr"])[0]

    def outputctl_preview():
        elapsed, result = bench.run([daemon, "--outputctl", "--preview"])
        if json.loads(result.stdout).get("ok") is not True:
            raise RuntimeError(f"outputctl preview failed: {result.stdout[-400:]!r}")
        return elapsed

    def wlr_randr_apply():
        scale = "1.25" if next(scales) else "1"
        return bench.run(["wlr-randr", "--output", bench.output, "--scale", scale])[0]

    def gammastep():
        # The shell's constant-temperature command runs until stopped. End at the
        # first verdict about gamma support: wlr-gamma-control negotiation is done.
        # A headless output without a gamma ramp reports "do not support".
        start = time.perf_counter()
        process = subprocess.Popen(
            ["gammastep", "-v", "-m", "wayland", "-l", "0:0", "-t", "4500:4500", "-r"],
            env=bench.env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE, text=True)
        try:
            for line in process.stderr:
                if "gamma adjustment" in line:
                    elapsed = (time.perf_counter() - start) * 1000
                    notes.setdefault("gammastep", line.strip())
                    return elapsed
            raise RuntimeError(f"gammastep exited {process.wait()} without a gamma verdict")
        finally:
            process.kill()
            process.wait()

    return {
        "floor: spawn /bin/true": lambda: bench.run(["/bin/true"])[0],
        "floor: python3 -B -c pass": lambda: bench.run([python, "-B", "-c", "pass"])[0],
        "screenshot: daemon --capture (grim, standalone shell path)": capture_with([daemon, "--capture"]),
        "screenshot: capture.py (grim, Plasma fallback)": capture_with([python, "-B", str(CAPTURE)]),
        "screenshot: grim only": grim,
        "screenshot: IPC action screenshot": bench.native_screenshot,
        "outputs read: daemon --outputctl --preview (shell path)": outputctl_preview,
        "outputs read: wlr-randr only": wlr_randr_query,
        "outputs read: IPC outputs": bench.ipc_outputs,
        "outputs apply: wlr-randr --scale": wlr_randr_apply,
        "night light: gammastep start until gamma verdict": gammastep,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--compositor", required=True)
    parser.add_argument("--daemon", default="marshmallow-daemon")
    parser.add_argument("--tools-bin", default="")
    parser.add_argument("--rounds", type=int, default=40)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    if not 2 <= args.rounds <= 1000:
        parser.error("--rounds must be 2..1000")
    with tempfile.TemporaryDirectory(prefix="mm-native-bench-") as temp:
        bench = Bench(args.compositor, args.tools_bin, Path(temp))
        notes = {}
        try:
            table = cases(bench, notes, args.daemon)
            samples = {name: [] for name in table}
            failures = {}
            for name, case in table.items():  # warm-up: page cache, dynamic linker
                try:
                    case()
                except Exception as error:  # report the case as unavailable, keep the others
                    failures[name] = str(error)[:300]
            for _ in range(args.rounds):  # alternate so drift hits every case alike
                for name, case in table.items():
                    if name not in failures:
                        samples[name].append(case())
        finally:
            bench.close()
    report = {
        "rounds": args.rounds,
        "results": {name: summarize(values) for name, values in samples.items() if values},
        "unavailable": failures,
        "notes": notes,
    }
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 0
    print(f"rounds={args.rounds}")
    for name, value in report["results"].items():
        print(f"{name:<52} p50={value['p50Ms']:>8.2f}ms p95={value['p95Ms']:>8.2f}ms "
              f"max={value['maxMs']:>8.2f}ms")
    for name, error in failures.items():
        print(f"{name:<52} unavailable: {error}")
    for name, note in notes.items():
        print(f"note {name}: {note}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
