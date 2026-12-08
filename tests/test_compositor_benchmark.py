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

if __name__ == "__main__":
    unittest.main()
