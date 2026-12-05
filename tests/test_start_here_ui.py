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

    def report(self, recorded=False, touch_recorded=False, touch_running=False):
        return asdict(Report((Check("linux", "운영체제", "ready", "Linux"),
                              Check("plasma", "바탕화면", "ready", "Plasma 6"),
                              Check("source", "파일", "ready", "파일 준비"),
                              Check("paths", "위치", "ready", "사용자 폴더"),
                              Check("touch", "터치 셸", "optional", "선택 기능")),
                             True, False, True, recorded, touch_recorded, "/tmp/test-data", "/tmp/test-config",
                             touch_running))

    def status_in_view(self):
        self.app.processEvents()
        return not self.window.status.visibleRegion().isEmpty()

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
        # The cause is shown without another click, and nothing offers a recovery.
        self.assertTrue(self.window.details_toggle.isChecked())
        self.assertTrue(self.window.details.isVisible())
        self.assertEqual(self.window.details.toPlainText(), "conflict")
        self.assertTrue(self.window.recover_button.isHidden())

    def test_status_stays_in_view_when_it_changes(self):
        self.window.resize(360, 420)
        self.window.advanced_toggle.setChecked(True)  # A long page: the status is off screen at both ends.
        self.feed_result(self.report(), "check")
        bar = self.window.centralWidget().verticalScrollBar()
        for end in ("minimum", "maximum"):
            with self.subTest(scrolled_to=end):
                self.app.processEvents()  # Let the previous update's own scroll finish first.
                self.app.processEvents()
                bar.setValue(getattr(bar, end)())
                self.assertFalse(self.status_in_view())
                self.feed_result({"ok": False, "message": "파일을 확인하다 멈췄어요.", "output": "conflict\n" * 40},
                                 "theme-install", exit_code=1)
                self.assertTrue(self.status_in_view())

    def test_first_unrequested_check_leaves_the_page_at_the_top(self):
        window = setup_ui.WelcomeWindow(auto_check=False)
        self.addCleanup(window.close)
        window.follow_status = False  # What auto_check=True sets before its own first check.
        window.resize(360, 420)
        window.show()
        self.app.processEvents()
        bar = window.centralWidget().verticalScrollBar()
        self.window, original = window, self.window
        self.addCleanup(original.close)
        self.feed_result(self.report(), "check")
        self.assertEqual(bar.value(), bar.minimum())
        self.assertTrue(window.follow_status)

    def test_interrupted_run_offers_recovery_and_refreshes_afterwards(self):
        self.feed_result(self.report(), "check")
        message = "이전 작업이 끝나기 전에 멈춘 흔적이 있어요. ‘중단된 작업 복구하기’를 누르면 멈추기 전 상태로 되돌려요."
        self.feed_result({"ok": False, "message": message, "output": "중단된 작업이 있습니다.", "recoverable": True},
                         "theme-install", exit_code=1)
        self.assertIsNone(self.window.pending)
        self.assertEqual(self.window.recovery, "theme-recover")
        self.assertTrue(self.window.recover_button.isVisible() and self.window.recover_button.isEnabled())
        self.assertEqual(self.window.recover_button.text(), "중단된 작업 복구하기")
        self.assertEqual(self.window.status.text(), message)
        self.assertTrue(self.window.details.isVisible())
        # An unrelated result does not withdraw the offer.
        self.feed_result({"ok": True, "message": "확인했어요.", "output": ""}, "touch-install")
        self.assertTrue(self.window.recover_button.isVisible())
        started = []
        self.window._start = lambda arguments, action, apply=False: started.append((arguments, action, apply))
        self.window.recover_button.click()
        self.assertEqual(started, [(["--perform", "theme-recover", "--apply"], "theme-recover", True)])
        self.assertIn("되돌리고 있어요", self.window.status.text())
        # The recovery's own result ends the offer and reads the environment again.
        self.feed_result({"ok": True, "applied": True, "message": "중단된 작업을 복구했어요.", "output": "완료"},
                         "theme-recover", apply=True)
        self.assertIsNone(self.window.recovery)
        self.assertEqual(started[-1], (["--check"], "refresh", False))
        self.window._update_buttons()
        self.assertTrue(self.window.recover_button.isHidden())
        self.assertEqual(self.window.status.text(), "중단된 작업을 복구했어요.")

    def test_damaged_journal_is_explained_without_a_recover_button(self):
        self.feed_result(self.report(), "check")
        self.feed_result({"ok": False, "message": "기록이 손상돼 자동으로 복구할 수 없어요.", "recoverable": False,
                          "output": "recover --apply --discard-damaged-journal"}, "touch-install", exit_code=1)
        self.assertIsNone(self.window.recovery)
        self.assertTrue(self.window.recover_button.isHidden())
        self.assertTrue(self.window.details.isVisible())
        self.assertIn("--discard-damaged-journal", self.window.details.toPlainText())

    def test_running_touch_shell_is_announced_before_removal(self):
        self.window.advanced_toggle.setChecked(True)
        self.feed_result(self.report(touch_recorded=True), "check")
        self.assertTrue(self.window.touch_running_note.isHidden())
        self.feed_result(self.report(touch_recorded=True, touch_running=True), "check")
        self.assertTrue(self.window.touch_running_note.isVisible())
        self.assertEqual(self.window.touch_running_note.text(), "터치 셸이 실행 중이에요. 제거할 때 먼저 종료해요.")
        self.assertNotIn("닫았", self.window.removal_confirm.text())
        self.window.removal_confirm.setChecked(True)
        self.assertTrue(self.window.remove_touch_button.isEnabled())
        self.feed_result({"ok": True, "message": "제거할 파일을 확인했어요.", "output": "제거"}, "touch-remove")
        self.assertEqual(self.window.pending, "touch-remove")
        self.assertIn("터치 셸이 실행 중이에요. 제거할 때 먼저 종료해요.", self.window.status.text())
        self.feed_result({"ok": True, "message": "제거할 파일을 확인했어요.", "output": "제거"}, "theme-remove")
        self.assertNotIn("실행 중", self.window.status.text())

    def hold_worker(self, action, *, apply=False):
        self.window.current = (action, apply)
        self.window.busy = True
        self.window._update_buttons()
        self.window.worker.start(sys.executable, ["-c", "import time; time.sleep(30)"])
        self.assertTrue(self.window.worker.waitForStarted(5000))
        self.window.watchdog.start(20)
        deadline = time.monotonic() + 5
        while self.window.watchdog.isActive() and time.monotonic() < deadline:
            self.app.processEvents()
            time.sleep(0.01)
        self.assertFalse(self.window.watchdog.isActive())

    def test_slow_preview_names_the_other_window_and_can_be_cancelled(self):
        self.assertEqual(self.window.watchdog.interval(), 60_000)
        self.assertTrue(self.window.watchdog.isSingleShot())
        self.feed_result(self.report(), "check")
        self.hold_worker("theme-install")
        self.assertIn("다른 창", self.window.status.text())
        self.assertTrue(self.window.cancel_button.isVisible())
        self.window.cancel_button.click()
        self.wait_for_worker()
        self.assertIn("취소했어요", self.window.status.text())
        self.assertTrue(self.window.cancel_button.isHidden())
        self.assertIsNone(self.window.pending)
        self.assertFalse(self.window.details_toggle.isChecked())
        self.assertTrue(self.window.install_button.isEnabled())

    def test_slow_apply_is_explained_but_never_cancelled(self):
        self.feed_result(self.report(), "check")
        self.hold_worker("theme-install", apply=True)
        self.assertIn("다른 창", self.window.status.text())
        self.assertIn("닫지 말고", self.window.status.text())
        self.assertTrue(self.window.cancel_button.isHidden())
        self.window.cancel_preview()
        self.assertFalse(self.window.cancelling)
        self.assertEqual(self.window.worker.state(), QProcess.ProcessState.Running)
        self.window.worker.kill()
        self.wait_for_worker()

    def test_watchdog_covers_installer_runs_only(self):
        started = []
        self.window.worker.start = lambda program, arguments: started.append(arguments)
        self.window._start(["--check"], "check")
        self.assertFalse(self.window.watchdog.isActive())
        self.window.busy = False
        self.window._start(["--perform", "theme-install"], "theme-install")
        self.assertTrue(self.window.watchdog.isActive())
        self.assertEqual(len(started), 2)
        self.window.busy, self.window.current = False, None
        self.window._settle()
        self.assertFalse(self.window.watchdog.isActive())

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
