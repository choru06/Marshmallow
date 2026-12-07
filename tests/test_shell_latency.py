"""Validate the latency report contract without Qt or Wayland."""
import contextlib
import io
import json
import unittest
from unittest.mock import patch

import shell_smoke
import benchmark_shell_latency as benchmark


class ShellLatencyTests(unittest.TestCase):
    def test_nearest_rank_and_partial_samples(self):
        self.assertEqual(shell_smoke.summarize_samples([], 20),
                         {"samples": [], "expected": 20, "complete": False, "p50": None, "p95": None})
        result = shell_smoke.summarize_samples([50, 10, 30, 20, 40], 20)
        self.assertEqual(result["samples"], [50, 10, 30, 20, 40])
        self.assertEqual((result["p50"], result["p95"]), (30, 50))
        self.assertFalse(result["complete"])
        self.assertTrue(shell_smoke.summarize_samples(list(range(1, 21)), 20)["complete"])

    def test_missing_runtime_reports_incomplete_for_skip_and_required(self):
        for required in (False, True):
            with self.subTest(required=required), patch("shell_smoke.shutil.which", return_value=None):
                output = io.StringIO()
                with contextlib.redirect_stdout(output):
                    code = shell_smoke.main(["--latency-report"] + (["--require-runtime"] if required else []))
                report = json.loads(next(line[11:] for line in output.getvalue().splitlines()
                                         if line.startswith("MM-LATENCY ")))
                self.assertEqual(code, int(required))
                self.assertFalse(report["complete"])
                self.assertEqual(report["skipped"], not required)
                self.assertEqual(report["schemaVersion"], 2)
                self.assertEqual(report["pollIntervalMs"], 20)
                self.assertIsNone(report["startupIpcMs"])
                self.assertEqual(report["failures"], ["missing runtime: qs"])


class ComparisonTests(unittest.TestCase):
    def report(self, ms):
        return {"schemaVersion": 2, "backend": "software", "compositor": "virtual-kwin",
                "outputSize": [1280, 800], "pollIntervalMs": 20, "repeats": 2,
                "readinessEndpoint": "pageState", "sessionMode": "plasma-compat", "commonRoutes": True,
                "complete": True, "skipped": False, "failures": [], "startupIpcMs": ms,
                "firstPageMs": {call: ms for call, page in shell_smoke.COMMON_PAGES},
                "repeatPageMs": {page: shell_smoke.summarize_samples([ms, ms * 2], 2)
                                 for call, page in shell_smoke.COMMON_PAGES}}

    def test_same_endpoint_and_pooled_samples(self):
        result = benchmark.compare([self.report(100), self.report(120)],
                                   [self.report(50), self.report(60)], 2)
        self.assertEqual(result["metrics"]["startupIpc"]["p50Speedup"], 2)
        self.assertEqual(result["metrics"]["repeat.apps"]["p95Speedup"], 2)
        self.assertEqual(result["metrics"]["repeat.apps"]["baseline"]["samples"], [100, 200, 120, 240])

    def test_target_uses_unrounded_ratios_and_both_percentiles(self):
        metrics = {"startupIpc": {"baseline": {"p50": 100, "p95": 99.9999},
                                  "candidate": {"p50": 1, "p95": 1},
                                  "p50Speedup": 100, "p95Speedup": 100}}
        self.assertEqual(benchmark.evaluate_target(metrics, 100),
                         {"speedup": 100, "met": False, "belowTarget": ["startupIpc.p95"]})
        metrics["startupIpc"]["baseline"]["p95"] = 100
        self.assertTrue(benchmark.evaluate_target(metrics, 100)["met"])
        for target in (0, -1, float("nan"), float("inf")):
            with self.assertRaises(ValueError):
                benchmark.evaluate_target(metrics, target)
        with self.assertRaises(ValueError):
            benchmark.evaluate_target({}, 100)

    def test_refuses_missing_or_mismatched_samples(self):
        for key, value in (("readinessEndpoint", "pageLoadState"), ("pollIntervalMs", 100),
                           ("complete", False), ("startupIpcMs", 0), ("skipped", True)):
            with self.subTest(key=key), self.assertRaises(ValueError):
                benchmark.compare([self.report(100)] * 2,
                                  [dict(self.report(50), **{key: value})] * 2, 2)
        broken = self.report(50)
        broken["repeatPageMs"]["apps"]["samples"] = [50]
        with self.assertRaises(ValueError):
            benchmark.compare([self.report(100)] * 2, [broken] * 2, 2)
        with self.assertRaises(ValueError):
            benchmark.compare([self.report(100)], [self.report(50)] * 2, 2)


if __name__ == "__main__":
    unittest.main()
