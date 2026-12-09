# SPDX-License-Identifier: MIT
import os
import threading
import time
import unittest
from unittest.mock import Mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_QUICK_BACKEND", "software")
from PySide6.QtCore import QObject
from PySide6.QtGui import QGuiApplication
from PySide6.QtQuickControls2 import QQuickStyle

from apps.compat.core import Plan
from apps.compat.gui import CompatHost, create_engine
from apps.compat.gui_model import ManagerModel


class GuiHostTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        QQuickStyle.setStyle("Basic")
        cls.app = QGuiApplication.instance() or QGuiApplication([])

    def setUp(self):
        self.store = Mock()
        self.prefixes = Mock()
        self.executor = Mock(return_value=4)
        self.app_id = "a" * 32
        self.store.list.return_value = {"apps": [{"id": self.app_id, "name": "Test", "engine": "appimage"}],
                                       "invalid_count": 0}
        self.store.plan.return_value = Plan("appimage", "launch", ("/test.AppImage",))
        self.prefixes.list.return_value = {"prefixes": [], "invalid_count": 0}
        self.model = ManagerModel(self.store, self.prefixes, discover=lambda: {"engines": {}, "future": {}},
                                  executor=self.executor)
        self.starter = Mock(return_value=True)
        self.host = CompatHost(model=self.model, starter=self.starter)
        self.addCleanup(self.host.shutdown)

    def until(self, condition):
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            self.app.processEvents()
            if condition():
                return
            time.sleep(0.005)
        self.fail("Qt completion did not arrive")

    def refresh(self):
        self.host.setActive(True)
        self.host.refresh()
        self.until(lambda: not self.host.busy)
        self.assertEqual(len(self.host.apps), 1)

    def wine_recipe_fixture(self):
        self.store.list.return_value["apps"][0]["engine"] = "wine"
        self.store.recipe.return_value = {"id": self.app_id, "revision": self.app_id,
            "recipe": {"graphics": "default", "debug": "default", "hud": "default", "dxvk_fps": 0}}
        self.refresh()

    def test_recipe_load_save_cancels_launch_approval(self):
        self.wine_recipe_fixture()
        self.store.plan.return_value = Plan("wine", "launch", ("/wine", "/test.exe"))
        self.host.prepareLaunch(self.app_id)
        self.until(lambda: not self.host.busy)
        self.assertTrue(self.host.approval)
        self.host.loadRecipe(self.app_id)
        self.until(lambda: not self.host.busy)
        self.assertFalse(self.host.approval)
        self.assertEqual(self.host.recipeEditor["revision"], self.app_id)
        revision = "b" * 32
        self.store.configure.return_value = {"id": self.app_id, "revision": revision, "changed": True,
            "recipe": {"graphics": "native-first", "debug": "quiet", "hud": "fps", "dxvk_fps": 40}}
        self.host.saveRecipe(self.app_id, "c" * 32, "native-first", "quiet", "fps", 40)
        self.store.configure.assert_not_called()
        self.host.saveRecipe(self.app_id, self.app_id, "native-first", "quiet", "fps", 40)
        self.until(lambda: not self.host.busy)
        self.store.configure.assert_called_once_with(self.app_id, self.app_id, self.store.configure.return_value["recipe"])
        self.assertEqual(self.host.recipeEditor["revision"], revision)
        self.starter.assert_not_called()
        self.executor.assert_not_called()

    def test_recipe_conflict_clears_editor_no_retry(self):
        from apps.compat.core import CompatError
        self.wine_recipe_fixture()
        self.host.loadRecipe(self.app_id)
        self.until(lambda: not self.host.busy)
        self.store.configure.side_effect = CompatError("레시피가 변경되었습니다.")
        self.host.saveRecipe(self.app_id, self.app_id, "default", "quiet", "fps", 60)
        self.until(lambda: not self.host.busy)
        self.assertFalse(self.host.recipeEditor)
        self.store.configure.assert_called_once()
        self.assertIn("변경", self.host.status)

    def test_clear_during_async_recipe_read_does_not_reopen(self):
        self.wine_recipe_fixture()
        gate = threading.Event()
        original = self.model.load_recipe
        def delayed(*args):
            gate.wait(2)
            return original(*args)
        self.model.load_recipe = delayed
        self.host.loadRecipe(self.app_id)
        try:
            self.host.clearRecipe()
        finally:
            gate.set()
        self.until(lambda: not self.host.busy)
        self.assertFalse(self.host.recipeEditor)

    def test_qml_recipe_controls_and_fps_save_guard(self):
        self.wine_recipe_fixture()
        engine, url = create_engine(self.host)
        warnings = []
        engine.warnings.connect(lambda errors: warnings.extend(e.toString() for e in errors))
        engine.load(url)
        self.assertTrue(engine.rootObjects())
        window = engine.rootObjects()[0]
        self.until(lambda: not self.host.busy)
        window.setProperty("page", 4)
        self.host.setActive(True)
        self.host.loadRecipe(self.app_id)
        self.until(lambda: not self.host.busy and bool(self.host.recipeEditor))
        fps = window.findChild(QObject, "compatRecipeFps")
        save = window.findChild(QObject, "compatRecipeSave")
        graphics = window.findChild(QObject, "compatRecipeGraphics")
        self.assertIsNotNone(fps)
        self.assertIsNotNone(save)
        self.assertIsNotNone(graphics)
        self.assertEqual(fps.property("text"), "0")
        self.assertFalse(save.property("enabled"))
        graphics.setProperty("currentIndex", 2)
        fps.setProperty("text", "14")
        self.app.processEvents()
        self.assertFalse(save.property("enabled"))
        fps.setProperty("text", "40")
        self.app.processEvents()
        self.assertTrue(save.property("enabled"))
        window.setProperty("page", 0)
        self.app.processEvents()
        self.assertFalse(self.host.recipeEditor)
        self.store.configure.assert_not_called()
        window.close()
        self.app.processEvents()
        self.assertEqual(warnings, [])

    def test_real_qml_load_and_initial_snapshot(self):
        engine, url = create_engine(self.host)
        warnings = []
        engine.warnings.connect(lambda errors: warnings.extend(e.toString() for e in errors))
        engine.load(url)
        self.assertTrue(engine.rootObjects())
        self.until(lambda: not self.host.busy and len(self.host.apps) == 1)
        self.assertFalse(self.host.approval)
        self.executor.assert_not_called()
        engine.rootObjects()[0].close()
        self.app.processEvents()
        self.assertEqual(warnings, [])

    def test_approval_canceled_on_inactive_during_prepare(self):
        self.refresh()
        gate = threading.Event()
        original = self.model.prepare
        def delayed(*args):
            gate.wait(2)
            return original(*args)
        self.model.prepare = delayed
        self.host.prepareLaunch(self.app_id)
        try:
            self.host.setActive(False)
        finally:
            gate.set()
        self.until(lambda: not self.host.busy)
        self.assertFalse(self.host.approval)
        self.executor.assert_not_called()

    def test_explicit_approval_dispatches_without_waiting_for_app(self):
        self.refresh()
        self.host.prepareLaunch(self.app_id)
        self.until(lambda: not self.host.busy)
        token = self.host.approval["token"]
        self.starter.assert_not_called()
        self.host.approveLaunch(token)
        self.until(lambda: not self.host.busy)
        self.starter.assert_called_once()
        argv = self.starter.call_args.args[0]
        self.assertEqual(argv[:3], ("-B", "-m", "apps.compat.gui_launch"))
        self.assertFalse(self.host.approval)
        self.assertIn("구동 여부", self.host.status)
        self.executor.assert_not_called()
        self.assertTrue(self.host.requestClose())

    def test_close_blocked_only_during_pending_validation(self):
        self.refresh()
        self.host.prepareLaunch(self.app_id)
        self.until(lambda: not self.host.busy)
        gate = threading.Event()
        original = self.model.detached_request
        def delayed(approval):
            gate.wait(2)
            return original(approval)
        self.model.detached_request = delayed
        self.host.approveLaunch(self.host.approval["token"])
        try:
            self.assertFalse(self.host.requestClose())
            self.starter.assert_not_called()
        finally:
            gate.set()
        self.until(lambda: not self.host.busy)
        self.starter.assert_called_once()
        self.assertTrue(self.host.requestClose())

    def test_failed_dispatch_reports_failure_not_execution(self):
        self.refresh()
        self.host.prepareLaunch(self.app_id)
        self.until(lambda: not self.host.busy)
        self.starter.return_value = False
        self.host.approveLaunch(self.host.approval["token"])
        self.until(lambda: not self.host.busy)
        self.assertIn("시작하지 못했습니다", self.host.status)
        self.executor.assert_not_called()

    def test_prefix_approval_dispatched_and_single_use(self):
        self.prefixes.list.return_value = {"prefixes": [{"name": "work", "state": "empty"}], "invalid_count": 0}
        self.prefixes.plan_init.return_value = Plan("wine", "initialize-prefix", ("/wineboot", "--init"))
        self.prefixes.initialize.return_value = {"returncode": 0, "state": "layout-present"}
        self.refresh()
        self.host.preparePrefix("work", "init", "")
        self.until(lambda: not self.host.busy)
        token = self.host.approval["token"]
        self.prefixes.initialize.assert_not_called()
        self.host.approvePrefix(token)
        self.until(lambda: not self.host.busy)
        self.prefixes.initialize.assert_called_once_with("work", expected_plan=self.prefixes.plan_init.return_value)
        self.host.approvePrefix(token)
        self.prefixes.initialize.assert_called_once()
        self.executor.assert_not_called()
        self.starter.assert_not_called()

    def test_prefix_create_committed_even_if_refresh_fails(self):
        self.refresh()
        self.store.list.side_effect = OSError("unavailable")
        self.prefixes.create.return_value = {"name": "new", "state": "empty"}
        self.host.createPrefix("new")
        self.until(lambda: not self.host.busy)
        self.prefixes.create.assert_called_once_with("new")
        self.assertIn("생성 완료", self.host.status)
        self.assertIn("목록 갱신 실패", self.host.status)
        self.prefixes.initialize.assert_not_called()

    def test_prefix_approval_wrong_slot_and_cancel(self):
        self.prefixes.list.return_value = {"prefixes": [{"name": "work", "state": "empty"}], "invalid_count": 0}
        self.prefixes.plan_init.return_value = Plan("wine", "initialize-prefix", ("/wineboot", "--init"))
        self.refresh()
        self.host.preparePrefix("work", "init", "")
        self.until(lambda: not self.host.busy)
        self.host.approveLaunch(self.host.approval["token"])
        self.assertFalse(self.host.approval)
        self.host.preparePrefix("work", "init", "")
        self.until(lambda: not self.host.busy)
        token = self.host.approval["token"]
        self.host.setActive(False)
        self.host.approvePrefix(token)
        self.prefixes.initialize.assert_not_called()
        self.executor.assert_not_called()
        self.starter.assert_not_called()

    def test_successful_registration_not_replayed_after_refresh_error(self):
        self.refresh()
        self.store.list.side_effect = OSError("unavailable")
        self.host.registerApp("Test", "appimage", "/test.AppImage", "")
        self.until(lambda: not self.host.busy)
        self.store.add.assert_called_once()
        self.assertIn("앱 등록 완료", self.host.status)
        self.executor.assert_not_called()


if __name__ == "__main__":
    unittest.main()
