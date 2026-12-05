# SPDX-License-Identifier: MIT
"""Optional PySide6 UI.  Installation stays in the existing installer processes."""

from __future__ import annotations

import json
from pathlib import Path
import sys

from PySide6.QtCore import QProcess, QTimer, Qt
from PySide6.QtGui import QCloseEvent, QFont, QFontDatabase
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QFrame, QHBoxLayout, QLabel, QMainWindow,
    QMessageBox, QPlainTextEdit, QPushButton, QScrollArea, QSizePolicy,
    QToolButton, QVBoxLayout, QWidget,
)

from start_here import ROOT, TOUCH_VERSION, recovery_action, settings_command

STYLE = """
QWidget { color: #493239; font-size: 15px; }
QMainWindow, QScrollArea, QWidget#page { background: #FAEDF0; }
QScrollArea { border: none; }
QFrame#card { background: #FFF8F8; border: 1px solid #E8CDD3; border-radius: 18px; }
QLabel { background: transparent; border: none; }
QLabel#title { font-size: 30px; font-weight: 700; }
QLabel#brand { color: #934358; font-size: 13px; font-weight: 700; letter-spacing: 2px; }
QLabel#heading { font-size: 20px; font-weight: 700; }
QLabel#muted { color: #7B5D66; }
QLabel#status { background: #FFF8F8; border: 1px solid #E8CDD3; border-radius: 12px; padding: 14px; }
QPushButton { background: #FFF8F8; color: #7C3145; border: 1px solid #B87989; border-radius: 12px; padding: 10px 18px; min-height: 26px; font-weight: 600; }
QPushButton:hover { background: #F5D1D8; }
QPushButton:pressed { background: #EAC0CA; }
QPushButton:focus, QToolButton:focus, QCheckBox:focus { border: 2px solid #934358; }
QPushButton#primary { background: #934358; color: #FFF8F8; border: 2px solid #934358; }
QPushButton#primary:hover { background: #7C3145; }
QPushButton:disabled { background: #F5EAED; color: #8B6C75; border-color: #D5BDC4; }
QPushButton#primary:disabled { background: #F5EAED; color: #8B6C75; border: 1px solid #D5BDC4; }
QToolButton { background: transparent; border: 1px solid transparent; color: #7C3145; padding: 12px 0; text-align: left; min-height: 24px; }
QCheckBox { spacing: 10px; min-height: 46px; border: 1px solid transparent; }
QCheckBox::indicator { width: 24px; height: 24px; }
QPlainTextEdit { background: #FFF8F8; border: 1px solid #D5BDC4; border-radius: 10px; padding: 10px; font-size: 13px; }
QScrollBar:vertical { background: #FAEDF0; width: 14px; margin: 4px 0; }
QScrollBar::handle:vertical { background: #DDB7C1; min-height: 32px; border-radius: 6px; margin: 1px; }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical { background: transparent; }
"""

UPDATE_HINT = "새로 받은 배포 폴더에서 열면 설치된 터치 셸을 새 파일로 갱신할 수 있어요. 확인만으로는 아무것도 바뀌지 않아요."
TOUCH_RUNNING_NOTE = "터치 셸이 실행 중이에요. 제거할 때 먼저 종료해요."
# The installers wait for a lock that another setup window or terminal may hold.
WATCHDOG_MS = 60_000


def label(text: str, name: str = "", *, wrap: bool = True) -> QLabel:
    item = QLabel(text)
    item.setTextFormat(Qt.TextFormat.PlainText)
    item.setWordWrap(wrap)
    item.setObjectName(name)
    item.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
    return item


def button(text: str, callback, *, primary: bool = False) -> QPushButton:
    item = QPushButton(text)
    item.setMinimumHeight(48)
    if primary:
        item.setObjectName("primary")
    item.clicked.connect(callback)
    return item


class WelcomeWindow(QMainWindow):
    def __init__(self, *, auto_check: bool = True):
        super().__init__()
        self.setWindowTitle("마시멜로 시작하기")
        self.resize(780, 840)
        self.setMinimumSize(360, 360)
        self.report: dict = {}
        self.pending: str | None = None
        self.current: tuple[str, bool] | None = None
        self.busy = False
        self.close_after_trial = False
        self.trial_stopping = False
        self.update_note = UPDATE_HINT
        self.recovery: str | None = None  # The recover action an interrupted run asked for.
        self.cancelling = False
        self.follow_status = True
        self.worker = QProcess(self)
        self.worker.setProcessChannelMode(QProcess.ProcessChannelMode.MergedChannels)
        self.worker.finished.connect(self._finished)
        self.worker.errorOccurred.connect(self._process_error)
        self.trial = QProcess(self)
        self.trial.setProcessChannelMode(QProcess.ProcessChannelMode.MergedChannels)
        self.trial.finished.connect(self._trial_finished)
        self.trial.errorOccurred.connect(self._trial_error)
        self.watchdog = QTimer(self)
        self.watchdog.setSingleShot(True)
        self.watchdog.setInterval(WATCHDOG_MS)
        self.watchdog.timeout.connect(self._slow)
        # Shown text and an opened details panel change the page height on the next
        # layout pass, so the status is brought into view once more after it.
        self.reveal = QTimer(self)
        self.reveal.setSingleShot(True)
        self.reveal.setInterval(0)
        self.reveal.timeout.connect(self._reveal_status)

        scroll = self.scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        self.setCentralWidget(scroll)
        page = QWidget()
        page.setObjectName("page")
        scroll.setWidget(page)
        layout = QVBoxLayout(page)
        layout.setContentsMargins(24, 24, 24, 24)
        layout.setSpacing(16)
        layout.addWidget(label("MARSHMALLOW / 마시멜로", "brand"))
        layout.addWidget(label("포근한 바탕화면을\n함께 준비해요.", "title"))
        layout.addWidget(label("세 단계로 시작해 보세요. 모르는 선택지는 그대로 두셔도 괜찮아요.", "muted"))

        check_card, check_layout = self._card("1. 환경 확인")
        self.check_text = label("지금 사용하는 컴퓨터와 테마 파일을 확인하고 있어요.")
        check_layout.addWidget(self.check_text)
        self.check_button = button("다시 확인하기", self.check)
        check_layout.addWidget(self.check_button)
        layout.addWidget(check_card)

        install_card, install_layout = self._card("2. 테마 추가")
        install_layout.addWidget(label("딸기우유·크림·라벤더·민트와 밤 테마를 준비해요. 파일을 추가한 다음 원하는 모양을 고를 수 있어요."))
        self.install_state = label("현재 사용자 계정에만 추가해요.", "muted")
        install_layout.addWidget(self.install_state)
        self.install_button = button("추가할 파일 확인", lambda: self.prepare("theme-install"), primary=True)
        install_layout.addWidget(self.install_button)
        layout.addWidget(install_card)

        choose_card, choose_layout = self._card("3. 모양 선택")
        choose_layout.addWidget(label("테마 선택 화면에서 ‘마시멜로 · 딸기우유’처럼 마음에 드는 이름을 고르고 적용해 주세요."))
        choose_layout.addWidget(label("처음에는 색상·아이콘·창 장식부터 적용하고, 바탕화면 배치 변경은 선택하지 마세요. 패널 배치는 나중에 고를 수 있어요.", "muted"))
        self.choose_button = button("테마 선택 화면 열기", self.open_settings)
        choose_layout.addWidget(self.choose_button)
        layout.addWidget(choose_card)

        self.status = label("환경을 확인하면 다음 버튼이 준비돼요.", "status")
        self.status.setAccessibleName("진행 안내")
        layout.addWidget(self.status)
        self.recover_button = button("중단된 작업 복구하기", self.recover, primary=True)
        self.recover_button.setVisible(False)
        layout.addWidget(self.recover_button)
        self.cancel_button = button("확인 취소하기", self.cancel_preview)
        self.cancel_button.setVisible(False)
        layout.addWidget(self.cancel_button)

        self.advanced_toggle = QToolButton()
        self.advanced_toggle.setText("도움말과 선택 기능 보기")
        self.advanced_toggle.setCheckable(True)
        self.advanced_toggle.setMinimumHeight(48)
        self.advanced_toggle.toggled.connect(self._toggle_advanced)
        layout.addWidget(self.advanced_toggle)
        self.advanced = QWidget()
        self.advanced.setVisible(False)
        advanced_layout = QVBoxLayout(self.advanced)
        advanced_layout.setContentsMargins(0, 0, 0, 0)
        advanced_layout.setSpacing(16)

        touch_card, touch_layout = self._card("터치 셸 · 선택 기능")
        touch_layout.addWidget(label("둥근 독과 앱 보관함, 테마 공방을 더해요. 기본 테마와 별도로 설치하며, 먼저 시험해 볼 수 있어요."))
        self.touch_detail = label("환경 확인을 기다리고 있어요.", "muted")
        touch_layout.addWidget(self.touch_detail)
        self.autostart = QCheckBox("로그인할 때 터치 셸 시작하기")
        self.desktop_font = QCheckBox("둥근 글꼴을 내 글꼴 목록에 추가하기")
        self.gtk3 = QCheckBox("GTK 3 앱용 테마도 추가하기")
        for option in (self.autostart, self.desktop_font, self.gtk3):
            option.setChecked(False)
            option.toggled.connect(self._options_changed)
            touch_layout.addWidget(option)
        self.touch_button = button("터치 셸 파일 확인", lambda: self.prepare("touch-install"))
        self.trial_button = button("터치 셸 시험 실행", self.toggle_trial)
        touch_layout.addWidget(self.touch_button)
        touch_layout.addWidget(self.trial_button)
        touch_layout.addWidget(label("시험 실행에서는 기존 패널이 함께 보일 수 있어요. 시작 도구에서 ‘시험 실행 끝내기’를 누르면 이번에 연 셸만 종료해요.", "muted"))
        advanced_layout.addWidget(touch_card)

        self.update_card, update_layout = self._card("터치 셸 업데이트 확인 및 적용")
        self.update_state = label(UPDATE_HINT, "muted")
        update_layout.addWidget(self.update_state)
        self.update_button = button("업데이트 확인", lambda: self.prepare("touch-update"))
        update_layout.addWidget(self.update_button)
        self.update_card.setVisible(False)
        advanced_layout.addWidget(self.update_card)

        remove_card, remove_layout = self._card("원래 화면으로 돌아가기")
        remove_layout.addWidget(label("먼저 테마 선택 화면에서 다른 전역 테마와 배경을 골라 주세요. 실행 중인 터치 셸은 제거할 때 함께 종료해요. 파일 제거만으로 화면이 자동 복원되지는 않아요."))
        self.restore_button = button("다른 테마 선택하기", self.open_settings)
        remove_layout.addWidget(self.restore_button)
        remove_layout.addWidget(label("직접 추가한 마시멜로 패널은 바탕화면 편집 모드에서 지울 수 있어요. 제거 도구는 설치 후 사용자가 바꾼 파일을 발견하면 멈추고 위치를 알려 드려요.", "muted"))
        self.removal_confirm = QCheckBox("다른 테마와 배경을 골랐어요")
        self.removal_confirm.toggled.connect(self._update_buttons)
        remove_layout.addWidget(self.removal_confirm)
        self.remove_theme_button = button("테마 제거 항목 확인", lambda: self.prepare("theme-remove"))
        self.remove_touch_button = button("터치 셸 제거 항목 확인", lambda: self.prepare("touch-remove"))
        remove_layout.addWidget(self.remove_theme_button)
        remove_layout.addWidget(self.remove_touch_button)
        self.touch_running_note = label(TOUCH_RUNNING_NOTE, "muted")
        self.touch_running_note.setVisible(False)
        remove_layout.addWidget(self.touch_running_note)
        advanced_layout.addWidget(remove_card)
        layout.addWidget(self.advanced)

        self.details_toggle = QToolButton()
        self.details_toggle.setText("자세한 작업 내용 보기")
        self.details_toggle.setCheckable(True)
        self.details_toggle.setMinimumHeight(48)
        self.details = QPlainTextEdit()
        self.details.setReadOnly(True)
        self.details.setAccessibleName("자세한 작업 내용")
        self.details.setMinimumHeight(180)
        self.details.setVisible(False)
        self.details_toggle.toggled.connect(self.details.setVisible)
        layout.addWidget(self.details_toggle)
        layout.addWidget(self.details)
        layout.addWidget(label("마시멜로는 아직 개발 중이에요. 이 화면은 준비와 설치를 돕고, 실제 터치·회전·여러 화면의 동작은 기기에서 확인해야 해요.", "muted"))
        layout.addStretch()
        self._update_buttons()
        if auto_check:
            # Nobody asked for the first check: keep the top of the page in view until it ends.
            self.follow_status = False
            QTimer.singleShot(0, self.check)

    def _card(self, title: str) -> tuple[QFrame, QVBoxLayout]:
        frame = QFrame()
        frame.setObjectName("card")
        layout = QVBoxLayout(frame)
        layout.setContentsMargins(20, 18, 20, 20)
        layout.setSpacing(12)
        layout.addWidget(label(title, "heading"))
        return frame, layout

    def _toggle_advanced(self, show: bool) -> None:
        self.advanced.setVisible(show)
        self.advanced_toggle.setText("도움말과 선택 기능 접기" if show else "도움말과 선택 기능 보기")

    def _say(self, text: str) -> None:
        self.status.setText(text)
        if self.follow_status:
            self._reveal_status()
            self.reveal.start()

    def _reveal_status(self) -> None:
        self.scroll.ensureWidgetVisible(self.status)

    def _show_failure(self, details: str) -> None:
        """A failure's cause is in the details: open them without being asked."""
        self.details.setPlainText(details)
        self.details_toggle.setChecked(True)

    def _options_changed(self) -> None:
        if self.pending == "touch-install":
            self.pending = None
        self._update_buttons()

    def _update_buttons(self) -> None:
        free = not self.busy
        theme_ready = bool(self.report.get("theme_ready"))
        touch_ready = bool(self.report.get("touch_ready"))
        recorded = bool(self.report.get("theme_recorded"))
        touch_recorded = bool(self.report.get("touch_recorded"))
        running = self.trial.state() != QProcess.ProcessState.NotRunning
        self.check_button.setEnabled(free)
        self.install_button.setEnabled(free and theme_ready)
        self.install_button.setText("테마 파일 추가하기" if self.pending == "theme-install" else
                                    "설치된 파일 다시 확인" if recorded else "추가할 파일 확인")
        self.choose_button.setEnabled(free and recorded and settings_command() is not None)
        self.restore_button.setEnabled(free and settings_command() is not None)
        self.touch_button.setEnabled(free and touch_ready)
        self.touch_button.setText("터치 셸 추가하기" if self.pending == "touch-install" else "터치 셸 파일 확인")
        self.trial_button.setEnabled(free and (running or (touch_ready and touch_recorded)))
        self.trial_button.setText("시험 실행 끝내기" if running else "터치 셸 시험 실행")
        for option in (self.autostart, self.desktop_font, self.gtk3):
            option.setEnabled(free and touch_ready)
        allow_remove = free and self.removal_confirm.isChecked() and not running
        self.removal_confirm.setEnabled(free and not running)
        self.remove_theme_button.setEnabled(allow_remove and recorded)
        self.remove_touch_button.setEnabled(allow_remove and touch_recorded)
        self.remove_theme_button.setText("테마 파일 제거하기" if self.pending == "theme-remove" else "테마 제거 항목 확인")
        self.remove_touch_button.setText("터치 셸 제거하기" if self.pending == "touch-remove" else "터치 셸 제거 항목 확인")
        self.touch_running_note.setVisible(touch_recorded and self._touch_running())
        # Recovery moves the installed shell's files back, so a trial run is closed first.
        self.recover_button.setVisible(self.recovery is not None)
        self.recover_button.setEnabled(free and not (running and self.recovery == "touch-recover"))
        # Only an installed shell has something to update. A restart would end a
        # trial run behind this window's back, so the trial is closed first.
        self.update_card.setVisible(touch_recorded)
        self.update_button.setEnabled(free and touch_recorded and not running)
        self.update_button.setText("업데이트 적용하고 다시 시작" if self.pending == "touch-update" else "업데이트 확인")
        self.update_state.setText("시험 실행을 끝낸 뒤 업데이트할 수 있어요." if running else
                                  "아래 ‘자세한 작업 내용’에서 바뀔 파일을 확인해 주세요. 적용하면 실행 중이던 터치 셸은 다시 시작돼요."
                                  if self.pending == "touch-update" else self.update_note)

    def _start(self, arguments: list[str], action: str, apply: bool = False) -> None:
        if self.busy:
            return
        self.current = (action, apply)
        self.busy = True
        self._update_buttons()
        if action not in ("check", "refresh"):
            self.watchdog.start()
        self.worker.setWorkingDirectory(str(ROOT))
        self.worker.start(sys.executable, ["-B", str(ROOT / "start_here.py"), *arguments, "--json"])

    def _settle(self) -> None:
        self.watchdog.stop()
        self.cancel_button.setVisible(False)
        self.cancel_button.setEnabled(True)

    def _touch_running(self) -> bool:
        return bool(self.report.get("touch_running"))

    def _slow(self) -> None:
        if not self.busy or not self.current or self.cancelling:
            return
        note = ("1분이 지나도 끝나지 않았어요. 마시멜로 시작 화면이나 설치 도구가 다른 창에도 열려 있으면 "
                "그쪽 작업이 끝날 때까지 기다리게 돼요. 다른 창을 확인해 주세요.")
        if self.current[1]:
            note += "\n파일을 바꾸는 중일 수 있어요. 이 창을 닫지 말고 조금 더 기다려 주세요."
        else:
            # A dry run only reads, so it is safe to stop waiting for it.
            note += "\n기다리지 않으려면 ‘확인 취소하기’를 눌러 주세요. 아직 바뀐 것은 없어요."
            self.cancel_button.setVisible(True)
        self._say(note)

    def cancel_preview(self) -> None:
        if (not self.busy or not self.current or self.current[1] or self.cancelling
                or self.worker.state() == QProcess.ProcessState.NotRunning):
            return
        self.cancelling = True
        self.cancel_button.setEnabled(False)
        self._say("확인을 취소하고 있어요…")
        self.worker.terminate()
        QTimer.singleShot(3000, self._force_cancel)

    def _force_cancel(self) -> None:
        if self.cancelling and self.worker.state() != QProcess.ProcessState.NotRunning:
            self.worker.kill()

    def check(self) -> None:
        self.pending = None
        self.update_note = UPDATE_HINT
        self._say("컴퓨터와 테마 파일을 확인하고 있어요…")
        self._start(["--check"], "check")

    def recover(self) -> None:
        if self.busy or not self.recovery:
            return
        self.pending = None
        self._say("중단된 작업을 멈추기 전 상태로 되돌리고 있어요. 잠시만 기다려 주세요…")
        self._start(["--perform", self.recovery, "--apply"], self.recovery, True)

    def prepare(self, action: str) -> None:
        if self.busy:
            return
        apply = self.pending == action
        if action.endswith("-remove") and not self.removal_confirm.isChecked():
            self._say("먼저 다른 테마와 배경을 골랐는지 확인해 주세요.")
            return
        args = ["--perform", action]
        if action == "touch-install":
            for enabled, flag in ((self.autostart.isChecked(), "--autostart"),
                                  (self.desktop_font.isChecked(), "--desktop-font"),
                                  (self.gtk3.isChecked(), "--gtk3")):
                if enabled:
                    args.append(flag)
        if apply:
            args.append("--apply")
            if action.endswith("-remove"):
                args.append("--confirm-removal")
        working = ("터치 셸을 업데이트하고 있어요. 잠시만 기다려 주세요…" if action == "touch-update"
                   else "파일을 추가하거나 제거하고 있어요. 잠시만 기다려 주세요…")
        self._say(working if apply else "바뀔 파일을 확인하고 있어요…")
        self._start(args, action, apply)

    def _process_error(self, error) -> None:
        if error == QProcess.ProcessError.FailedToStart:
            self.follow_status = True
            self.current = None
            self.busy = False
            self.pending = None
            self.cancelling = False
            self._settle()
            self._say("확인 도구를 열지 못했어요. 압축을 푼 폴더와 Python을 확인해 주세요.")
            self._show_failure(self.worker.errorString())
            self._update_buttons()

    def _finished(self, exit_code: int, exit_status) -> None:
        try:
            self._handle_result(exit_code)
        finally:
            # Only the first, unrequested check leaves the page where it was.
            self.follow_status = True

    def _handle_result(self, exit_code: int) -> None:
        current = self.current
        self.current = None
        self.busy = False
        self._settle()
        raw = bytes(self.worker.readAllStandardOutput()).decode("utf-8", "replace")
        if self.cancelling:
            self.cancelling = False
            self.pending = None
            self._say("확인을 취소했어요. 컴퓨터의 파일은 바뀌지 않았어요.")
            self._update_buttons()
            return
        try:
            result = json.loads(raw)
        except (ValueError, TypeError):
            self.pending = None
            self._say("작업 결과를 읽지 못했어요. 아래 자세한 작업 내용을 확인해 주세요.")
            self._show_failure(raw or self.worker.errorString())
            self._update_buttons()
            return
        if not current:
            self._update_buttons()
            return
        action, applied = current
        if action in ("check", "refresh"):
            self.report = result
            core = [check for check in result["checks"] if check["key"] in ("linux", "plasma", "source", "paths")]
            self.check_text.setText("\n".join(("✓ " if check["state"] == "ready" else "• ") + check["detail"] for check in core))
            self.touch_detail.setText(next(check["detail"] for check in result["checks"] if check["key"] == "touch"))
            self.install_state.setText("설치 기록이 있어요. 바뀐 파일이 있는지 다시 확인할 수 있어요." if result["theme_recorded"]
                                       else "현재 사용자 계정에만 추가해요.")
            if result["theme_recorded"] and settings_command() is None:
                self._say("테마 파일의 설치 기록을 찾았어요. 시스템 설정 → 색상 및 테마 → 전역 테마에서 모양을 골라 주세요.")
            else:
                self._say("설치 기록을 찾았어요. 3번에서 모양을 고르거나 설치된 파일을 다시 확인해 주세요." if result["theme_recorded"]
                          else "준비됐어요. 2번에서 추가할 파일을 확인해 주세요." if result["theme_ready"]
                          else "먼저 1번의 안내를 확인해 주세요. 컴퓨터의 파일은 바뀌지 않았어요.")
            self.details.setPlainText("\n".join(f'{check["label"]}: {check["detail"]}' for check in result["checks"]) +
                                      f'\n\n테마 위치: {result["data_home"]}\n설정 위치: {result["config_home"]}')
            if action == "refresh":
                message, details = self._post_action
                self._say(message)
                self.details.setPlainText(details)
        else:
            ok = bool(result.get("ok")) and exit_code == 0
            # An update that found nothing to change leaves nothing to apply.
            armed = ok and not applied and (action != "touch-update" or bool(result.get("pending")))
            self.pending = action if armed else None
            if result.get("recoverable"):
                self.recovery = recovery_action(action)
            elif self.recovery == recovery_action(action):
                # The same installer answered again without the leftover: nothing to offer.
                self.recovery = None
            self._say(result.get("message", "작업 결과를 확인해 주세요."))
            self.details.setPlainText(result.get("output", raw))
            if not ok:
                self.details_toggle.setChecked(True)
            if action == "touch-update":
                self.update_note = self.status.text()
                if armed:
                    # The change list is the point of this preview, so show it.
                    self.details_toggle.setChecked(True)
            if armed:
                self._say(result["message"] + "\n내용이 맞으면 같은 버튼을 한 번 더 눌러 진행해 주세요."
                          + ("\n" + TOUCH_RUNNING_NOTE if action == "touch-remove" and self._touch_running() else ""))
            if applied:
                # Receipt presence is read again after both successful and failed
                # writes; a button click alone never becomes an installed state.
                message = self.status.text()
                details = self.details.toPlainText()
                self._refresh_after_action(message, details)
                return
        self._update_buttons()

    def _refresh_after_action(self, message: str, details: str) -> None:
        self._post_action = (message, details)
        self._start(["--check"], "refresh")

    def open_settings(self) -> None:
        command = settings_command()
        if not command:
            self._say("시스템 설정 → 색상 및 테마 → 전역 테마에서 마시멜로를 골라 주세요.")
            return
        started, _ = QProcess.startDetached(command[0], command[1:])
        self._say("테마 선택 화면을 요청했어요. 원하는 이름을 고르고 적용해 주세요." if started else
                  "설정 화면을 열지 못했어요. 시스템 설정에서 전역 테마를 열어 주세요.")

    def toggle_trial(self) -> None:
        if self.trial.state() != QProcess.ProcessState.NotRunning:
            self.trial_stopping = True
            self.trial.terminate()
            self._say("이번에 연 터치 셸을 종료하고 있어요…")
            return
        start = Path(self.report["data_home"]) / "marshmallow-touch" / TOUCH_VERSION / "companion-shell/start.sh"
        self.trial_stopping = False
        self.trial.start("/bin/sh", [str(start), "--run"])
        self._say("터치 셸을 시험 실행하고 있어요. 마치려면 ‘시험 실행 끝내기’를 눌러 주세요.")
        self._update_buttons()

    def _trial_error(self, error) -> None:
        if error == QProcess.ProcessError.FailedToStart:
            self._say("터치 셸을 열지 못했어요. 환경을 다시 확인해 주세요.")
            self._show_failure(self.trial.errorString())
            self._update_buttons()

    def _trial_finished(self, exit_code: int, exit_status) -> None:
        output = bytes(self.trial.readAllStandardOutput()).decode("utf-8", "replace")
        if exit_code == 0 or self.trial_stopping:
            self.details.setPlainText(output)
            self._say("시험 실행을 마쳤어요. 이미 실행 중이던 셸에는 영향을 주지 않아요.")
        else:
            self._say("시험 실행이 예상보다 일찍 끝났어요. 아래 자세한 작업 내용을 확인해 주세요.")
            self._show_failure(output)
        self._update_buttons()
        if self.close_after_trial:
            self.close()

    def closeEvent(self, event: QCloseEvent) -> None:
        if self.busy:
            self._say("파일 확인이나 설치가 진행 중이에요. 끝난 뒤 닫아 주세요.")
            event.ignore()
            return
        if self.trial.state() != QProcess.ProcessState.NotRunning:
            answer = QMessageBox.question(self, "시험 실행 끝내기", "이번에 연 터치 셸을 종료하고 시작 화면을 닫을까요?",
                                          QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                                          QMessageBox.StandardButton.No)
            if answer == QMessageBox.StandardButton.Yes:
                self.close_after_trial = True
                self.trial_stopping = True
                self.trial.terminate()
            event.ignore()
            return
        event.accept()


def launch() -> int:
    app = QApplication(sys.argv)
    app.setApplicationName("마시멜로 시작하기")
    font = ROOT / "typography/rounded/NanumSquareRoundR.ttf"
    if font.is_file():
        loaded = QFontDatabase.addApplicationFont(str(font))
        families = QFontDatabase.applicationFontFamilies(loaded)
        if families:
            app.setFont(QFont(families[0], 11))
    app.setStyleSheet(STYLE)
    window = WelcomeWindow()
    window.show()
    return app.exec()
