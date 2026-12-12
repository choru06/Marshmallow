#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
import contextlib
import importlib.util
import io
import json
from pathlib import Path
import socket
import tempfile
import threading
import unittest
from unittest.mock import patch

path = Path(__file__).resolve().parents[1] / "source/benchmark_compositors.py"
spec = importlib.util.spec_from_file_location("benchmark", path)
benchmark = importlib.util.module_from_spec(spec)
spec.loader.exec_module(benchmark)

def stat(ticks=100, started=123):
    fields = ["S"] + ["0"] * 20
    fields[11] = str(ticks)
    fields[12] = "5"
    fields[19] = str(started)
    return "123 (a ) b) " + " ".join(fields)

class BenchmarkTests(unittest.TestCase):
    def test_proc_parsing_and_missing_pss(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            proc = root / "123"
            proc.mkdir()
            (proc / "stat").write_text(stat())
            with patch.object(benchmark.time, "monotonic_ns", side_effect=[100, 120]):
                self.assertEqual(benchmark.sample(123, root), {"ticks": 105, "started": 123, "pssKiB": None, "sampledAtNs": 110})
            (proc / "smaps_rollup").write_text("Rss: 1000 kB\nPss: 123 kB\n")
            self.assertEqual(benchmark.sample(123, root)["pssKiB"], 123)
    def test_cpu_and_pss_totals_and_reused_pid(self):
        roles = {"shell": 123, "daemon": 124}
        first = {"shell":{"ticks":100,"started":1,"pssKiB":10,"sampledAtNs":0}, "daemon":{"ticks":10,"started":2,"pssKiB":20,"sampledAtNs":100}}
        last = {"shell":{"ticks":200,"started":1,"pssKiB":12,"sampledAtNs":2000000000}, "daemon":{"ticks":60,"started":2,"pssKiB":25,"sampledAtNs":2000000100}}
        value = benchmark.report("test", roles, first, last, 2, 100)
        self.assertEqual(value["totalCpuPercent"], 75.0)
        self.assertEqual(value["totalPssEndKiB"], 37)
        last["shell"]["pssKiB"] = None
        self.assertIsNone(benchmark.report("test", roles, first, last, 2, 100)["totalPssEndKiB"])
        last["shell"]["started"] = 99
        with self.assertRaises(ValueError):
            benchmark.report("test", roles, first, last, 2, 100)
    def test_each_cpu_delta_uses_its_own_stat_interval(self):
        roles = {"shell": 123, "daemon": 124}
        first = {"shell": {"ticks": 100, "started": 1, "pssKiB": 10, "sampledAtNs": 0},
                 "daemon": {"ticks": 200, "started": 2, "pssKiB": 20, "sampledAtNs": 1000000000}}
        last = {"shell": {"ticks": 300, "started": 1, "pssKiB": 12, "sampledAtNs": 2000000000},
                "daemon": {"ticks": 500, "started": 2, "pssKiB": 25, "sampledAtNs": 4000000000}}
        value = benchmark.report("test", roles, first, last, 5, 100)
        self.assertEqual([row["cpuPercent"] for row in value["processes"]], [100.0, 100.0])
        self.assertEqual([row["cpuElapsedSeconds"] for row in value["processes"]], [2.0, 3.0])
        self.assertEqual(value["totalCpuPercent"], 200.0)
        self.assertEqual(value["elapsedSeconds"], 5.0)
        for bad in (None, True, -1, 0, 100):
            with self.subTest(bad=bad), self.assertRaisesRegex(ValueError, "invalid CPU sample interval"):
                benchmark.report("test", roles, first,
                                 {**last, "daemon": {**last["daemon"], "sampledAtNs": bad}}, 5, 100)

    def test_stat_timestamp_brackets_cpu_read_before_pss_and_pid_recheck(self):
        events = iter(("clock", "stat", "clock", "smaps_rollup", "stat"))

        def read(path):
            self.assertEqual(path.name, next(events))
            return stat() if path.name == "stat" else "Pss: 10 kB\n"

        clock_values = iter((100, 120))

        def clock():
            self.assertEqual(next(events), "clock")
            return next(clock_values)

        with patch.object(Path, "read_text", read), patch.object(benchmark.time, "monotonic_ns", clock):
            value = benchmark.sample(123)

        self.assertEqual(value, {"ticks": 105, "started": 123, "pssKiB": 10, "sampledAtNs": 110})
        self.assertEqual(list(events), [])

    def test_typed_arguments(self):
        self.assertEqual(benchmark.role_pid("shell=123"), ("shell", 123))
        for value in ("shell=0", "shell=-1", "shell=abc", "shell;exec=1"):
            with self.assertRaises(Exception):
                benchmark.role_pid(value)


def series(count, p95=16.7, p99=17.1):
    return {"count": count, "total": count, "p50": 16.6 if count else None,
            "p95": p95 if count else None, "p99": p99 if count else None, "max": 20.0 if count else None}


def stats_reply(window_ms=61_000, interval_count=3000):
    return {"ok": True, "window_ms": window_ms, "window_limit": 8192, "idle_gap_ms": 250, "outputs": [
        {"name": "eDP-1", "refresh_mhz": 60000, "frames": 3001, "render_errors": 0, "missed_vblanks": 4,
         "idle_gaps": 0, "hardware_timestamps": True, "render_ms": series(3001, 2.5, 4.0),
         "present_latency_ms": series(3001, 12.0, 15.0), "frame_interval_ms": series(interval_count)},
        {"name": "HDMI-A-1", "refresh_mhz": 75000, "frames": 2, "render_errors": 1, "missed_vblanks": 0,
         "idle_gaps": 1, "hardware_timestamps": True, "render_ms": series(2),
         "present_latency_ms": series(2), "frame_interval_ms": series(1)},
    ]}


@contextlib.contextmanager
def fake_compositor(replies):
    """A one-request-per-connection Unix socket server, like the compositor's IPC."""
    with tempfile.TemporaryDirectory() as directory:
        path = Path(directory) / "marshmallow-compositor-wayland-9.sock"
        server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        server.bind(str(path))
        server.listen()
        requests = []

        def serve():
            for reply in replies:
                connection, _ = server.accept()
                with connection:
                    data = b""
                    while not data.endswith(b"\n"):
                        chunk = connection.recv(4096)
                        if not chunk:
                            break
                        data += chunk
                    requests.append(data.decode())
                    connection.sendall(reply if isinstance(reply, bytes) else json.dumps(reply).encode() + b"\n")

        thread = threading.Thread(target=serve, daemon=True)
        thread.start()
        try:
            yield path, requests
        finally:
            thread.join(timeout=5)
            server.close()


class CompositorStatsTests(unittest.TestCase):
    def test_socket_path_follows_the_session_and_rejects_unsafe_names(self):
        env = {"XDG_RUNTIME_DIR": "/run/user/1000", "WAYLAND_DISPLAY": "wayland-1"}
        self.assertEqual(benchmark.compositor_socket(env=env),
                         Path("/run/user/1000/marshmallow-compositor-wayland-1.sock"))
        self.assertEqual(benchmark.compositor_socket("/tmp/x.sock", env={}), Path("/tmp/x.sock"))
        for display in ("", "..", "../x", "a/b", "a" * 65):
            with self.subTest(display=display), self.assertRaises(ValueError):
                benchmark.compositor_socket(env={**env, "WAYLAND_DISPLAY": display})
        with self.assertRaises(ValueError):
            benchmark.compositor_socket(env={"WAYLAND_DISPLAY": "wayland-1"})

    def test_request_reads_one_terminated_json_reply(self):
        with fake_compositor([{"ok": True, "message": "frame statistics reset"}]) as (path, requests):
            self.assertEqual(benchmark.compositor_request(path, "stats reset")["message"], "frame statistics reset")
        self.assertEqual(requests, ["stats reset\n"])

    def test_request_rejects_errors_truncation_and_oversize(self):
        bad = [
            {"ok": False, "error": "unknown request"},
            b'{"ok": true}',
            b'{"ok": true, "x": NaN}\n',
            b"\xff\n",
            b"[1]\n",
            b'{"ok": true, "pad": "' + b"x" * benchmark.MAX_RESPONSE_BYTES + b'"}\n',
        ]
        for reply in bad:
            with self.subTest(reply=reply if isinstance(reply, dict) else reply[:40]):
                with fake_compositor([reply]) as (path, _):
                    with self.assertRaises(ValueError):
                        benchmark.compositor_request(path, "stats")

    def test_summary_uses_the_primary_output_and_needs_enough_intervals(self):
        value = benchmark.frame_summary(stats_reply(), 60.0)
        self.assertEqual((value["frameP95Ms"], value["frameP99Ms"]), (16.7, 17.1))
        primary, second = value["outputs"]
        self.assertEqual(primary["name"], "eDP-1")
        self.assertEqual(primary["missedVblanks"], 4)
        self.assertEqual((primary["renderP95Ms"], primary["presentLatencyP99Ms"]), (2.5, 15.0))
        self.assertIsNone(second["frameP95Ms"])
        sparse = benchmark.frame_summary(stats_reply(interval_count=benchmark.MIN_FRAME_SAMPLES - 1), 60.0)
        self.assertIsNone(sparse["frameP95Ms"])
        self.assertIsNone(benchmark.frame_summary({"window_ms": 61_000, "outputs": []}, 60.0)["frameP95Ms"])

    def test_summary_rejects_a_reset_window_and_malformed_series(self):
        with self.assertRaisesRegex(ValueError, "reset during the measurement"):
            benchmark.frame_summary(stats_reply(window_ms=5_000), 60.0)
        broken = stats_reply()
        broken["outputs"][0]["frame_interval_ms"]["p95"] = -1
        with self.assertRaises(ValueError):
            benchmark.frame_summary(broken, 60.0)
        broken = stats_reply()
        broken["outputs"][0]["frames"] = True
        with self.assertRaises(ValueError):
            benchmark.frame_summary(broken, 60.0)
        with self.assertRaises(ValueError):
            benchmark.frame_summary({"window_ms": 61_000, "outputs": [None]}, 60.0)

    def test_cli_resets_before_sampling_and_reports_frames_afterwards(self):
        process = {"ticks": 100, "started": 1, "pssKiB": 10, "sampledAtNs": 0}
        later = {"ticks": 200, "started": 1, "pssKiB": 12, "sampledAtNs": 1_000_000_000}
        replies = [{"ok": True, "message": "frame statistics reset"}, stats_reply(window_ms=1_100)]
        with fake_compositor(replies) as (path, requests), \
                patch.object(benchmark, "sample", side_effect=[process, later]), \
                patch.object(benchmark.time, "sleep"), \
                patch.object(benchmark.time, "monotonic", side_effect=[0.0, 1.0]):
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                code = benchmark.main(["--label", "marshmallow-idle", "--pid", "compositor=123",
                                       "--duration", "1", "--compositor-stats", "--compositor-socket", str(path)])
        self.assertEqual(code, 0)
        self.assertEqual(requests, ["stats reset\n", "stats\n"])
        value = json.loads(out.getvalue())
        self.assertEqual(value["compositorFrames"]["frameP99Ms"], 17.1)
        self.assertEqual(value["processes"][0]["role"], "compositor")

    def test_cli_fails_without_a_reachable_compositor(self):
        with tempfile.TemporaryDirectory() as directory:
            err = io.StringIO()
            with contextlib.redirect_stderr(err), patch.object(benchmark, "sample") as sampler:
                code = benchmark.main(["--label", "x", "--pid", "compositor=123", "--duration", "1",
                                       "--compositor-stats", "--compositor-socket", str(Path(directory) / "missing.sock")])
        self.assertEqual(code, 1)
        self.assertIn("measurement failed:", err.getvalue())
        sampler.assert_not_called()

    def test_socket_option_requires_stats(self):
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            benchmark.main(["--label", "x", "--pid", "compositor=123", "--compositor-socket", "/tmp/x.sock"])

if __name__ == "__main__":
    unittest.main()
