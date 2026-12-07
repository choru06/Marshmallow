# SPDX-License-Identifier: MIT
from dataclasses import replace
import unittest
from unittest.mock import Mock

from apps.compat.core import CompatError, Plan
from apps.compat.gui_model import ManagerModel, display_name


class GuiModelTests(unittest.TestCase):
    def setUp(self):
        self.store = Mock()
        self.prefixes = Mock()
        self.executor = Mock(return_value=7)
        self.now = 10
        self.app_id = "a" * 32
        self.row = {"id": self.app_id, "name": "내 앱", "engine": "wine"}
        self.store.list.return_value = {"apps": [self.row], "invalid_count": 1}
        self.prefixes.list.return_value = {"prefixes": [{"name": "test", "state": "empty"}], "invalid_count": 0}
        self.plan = Plan("wine", "launch", ("/wine", "/app.exe"))
        self.store.plan.return_value = self.plan
        self.discovery = Mock(return_value={"engines": {"wine": {"status": "command-found"}},
                                           "future": {"qemu": {"status": "command-found", "adapter": "not-implemented"}}})
        self.model = ManagerModel(self.store, self.prefixes, discover=self.discovery,
                                  executor=self.executor, clock=lambda: self.now)

    def prepare(self):
        return self.model.prepare(self.app_id, "내 앱", "wine")

    def test_read_only_snapshot(self):
        result = self.model.snapshot()
        self.assertEqual(result["apps"][0]["display_name"], "내 앱")
        self.assertEqual(result["invalid_apps"], 1)
        self.assertFalse(result["engines"][1]["implemented"])
        self.store.add.assert_not_called()
        self.store.plan.assert_not_called()
        self.executor.assert_not_called()

    def test_preview_no_execution_and_single_use(self):
        candidate = self.prepare()
        self.executor.assert_not_called()
        self.model.install(candidate)
        approved = self.model.consume(candidate.token)
        self.assertEqual(self.model.run(approved), 7)
        self.executor.assert_called_once_with(self.plan)
        with self.assertRaises(CompatError):
            self.model.consume(candidate.token)

    def test_wrong_token_consumes_and_cancellation(self):
        candidate = self.prepare()
        self.model.install(candidate)
        with self.assertRaises(CompatError):
            self.model.consume("wrong")
        with self.assertRaises(CompatError):
            self.model.consume(candidate.token)
        self.model.install(candidate)
        self.model.cancel()
        with self.assertRaises(CompatError):
            self.model.consume(candidate.token)

    def test_expired_candidate_and_expired_execution(self):
        candidate = self.prepare()
        self.model.install(candidate)
        self.now += 60
        with self.assertRaises(CompatError):
            self.model.consume(candidate.token)
        with self.assertRaises(CompatError):
            self.model.run(candidate)
        self.executor.assert_not_called()

    def test_changed_plan_never_reapproved(self):
        candidate = self.prepare()
        self.model.install(candidate)
        approved = self.model.consume(candidate.token)
        self.store.plan.return_value = replace(self.plan, environment=(("DXVK_HUD", "fps"),))
        with self.assertRaises(CompatError):
            self.model.run(approved)
        self.executor.assert_not_called()

    def test_changed_catalog_row_rejected(self):
        with self.assertRaises(CompatError):
            self.model.prepare(self.app_id, "다른 이름", "wine")
        self.store.plan.assert_not_called()

    def test_install_operation_rejected(self):
        self.store.plan.return_value = replace(self.plan, operation="install")
        with self.assertRaises(CompatError):
            self.prepare()
        self.executor.assert_not_called()

    def test_registration_not_execution(self):
        self.model.register("App", "appimage", "/app.AppImage", "")
        self.store.add.assert_called_once_with("App", "appimage", "/app.AppImage", None)
        self.executor.assert_not_called()

    def test_prefix_approval_only_executes_after_consume(self):
        plan = replace(self.plan, operation="initialize-prefix")
        self.prefixes.plan_init.return_value = plan
        candidate = self.model.prepare_prefix("test", "init")
        self.prefixes.initialize.assert_not_called()
        self.model.install(candidate)
        approved = self.model.consume(candidate.token)
        self.model.run_prefix(approved)
        self.prefixes.initialize.assert_called_once_with("test", expected_plan=plan)
        self.executor.assert_not_called()
        with self.assertRaises(CompatError):
            self.model.consume(candidate.token)

    def test_bind_preview_and_expiry(self):
        plan = ("/prefix", (1,), "/bin", (("/bin/wine", False, (2,)),))
        self.prefixes.plan_bind.return_value = plan
        candidate = self.model.prepare_prefix("test", "bind", "/bin")
        self.assertEqual(candidate.public()["kind"], "bind")
        self.prefixes.bind.assert_not_called()
        self.now += 60
        with self.assertRaises(CompatError):
            self.model.run_prefix(candidate)
        self.prefixes.bind.assert_not_called()

    def test_bind_consumed_exact_snapshot(self):
        plan = ("/prefix", (1,), "/canonical-bin", (("/canonical-bin/wine", False, (2,)),))
        self.prefixes.plan_bind.return_value = plan
        candidate = self.model.prepare_prefix("test", "bind", "/input-bin")
        self.model.install(candidate)
        self.model.run_prefix(self.model.consume(candidate.token))
        self.prefixes.bind.assert_called_once_with("test", "/canonical-bin", expected_plan=plan)
        self.prefixes.initialize.assert_not_called()

    def test_approval_types_not_interchangeable(self):
        self.prefixes.plan_init.return_value = self.plan
        prefix = self.model.prepare_prefix("test", "init")
        with self.assertRaises(CompatError):
            self.model.run(prefix)
        with self.assertRaises(CompatError):
            self.model.run_prefix(self.prepare())
        self.executor.assert_not_called()
        self.prefixes.initialize.assert_not_called()

    def test_create_only(self):
        self.model.create_prefix("new")
        self.prefixes.create.assert_called_once_with("new")
        self.prefixes.initialize.assert_not_called()
        self.prefixes.bind.assert_not_called()

    def test_control_characters_visible(self):
        self.assertEqual(display_name("앱\u202etest"), "앱\\u202etest")
        self.assertIn("\\u", self.prepare().public()["plan"])


if __name__ == "__main__":
    unittest.main()
