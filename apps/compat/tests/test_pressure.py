# SPDX-License-Identifier: MIT
import contextlib
import io
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from apps.compat import pressure
from apps.compat.core import CompatError

PSI = "some avg10=2.50 avg60=1.20 avg300=0.10 total=123\nfull avg10=0.10 avg60=0.00 avg300=0.00 total=2\n"
EVENTS = "low 0\nhigh 4\nmax 3\noom 1\noom_kill 0\noom_group_kill 0\n"


class PressureTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        self.proc = self.base / "proc"
        self.root = self.base / "cgroup"
        self.proc.mkdir()
        self.root.mkdir()
        self.parent = self.root / "user.slice"
        self.leaf = self.parent / "app.scope"
        self.leaf.mkdir(parents=True)
        dev = self.root.stat().st_dev
        self.mount = f"31 22 {os.major(dev)}:{os.minor(dev)} / /sys/fs/cgroup rw - cgroup2 cgroup rw\n"
        (self.proc / "mountinfo").write_text(self.mount)
        (self.proc / "cgroup").write_text("0::/user.slice/app.scope\n")
        self.level(self.parent, 900, 1000, 950)
        self.level(self.leaf, 100, 500, 450)

    def level(self, path, current, maximum, high):
        for name, value in (("memory.current", current), ("memory.max", maximum), ("memory.high", high)):
            (path / name).write_text(str(value) + "\n")

    def group(self):
        return pressure.cgroup_snapshot(self.proc, self.root)

    def test_ancestor_and_sibling_usage(self):
        result = self.group()
        self.assertEqual(result["status"], "visible-snapshot")
        self.assertEqual(result["visible_levels"], 3)
        self.assertEqual(result["visible_hard_margin_bytes"], 100)
        self.assertEqual(result["visible_high_margin_bytes"], 50)
        self.assertTrue(result["visible_hard_limits_complete"])
        self.assertFalse(result["global_ancestry_verified"])
        self.assertFalse(result["app_scope_verified"])
        self.assertEqual(result["leaf"]["current"]["bytes"], 100)

    def test_unlimited_and_negative_margin(self):
        self.level(self.leaf, 600, "max", 450)
        result = self.group()
        self.assertEqual(result["leaf"]["max"]["status"], "unlimited")
        self.assertEqual(result["visible_hard_margin_bytes"], 100)
        self.assertEqual(result["visible_high_margin_bytes"], -150)
        self.level(self.parent, 1100, 1000, 950)
        self.assertEqual(self.group()["visible_hard_margin_bytes"], -100)

    def test_no_finite_limits_and_incomplete(self):
        self.level(self.parent, 100, "max", "max")
        self.level(self.leaf, 100, "max", "max")
        result = self.group()
        self.assertIsNone(result["visible_hard_margin_bytes"])
        self.assertTrue(result["visible_hard_limits_complete"])
        (self.parent / "memory.max").unlink()
        self.assertFalse(self.group()["visible_hard_limits_complete"])
        (self.parent / "memory.max").write_text("bad")
        self.assertFalse(self.group()["visible_hard_limits_complete"])

    def test_finite_limit_missing_current(self):
        (self.parent / "memory.current").unlink()
        result = self.group()
        self.assertFalse(result["visible_hard_limits_complete"])
        self.assertEqual(result["visible_hard_margin_bytes"], 400)

    def test_optional_peak_swap_events_and_pressure(self):
        (self.leaf / "memory.peak").write_text("123\n")
        (self.leaf / "memory.swap.current").write_text("10\n")
        (self.leaf / "memory.swap.max").write_text("max\n")
        (self.leaf / "memory.events").write_text(EVENTS)
        (self.leaf / "memory.pressure").write_text(PSI)
        leaf = self.group()["leaf"]
        self.assertEqual(leaf["memory_peak"]["bytes"], 123)
        self.assertEqual(leaf["swap_current"]["bytes"], 10)
        self.assertEqual(leaf["swap_max"]["status"], "unlimited")
        self.assertEqual(leaf["events"]["data"]["oom"], 1)
        self.assertEqual(leaf["pressure"]["data"]["some"]["avg10_pct"], 2.5)

    def test_strict_psi(self):
        self.assertEqual(pressure.parse_psi(PSI)["full"]["total_stall_us"], 2)
        some = PSI.splitlines()[0]
        self.assertIsNone(pressure.parse_psi(some))
        self.assertIsNotNone(pressure.parse_psi(some, require_full=False))
        for raw in (PSI.replace("2.50", "nan"), PSI.replace("2.50", "101.00"),
                    PSI.replace("avg60", "avg10"), PSI.replace("total=123", "total=-1"),
                    PSI + PSI, PSI.replace("total=123", "total=18446744073709551616")):
            self.assertIsNone(pressure.parse_psi(raw))

    def test_events_duplicate_and_unknown(self):
        self.assertEqual(pressure.parse_events(EVENTS + "future 2\n")["high"], 4)
        self.assertIsNone(pressure.parse_events(EVENTS + "high 2\n"))
        self.assertIsNone(pressure.parse_events("oom 1\n"))
        self.assertIsNone(pressure.parse_events(EVENTS.replace("max 3", "max -1")))

    def test_scalar_invalid_and_bounded(self):
        for raw in ("-1", "1.0", "1 2", "18446744073709551616", "max"):
            self.assertEqual(pressure.scalar(("ok", raw))["status"], "invalid")
        self.assertEqual(pressure.scalar(("ok", "0\n"))["bytes"], 0)
        path = self.base / "long"
        path.write_text("x" * 100)
        self.assertEqual(pressure.read_text(path, limit=10), ("limit", None))
        path.unlink()
        os.mkfifo(path)
        self.assertEqual(pressure.read_text(path), ("invalid", None))

    def test_membership_refusal(self):
        for value in ("0::/../etc\n", "0::/a//b\n", "0::/a\n0::/b\n",
                      "1:memory:/a\n", "0::relative\n", "0::/a\\b\n"):
            self.assertIsNone(pressure.membership(value))
        self.assertEqual(pressure.membership("0::/\n"), ())

    def test_unsupported_mounts(self):
        path = self.proc / "mountinfo"
        for raw in (self.mount.replace(" / /sys", " /subtree /sys"),
                    self.mount.replace("cgroup2", "cgroup"), self.mount + self.mount,
                    self.mount + "32 31 1:1 / /sys/fs/cgroup/user.slice rw - tmpfs tmpfs rw\n"):
            path.write_text(raw)
            self.assertEqual(self.group()["status"], "unsupported-or-unavailable")

    def test_mount_device_mismatch(self):
        device = self.mount.split()[2]
        (self.proc / "mountinfo").write_text(self.mount.replace(device, "999:999", 1))
        self.assertEqual(self.group()["status"], "mount-changed-or-unavailable")

    def test_directory_symlink_refused(self):
        self.leaf.rename(self.parent / "old")
        self.leaf.symlink_to(self.parent / "old")
        self.assertEqual(self.group()["status"], "hierarchy-unavailable")

    def test_membership_change_discards(self):
        original = pressure.read_level
        def change(fd):
            result = original(fd)
            (self.proc / "cgroup").write_text("0::/user.slice\n")
            return result
        with patch("apps.compat.pressure.read_level", side_effect=change):
            self.assertEqual(self.group()["status"], "hierarchy-changed")

    def test_advisory_warn_even_if_incomplete(self):
        group = {"visible_hard_margin_bytes": 500 * pressure.MIB, "visible_hard_limits_complete": False}
        result = pressure.advisory((8192, 5000), group, 400, 200)
        self.assertEqual(result["status"], "warn-known-headroom")
        self.assertIsNone(result["launch_allowed"])
        self.assertIsNone(result["automatic_action"])
        self.assertEqual(pressure.advisory((8192, 5000), group, 200, 100)["status"], "incomplete-headroom")
        group["visible_hard_limits_complete"] = True
        self.assertEqual(pressure.advisory((8192, 5000), group, 200, 100)["status"], "visible-estimate-only")
        self.assertEqual(pressure.advisory(None, {}, 0, 0)["status"], "unknown")
        with self.assertRaises(CompatError):
            pressure.advisory(None, {}, True, 0)

    def test_cli_snapshot_no_writes_and_no_policy(self):
        with patch("apps.compat.pressure.cgroup_snapshot", return_value=self.group()), \
                patch("apps.compat.pressure.read_host_memory", return_value=(8192, 4096)), \
                patch("apps.compat.pressure.read_text", return_value=("ok", PSI)), \
                contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(pressure.main(["--peak-mib", "100", "--reserve-mib", "50"]), 0)
            result = json.loads(out.getvalue())
        self.assertIsNone(result["budget"]["launch_allowed"])
        self.assertEqual(result["host_pressure"]["memory"]["data"]["some"]["avg10_pct"], 2.5)


if __name__ == "__main__":
    unittest.main()
