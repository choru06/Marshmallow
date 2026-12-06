"""Validate the latency report contract without Qt or Wayland."""
import contextlib
import io
import json
import unittest
from unittest.mock import patch

import shell_smoke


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


if __name__ == "__main__":
    unittest.main()
