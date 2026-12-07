# SPDX-License-Identifier: MIT
import tempfile
from pathlib import Path
import unittest
from unittest.mock import Mock, patch

from apps.compat import center
from apps.compat.catalog import Catalog
from apps.compat.core import CompatError, guarded_plan
from apps.compat.prefixes import PrefixManager


class CenterTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.store = Catalog(self.root / "catalog")
        self.manager = PrefixManager(self.root / "prefixes")
        self.app = self.root / "test.AppImage"
        self.app.write_bytes(b"\x7fELF" + b"\0" * 4 + b"AI\x02")
        self.app.chmod(0o700)
        self.now = 0
        self.controller = center.Center(self.store, self.manager, clock=lambda: self.now)
        mock = patch("apps.compat.center.general_user")
        mock.start()
        self.addCleanup(mock.stop)

    def registered(self):
        return self.controller.register("Test", "appimage", str(self.app), "")

    def test_overview_is_read_only(self):
        result = self.controller.overview()
        self.assertEqual(result["apps"], [])
        self.assertEqual(result["prefixes"], [])
        self.assertFalse(self.store.root.exists())
        self.assertFalse(self.manager.root.exists())

    def test_register_and_prepare(self):
        app = self.registered()
        self.assertEqual(self.controller.overview()["apps"][0]["id"], app["id"])
        proposal = self.controller.prepare(app["id"])
        self.assertEqual(proposal["plan"]["argv"], [str(self.app)])
        self.assertEqual(proposal["plan"]["verification"], "not-tested")
        args = self.controller.confirm(proposal["token"])
        self.assertEqual(args[:4], ["-B", "-m", "apps.compat.center", "--launch"])
        self.assertEqual(args[4], app["id"])
        self.assertTrue(center.DIGEST.fullmatch(args[5]))
        with self.assertRaises(CompatError):
            self.controller.confirm(proposal["token"])

    def test_expired_and_cancelled_confirmation(self):
        app = self.registered()
        proposal = self.controller.prepare(app["id"])
        self.now += 60
        with self.assertRaises(CompatError):
            self.controller.confirm(proposal["token"])
        proposal = self.controller.prepare(app["id"])
        self.controller.cancel()
        with self.assertRaises(CompatError):
            self.controller.confirm(proposal["token"])

    def test_confirmation_expiry_during_revalidation(self):
        app = self.registered()
        proposal = self.controller.prepare(app["id"])
        original = self.store.plan
        def slow(app_id):
            self.now += 61
            return original(app_id)
        with patch.object(self.store, "plan", side_effect=slow):
            with self.assertRaises(CompatError):
                self.controller.confirm(proposal["token"])

    def test_refresh_and_new_selection_invalidate(self):
        app = self.registered()
        proposal = self.controller.prepare(app["id"])
        self.controller.overview()
        with self.assertRaises(CompatError):
            self.controller.confirm(proposal["token"])
        old = self.controller.prepare(app["id"])
        new = self.controller.prepare(app["id"])
        self.assertNotEqual(old["token"], new["token"])
        with self.assertRaises(CompatError):
            self.controller.confirm(old["token"])

    def test_file_replacement_refused_on_confirm(self):
        app = self.registered()
        proposal = self.controller.prepare(app["id"])
        self.app.write_bytes(self.app.read_bytes() + b"changed")
        with self.assertRaises(CompatError):
            self.controller.confirm(proposal["token"])

    def test_detached_child_revalidates_before_execution(self):
        app = self.registered()
        args = self.controller.confirm(self.controller.prepare(app["id"])["token"])
        executor = Mock(return_value=3)
        self.assertEqual(center.launch_checked(args[4], args[5], store=self.store, executor=executor), 3)
        executor.assert_called_once()
        self.store.remove(app["id"])
        executor.reset_mock()
        with self.assertRaises(CompatError):
            center.launch_checked(args[4], args[5], store=self.store, executor=executor)
        executor.assert_not_called()

    def test_invalid_digest_and_install_plan_refused(self):
        app = self.registered()
        executor = Mock()
        with self.assertRaises(CompatError):
            center.launch_checked(app["id"], "invalid", store=self.store, executor=executor)
        executor.assert_not_called()
        with self.assertRaises(CompatError):
            self.controller.register("Install", "apk", "test.apk", "")
        store = Mock()
        store.plan.return_value = guarded_plan("appimage", "install", (str(self.app),))
        with self.assertRaises(CompatError):
            center.prepare_plan(store, app["id"])

    def test_different_plan_same_registration_refused(self):
        app = self.registered()
        plan = self.store.plan(app["id"])
        from dataclasses import replace
        changed = replace(plan, environment=(("CUSTOM", "different"),))
        with patch.object(self.store, "plan", side_effect=[plan, changed]):
            proposal = self.controller.prepare(app["id"])
            with self.assertRaises(CompatError):
                self.controller.confirm(proposal["token"])

    def test_no_qt_needed_for_child(self):
        with patch("apps.compat.center.launch_checked", return_value=-15) as launch:
            self.assertEqual(center.main(["--launch", "a" * 32, "b" * 64]), 143)
            launch.assert_called_once_with("a" * 32, "b" * 64)


if __name__ == "__main__":
    unittest.main()
