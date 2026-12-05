#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
import importlib.util
from pathlib import Path
import tempfile
import unittest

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
            self.assertEqual(benchmark.sample(123, root), {"ticks": 105, "started": 123, "pssKiB": None})
            (proc / "smaps_rollup").write_text("Rss: 1000 kB\nPss: 123 kB\n")
            self.assertEqual(benchmark.sample(123, root)["pssKiB"], 123)
    def test_cpu_and_pss_totals_and_reused_pid(self):
        roles = {"shell": 123, "daemon": 124}
        first = {"shell":{"ticks":100,"started":1,"pssKiB":10}, "daemon":{"ticks":10,"started":2,"pssKiB":20}}
        last = {"shell":{"ticks":200,"started":1,"pssKiB":12}, "daemon":{"ticks":60,"started":2,"pssKiB":25}}
        value = benchmark.report("test", roles, first, last, 2, 100)
        self.assertEqual(value["totalCpuPercent"], 75.0)
        self.assertEqual(value["totalPssEndKiB"], 37)
        last["shell"]["pssKiB"] = None
        self.assertIsNone(benchmark.report("test", roles, first, last, 2, 100)["totalPssEndKiB"])
        last["shell"]["started"] = 99
        with self.assertRaises(ValueError):
            benchmark.report("test", roles, first, last, 2, 100)
    def test_typed_arguments(self):
        self.assertEqual(benchmark.role_pid("shell=123"), ("shell", 123))
        for value in ("shell=0", "shell=-1", "shell=abc", "shell;exec=1"):
            with self.assertRaises(Exception):
                benchmark.role_pid(value)

if __name__ == "__main__":
    unittest.main()
