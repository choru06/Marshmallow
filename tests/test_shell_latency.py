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


    def test_refuses_equal_but_unsupported_profiles(self):
        for key, value in (("schemaVersion", 3), ("backend", "hardware"),
                           ("compositor", "other"), ("outputSize", [1920, 1080]),
                           ("outputSize", [1280.0, 800]), ("sessionMode", "standalone"),
                           ("pollIntervalMs", 0), ("pollIntervalMs", True),
                           ("repeats", 2.0), ("commonRoutes", 1)):
            with self.subTest(key=key, value=value), self.assertRaises(ValueError):
                report = dict(self.report(100), **{key: value})
                benchmark.compare([report] * 2, [report] * 2, 2)

    def test_invalid_series_and_unrepresentable_speedup(self):
        for key, value in (("firstPageMs", []), ("repeatPageMs", None),
                           ("startupIpcMs", 10**400)):
            with self.subTest(key=key), self.assertRaises(ValueError):
                report = dict(self.report(100), **{key: value})
                benchmark.compare([report] * 2, [self.report(1)] * 2, 2)
        report = self.report(100)
        report["repeatPageMs"]["apps"] = []
        with self.assertRaises(ValueError):
            benchmark.compare([report] * 2, [self.report(1)] * 2, 2)
        for before, after in ((1e300, 1e-300), (1e-300, 1e300)):
            with self.subTest(before=before), self.assertRaises(ValueError):
                benchmark.compare([self.report(before)] * 2, [self.report(after)] * 2, 2)

    def test_parse_report_rejects_nonfinite_and_duplicate_json(self):
        for raw in ('{"failures":[],"x":NaN}', '{"failures":[],"x":Infinity}',
                    '{"failures":[],"x":-Infinity}', '{"failures":[],"x":1e999}',
                    '{"failures":[],"x":{"key":1,"key":2}}',
                    '{"failures":[],"failures":[]}', '[]', '{"failures":null}'):
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                benchmark.parse_report(raw)
        self.assertEqual(benchmark.parse_report('{"failures":[],"x":1.5}'),
                         {"failures": [], "x": 1.5})

    def test_cli_rejects_report_settings_different_from_request(self):
        argv = ["--baseline", "/baseline", "--candidate", "/candidate",
                "--runs", "2", "--repeats", "2", "--poll-ms", "10", "--target-speedup", "100"]
        output = io.StringIO()
        with patch.object(benchmark, "revision", side_effect=lambda root: root.name), \
                patch.object(benchmark, "launch", return_value=self.report(100)), \
                contextlib.redirect_stdout(output), contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(benchmark.main(argv), 1)
        result = json.loads(output.getvalue().split("MM-COMPARISON ", 1)[1])
        self.assertFalse(result["complete"])
        self.assertNotIn("goal", result)
        self.assertIn("requested settings", result["error"])

    def test_target_requires_every_metric_and_both_percentiles(self):
        comparison = benchmark.compare([self.report(100)] * 2, [self.report(1)] * 2, 2)
        metrics = comparison["metrics"]
        goal = benchmark.assess_target(metrics, 100)
        self.assertTrue(goal["met"])
        self.assertEqual(len(goal["checks"]), 18)
        # A rounded display value of 100.000 must not count as a pass.
        metrics["repeat.apps"]["candidate"]["p95"] = 2.000001
        goal = benchmark.assess_target(metrics, 100)
        self.assertFalse(goal["met"])
        self.assertEqual([(x["metric"], x["percentile"]) for x in goal["failed"]],
                         [("repeat.apps", "p95")])
        self.assertEqual(goal["worst"]["metric"], "repeat.apps")
        with self.assertRaises(ValueError):
            benchmark.assess_target({}, 100)

    def test_target_cli_distinguishes_unmet_goal_from_incomplete_measurement(self):
        argv = ["--baseline", "/baseline", "--candidate", "/candidate",
                "--runs", "2", "--repeats", "2", "--target-speedup", "100"]
        for expected, candidate in ((0, self.report(1)), (2, self.report(2)),
                                    (1, dict(self.report(1), complete=False))):
            output = io.StringIO()
            with patch.object(benchmark, "revision", side_effect=lambda root: root.name), \
                    patch.object(benchmark, "launch", side_effect=lambda root, *_:
                                 self.report(100) if root.name == "baseline" else candidate), \
                    contextlib.redirect_stdout(output), contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(benchmark.main(argv), expected)
            result = json.loads(output.getvalue().split("MM-COMPARISON ", 1)[1])
            self.assertEqual(result["complete"], expected != 1)
            if expected != 1:
                self.assertEqual(result["goal"]["met"], expected == 0)
            else:
                self.assertNotIn("goal", result)


if __name__ == "__main__":
    unittest.main()
