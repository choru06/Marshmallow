# SPDX-License-Identifier: MIT
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from apps.compat.core import CompatError
from apps.compat.prefixes import PrefixManager


class PrefixApprovalTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        self.bin = self.base / "bin"
        self.bin.mkdir()
        for name in ("wine", "wineboot", "wineserver"):
            p = self.bin / name
            p.write_bytes(b"test")
            p.chmod(0o700)
        self.manager = PrefixManager(self.base / "prefixes", lookup=lambda name: str(self.bin / name))
        patcher = patch("apps.compat.prefixes.os.geteuid", return_value=1000)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.manager.create("work")

    def test_bind_preview_read_only_and_exact_match(self):
        plan = self.manager.plan_bind("work", str(self.bin))
        self.assertEqual(list((self.manager.root / "work").iterdir()), [])
        self.manager.bind("work", str(self.bin), expected_plan=plan)
        self.assertEqual(self.manager.engine("work")["bin_dir"], str(self.bin))

    def test_changed_bundle_rejected_before_marker(self):
        plan = self.manager.plan_bind("work", str(self.bin))
        (self.bin / "wine").write_bytes(b"new contents")
        with self.assertRaises(CompatError):
            self.manager.bind("work", str(self.bin), expected_plan=plan)
        self.assertEqual(list((self.manager.root / "work").iterdir()), [])

    def test_changed_prefix_rejected_before_marker(self):
        plan = self.manager.plan_bind("work", str(self.bin))
        (self.manager.root / "work").rename(self.manager.root / "old")
        self.manager.create("work")
        with self.assertRaises(CompatError):
            self.manager.bind("work", str(self.bin), expected_plan=plan)
        self.assertEqual(list((self.manager.root / "work").iterdir()), [])

    def test_init_plan_changed_by_binding_refused(self):
        plan = self.manager.plan_init("work")
        self.manager.bind("work", str(self.bin))
        with patch("apps.compat.prefixes.subprocess.run") as run:
            with self.assertRaises(CompatError):
                self.manager.initialize("work", expected_plan=plan)
            run.assert_not_called()

    def test_init_exact_plan_invokes_once(self):
        self.manager.bind("work", str(self.bin))
        plan = self.manager.plan_init("work")
        with patch("apps.compat.prefixes.subprocess.run") as run:
            run.return_value.returncode = 0
            self.manager.initialize("work", expected_plan=plan)
            run.assert_called_once()
            self.assertEqual(run.call_args.args[0], plan.argv)


if __name__ == "__main__":
    unittest.main()
