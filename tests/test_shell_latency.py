"""Validate the latency report contract without Qt or Wayland."""
import contextlib
import io
import json
import unittest
from unittest.mock import patch

import shell_smoke
import benchmark_shell_latency as benchmark


class ShellLatencyTests(unittest.TestCase):
    def test_standalone_latency_uses_primary_output_and_real_loader(self):
        output = io.StringIO()
        with patch("shell_smoke.shutil.which", return_value=None), contextlib.redirect_stdout(output):
            code = shell_smoke.main(["--marshmallow-headless", "--latency-report", "--latency-common",
                                     "--latency-page-load", "--require-runtime"])
        report = json.loads(next(line[11:] for line in output.getvalue().splitlines()
                                 if line.startswith("MM-LATENCY ")))
        self.assertEqual(code, 1)
        self.assertFalse(report["complete"])
        self.assertEqual(report["compositor"], "marshmallow-headless")
        self.assertEqual(report["sessionMode"], "standalone")
        self.assertEqual(report["outputSize"], [1024, 768])
        self.assertEqual(report["readinessEndpoint"], "pageLoadState")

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

    def test_common_route_loader_readiness_is_explicit(self):
        output = io.StringIO()
        with patch("shell_smoke.shutil.which", return_value=None), contextlib.redirect_stdout(output):
            code = shell_smoke.main(["--latency-report", "--latency-common", "--latency-page-load",
                                     "--require-runtime"])
        report = json.loads(next(line[11:] for line in output.getvalue().splitlines()
                                 if line.startswith("MM-LATENCY ")))
        self.assertEqual(code, 1)
        self.assertEqual(report["readinessEndpoint"], "pageLoadState")
        self.assertTrue(report["commonRoutes"])
        self.assertFalse(report["complete"])

    def test_common_routes_keep_legacy_readiness_without_loader_option(self):
        output = io.StringIO()
        with patch("shell_smoke.shutil.which", return_value=None), contextlib.redirect_stdout(output):
            shell_smoke.main(["--latency-report", "--latency-common"])
        report = json.loads(next(line[11:] for line in output.getvalue().splitlines()
                                 if line.startswith("MM-LATENCY ")))
        self.assertEqual(report["readinessEndpoint"], "pageState")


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

    def test_p99_requires_100_samples_and_uses_nearest_rank(self):
        old = [self.report(ms) for ms in range(101, 201)]
        new = [self.report(ms / 2) for ms in range(101, 201)]
        metrics = benchmark.compare(old, new, 100)["metrics"]
        self.assertEqual(metrics["startupIpc"]["p99Speedup"], 2)
        self.assertEqual(metrics["startupIpc"]["baseline"]["sampleCount"], 100)
        self.assertEqual(metrics["startupIpc"]["baseline"]["p99"], 199)
        short = benchmark.compare(old[:99], new[:99], 99)["metrics"]
        self.assertIsNone(short["startupIpc"]["baseline"]["p99"])
        self.assertIsNone(short["startupIpc"]["p99Speedup"])

    def test_loader_readiness_can_be_compared_without_legacy_endpoint(self):
        report = dict(self.report(100), readinessEndpoint="pageLoadState")
        result = benchmark.compare([report] * 2, [report] * 2, 2)
        self.assertEqual(result["metadata"]["readinessEndpoint"], "pageLoadState")

    def test_refuses_missing_or_mismatched_samples(self):
        with self.assertRaisesRegex(ValueError, "measurement settings differ"):
            benchmark.compare([self.report(100)] * 2,
                              [dict(self.report(50), readinessEndpoint="pageLoadState")] * 2, 2)
        for key, value in (("pollIntervalMs", 100), ("complete", False),
                           ("startupIpcMs", 0), ("skipped", True)):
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
