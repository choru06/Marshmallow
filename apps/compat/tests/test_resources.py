# SPDX-License-Identifier: MIT
import contextlib
from dataclasses import replace
import io
import json
import unittest
from unittest.mock import patch

from apps.compat.__main__ import main
from apps.compat.core import CompatError
from apps.compat.resources import IdleEvidence, assess_budget, idle_offer, parse_meminfo


class ResourceTests(unittest.TestCase):
    def test_meminfo(self):
        self.assertEqual(parse_meminfo("MemTotal: 8192000 kB\nMemAvailable: 2048000 kB\n"), (8000, 2000))
        self.assertEqual(parse_meminfo("MemTotal: 1024 kB\nMemAvailable: 0 kB\n"), (1, 0))

    def test_meminfo_unknown(self):
        for value in ("", "MemTotal: 1024 kB\n", "MemTotal: 1024 kB\nMemAvailable: 2048 kB",
                      "MemTotal: 1024 kB\nMemAvailable: -1 kB",
                      "MemTotal: 1024 kB\nMemAvailable: 1 B",
                      "MemTotal: 1024 kB\nMemTotal: 1024 kB\nMemAvailable: 0 kB"):
            with self.subTest(value=value):
                self.assertIsNone(parse_meminfo(value))

    def test_no_fabricated_estimates(self):
        for memory, peak, reserve in [(None, 1024, 512), ((8000, 2000), None, 512),
                                      ((8000, 2000), 1024, None)]:
            self.assertEqual(assess_budget(memory, peak, reserve)["status"], "unknown")

    def test_margin(self):
        result = assess_budget((8000, 2000), 1500, 512)
        self.assertEqual(result["status"], "warn-insufficient-headroom")
        self.assertEqual(result["margin_mib"], -12)
        self.assertTrue(result["advisory_only"])
        self.assertFalse(result["cgroup_limit_checked"])
        self.assertEqual(assess_budget((8000, 2000), 1488, 512)["status"], "estimated-headroom")

    def test_invalid_values(self):
        for peak in (-1, True, 0.5, 1 << 40):
            with self.assertRaises(CompatError):
                assess_budget((8000, 2000), peak, 512)
        with self.assertRaises(CompatError):
            assess_budget((8000, 9000), 1024, 512)

    def test_idle_unknown_and_shared_protected(self):
        eligible = IdleEvidence(owned=True, exclusive=True, ready_idle=True, leases=0,
                                background_work=False, user_opt_in=True, idle_seconds=120,
                                idle_threshold=120, battery_saver=True)
        self.assertEqual(idle_offer(eligible), "offer-graceful-stop")
        self.assertEqual(idle_offer(IdleEvidence()), "keep")
        for key, value in [("owned", False), ("exclusive", False), ("ready_idle", False),
                           ("leases", 1), ("leases", -1), ("leases", False),
                           ("background_work", True), ("background_work", None),
                           ("user_opt_in", False), ("idle_seconds", 119), ("idle_threshold", 0),
                           ("battery_saver", False)]:
            with self.subTest(key=key):
                self.assertEqual(idle_offer(replace(eligible, **{key: value})), "keep")
        self.assertEqual(idle_offer(replace(eligible, battery_saver=False, sustained_pressure=True)),
                         "offer-graceful-stop")

    def test_budget_cli_never_executes(self):
        output = io.StringIO()
        with patch("apps.compat.__main__.read_host_memory", return_value=(8000, 2000)), \
                patch("apps.compat.__main__.execute") as execute, \
                patch("apps.compat.__main__.make_plan") as plan, contextlib.redirect_stdout(output):
            self.assertEqual(main(["budget", "--peak-mib", "1500", "--reserve-mib", "512"]), 0)
        plan.assert_not_called()
        execute.assert_not_called()
        self.assertEqual(json.loads(output.getvalue())["status"], "warn-insufficient-headroom")


if __name__ == "__main__":
    unittest.main()
