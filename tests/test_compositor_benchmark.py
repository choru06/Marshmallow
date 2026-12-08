#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
import importlib.util
from pathlib import Path
import tempfile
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
            with patch.object(benchmark.time, "monotonic", return_value=1.5):
                self.assertEqual(benchmark.sample(123, root), {"ticks": 105, "started": 123, "pssKiB": None, "sampledAt": 1.5})
            (proc / "smaps_rollup").write_text("Rss: 1000 kB\nPss: 123 kB\n")
            self.assertEqual(benchmark.sample(123, root)["pssKiB"], 123)
    def test_cpu_and_pss_totals_and_reused_pid(self):
        roles = {"shell": 123, "daemon": 124}
        first = {"shell":{"ticks":100,"started":1,"pssKiB":10,"sampledAt":1}, "daemon":{"ticks":10,"started":2,"pssKiB":20,"sampledAt":1}}
        last = {"shell":{"ticks":200,"started":1,"pssKiB":12,"sampledAt":3}, "daemon":{"ticks":60,"started":2,"pssKiB":25,"sampledAt":3}}
        value = benchmark.report("test", roles, first, last, 2, 100)
        self.assertEqual(value["totalCpuPercent"], 75.0)
        self.assertEqual(value["totalPssEndKiB"], 37)
        last["shell"]["pssKiB"] = None
        self.assertIsNone(benchmark.report("test", roles, first, last, 2, 100)["totalPssEndKiB"])
        last["shell"]["started"] = 99
        with self.assertRaises(ValueError):
            benchmark.report("test", roles, first, last, 2, 100)
    def test_per_process_interval_excludes_sampling_overhead(self):
        roles = {"compositor": 1, "shell": 2}
        first = {"compositor": {"ticks": 0, "started": 1, "pssKiB": 10, "sampledAt": 1},
                 "shell": {"ticks": 0, "started": 2, "pssKiB": 20, "sampledAt": 3}}
        last = {"compositor": {"ticks": 100, "started": 1, "pssKiB": 11, "sampledAt": 2},
                "shell": {"ticks": 200, "started": 2, "pssKiB": 21, "sampledAt": 5}}
        value = benchmark.report("asymmetric sampling", roles, first, last, 6, 100)
        self.assertEqual([row["cpuPercent"] for row in value["processes"]], [100, 100])
        self.assertEqual([row["cpuIntervalSeconds"] for row in value["processes"]], [1, 2])
        self.assertEqual(value["totalCpuPercent"], 200)
        self.assertEqual(value["elapsedSeconds"], 6)
        for invalid in (3, 2, float("nan"), float("inf")):
            last["shell"]["sampledAt"] = invalid
            with self.assertRaises(ValueError):
                benchmark.report("invalid interval", roles, first, last, 6, 100)

    def test_timestamp_precedes_pss_read_and_pid_recheck(self):
        events = []
        def read(path):
            events.append(path.name)
            return stat() if path.name == "stat" else "Pss: 10 kB\n"
        def clock():
            events.append("clock")
            return 12.5
        with patch.object(Path, "read_text", read), patch.object(benchmark.time, "monotonic", clock):
            value = benchmark.sample(123)
        self.assertEqual(events, ["stat", "clock", "smaps_rollup", "stat"])
        self.assertEqual(value["sampledAt"], 12.5)

    def test_typed_arguments(self):
        self.assertEqual(benchmark.role_pid("shell=123"), ("shell", 123))
        for value in ("shell=0", "shell=-1", "shell=abc", "shell;exec=1"):
            with self.assertRaises(Exception):
                benchmark.role_pid(value)

if __name__ == "__main__":
    unittest.main()
