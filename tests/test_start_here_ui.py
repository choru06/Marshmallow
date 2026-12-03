#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Offscreen checks for the real optional Qt Widgets welcome window."""

from dataclasses import asdict
import json
import os
from pathlib import Path
import sys
import time
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

try:
    from PySide6.QtCore import QProcess
    from PySide6.QtWidgets import QApplication, QPushButton
    import setup_ui
    from start_here import Check, Report
except ImportError:
    setup_ui = None


@unittest.skipIf(setup_ui is None, "PySide6 is not installed")
class StartHereUiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        cls.app.setStyleSheet(setup_ui.STYLE)

    def setUp(self):
        self.window = setup_ui.WelcomeWindow(auto_check=False)
        self.window.show()
        self.app.processEvents()
        self.addCleanup(self.window.close)

    def wait_for_worker(self):
        deadline = time.monotonic() + 5
        while self.window.busy and time.monotonic() < deadline:
            self.app.processEvents()
            time.sleep(0.01)
        self.app.processEvents()
        self.assertFalse(self.window.busy)

    def feed_result(self, payload, action, *, apply=False, exit_code=0):
        self.window.current = (action, apply)
        self.window.busy = True
        code = "import sys; print(" + repr(json.dumps(payload, ensure_ascii=False)) + f"); sys.exit({exit_code})"
        self.window.worker.start(sys.executable, ["-c", code])
        self.wait_for_worker()

    def report(self, recorded=False, touch_recorded=False):
        return asdict(Report((Check("linux", "운영체제", "ready", "Linux"),
                              Check("plasma", "바탕화면", "ready", "Plasma 6"),
                              Check("source", "파일", "ready", "파일 준비"),
                              Check("paths", "위치", "ready", "사용자 폴더"),
                              Check("touch", "터치 셸", "optional", "선택 기능")),
                             True, False, True, recorded, touch_recorded, "/tmp/test-data", "/tmp/test-config"))

    def test_primary_flow_and_optional_choices(self):
        self.assertFalse(self.window.autostart.isChecked())
        self.assertFalse(self.window.advanced.isVisible())
        self.assertFalse(self.window.install_button.isEnabled())
        self.feed_result(self.report(), "check")
        self.assertTrue(self.window.install_button.isEnabled())
        self.assertFalse(self.window.remove_theme_button.isEnabled())
        self.assertIn("2번", self.window.status.text())

    def test_failed_preview_does_not_arm_apply(self):
        self.feed_result(self.report(), "check")
        self.feed_result({"ok": False, "message": "파일을 확인하다 멈췄어요.", "output": "conflict"},
                         "theme-install", exit_code=1)
        self.assertIsNone(self.window.pending)
        self.assertEqual(self.window.install_button.text(), "추가할 파일 확인")
        self.assertIn("멈췄어요", self.window.status.text())

    def test_refreshed_receipt_changes_buttons_and_keeps_action_result(self):
        self.window._post_action = ("파일 준비를 마쳤어요.", "실제 설치 결과")
        self.feed_result(self.report(recorded=True), "refresh")
        self.assertTrue(self.window.report["theme_recorded"])
        self.assertEqual(self.window.status.text(), "파일 준비를 마쳤어요.")
        self.assertEqual(self.window.details.toPlainText(), "실제 설치 결과")
        self.assertFalse(self.window.remove_theme_button.isEnabled())
        self.window.removal_confirm.setChecked(True)
        self.assertTrue(self.window.remove_theme_button.isEnabled())

    def test_touch_update_appears_only_when_installed_and_arms_only_with_changes(self):
        self.feed_result(self.report(), "check")
        self.assertTrue(self.window.update_card.isHidden())
        self.feed_result(self.report(touch_recorded=True), "check")
        self.assertFalse(self.window.update_card.isHidden())
        self.assertEqual(self.window.update_button.text(), "업데이트 확인")
        self.feed_result({"ok": True, "message": "바꿀 것이 없어요.", "output": "", "pending": False}, "touch-update")
        self.assertIsNone(self.window.pending)
        self.assertEqual(self.window.update_state.text(), "바꿀 것이 없어요.")
        self.assertFalse(self.window.details_toggle.isChecked())
        self.feed_result({"ok": True, "message": "업데이트할 내용을 확인했어요.", "output": "갱신", "pending": True},
                         "touch-update")
        self.assertEqual(self.window.pending, "touch-update")
        self.assertEqual(self.window.update_button.text(), "업데이트 적용하고 다시 시작")
        self.assertTrue(self.window.details_toggle.isChecked())

    def test_narrow_layout_keeps_primary_controls_accessible(self):
        self.window.resize(360, 480)
        self.feed_result(self.report(), "check")
        self.app.processEvents()
        scroll = self.window.centralWidget()
        self.assertEqual(scroll.horizontalScrollBar().maximum(), 0)
        for control in self.window.findChildren(QPushButton):
            if control.isVisible():
                self.assertGreaterEqual(control.height(), 48)
        self.assertGreater(scroll.verticalScrollBar().maximum(), 0)


if __name__ == "__main__":
    unittest.main()
