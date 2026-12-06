#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Minimal ordinary Wayland recovery window, independent of Quickshell and theme settings."""
import argparse
from contextlib import contextmanager
import fcntl
import os
from pathlib import Path
import stat
import sys

sys.dont_write_bytecode = True
from recovery_ui_model import MAX_REPORT, RecoverySession, parse_report, retry_command
from session_start_guard import DIR_FLAGS

HERE = Path(__file__).resolve().parent
DIAGNOSTIC_MS = 15000


@contextmanager
def installed_guard(root):
    # Avoid native app/theme imports; recovery should survive their failure.
    if root.parent.name != 'marshmallow-standalone':
        yield
        return
    before = root.lstat()
    fd = os.open(root.parent, DIR_FLAGS)
    try:
        fcntl.flock(fd, fcntl.LOCK_SH | fcntl.LOCK_NB)
        after = root.lstat()
        if not stat.S_ISDIR(after.st_mode) or (before.st_dev, before.st_ino) != (after.st_dev, after.st_ino):
            raise ValueError('installation changed')
        yield
    finally:
        os.close(fd)


def qt_controller():
    from PySide6.QtCore import QObject, Property, QProcess, QProcessEnvironment, QTimer, Signal, Slot

    class Controller(QObject):
        changed = Signal()
        reportChanged = Signal()
        retryRequested = Signal()

        def __init__(self, session, doctor=HERE.parent / 'doctor.py'):
            super().__init__()
            self.session = session
            self.doctor = doctor
            self._state = ('unavailable', None)
            self._report = '환경 점검을 선택하면 필요한 파일과 서비스의 상태를 확인합니다.'
            self._busy = False
            self.requested = False
            self._raw = bytearray()
            self._failed = False
            self.process = QProcess(self)
            self.process.setStandardErrorFile(QProcess.nullDevice())
            self.process.readyReadStandardOutput.connect(self._read)
            self.process.finished.connect(self._finished)
            self.process.errorOccurred.connect(self._error)
            self.deadline = QTimer(self)
            self.deadline.setSingleShot(True)
            self.deadline.timeout.connect(self._timeout)
            self.refresh()
            self.poll = QTimer(self)
            self.poll.timeout.connect(self.refresh)
            self.poll.start(2000)

        @Property(str, notify=changed)
        def stateText(self):
            state, count = self._state
            return {'ready': '일반 실행 가능', 'blocked': '반복 실패로 일반 실행 제한',
                    'active': '셸 실행 또는 시작 보호 작업 진행 중',
                    'unavailable': '세션 또는 실패 기록 확인 불가'}[state]

        @Property(str, notify=changed)
        def countText(self):
            count = self._state[1]
            return '최근 초기 종료: 미확인' if count is None else f'최근 초기 종료: {count}/3회'

        @Property(bool, notify=changed)
        def busy(self):
            return self._busy

        @Property(bool, notify=changed)
        def canRetry(self):
            return not self._busy and not self.requested and self._state[0] in ('ready', 'blocked')

        @Property(str, notify=reportChanged)
        def report(self):
            return self._report

        @Slot()
        def refresh(self):
            state = self.session.snapshot()
            if state != self._state:
                self._state = state
                self.changed.emit()

        def _set_report(self, text):
            self._report = text
            self.reportChanged.emit()

        @Slot()
        def diagnose(self):
            if self._busy or self.requested:
                return
            self._raw.clear()
            self._failed = False
            self._busy = True
            self.changed.emit()
            self._set_report('환경을 점검하고 있습니다…')
            env = QProcessEnvironment.systemEnvironment()
            env.insert('MARSHMALLOW_STANDALONE', '1')
            self.process.setProcessEnvironment(env)
            self.deadline.start(DIAGNOSTIC_MS)
            self.process.start(sys.executable, ['-B', str(self.doctor), '--json'])

        def _read(self):
            remaining = MAX_REPORT + 1 - len(self._raw)
            if remaining > 0:
                self._raw.extend(bytes(self.process.read(remaining)))
            if len(self._raw) > MAX_REPORT or self.process.bytesAvailable() > 0:
                self._failed = True
                self.process.kill()

        def _timeout(self):
            self._failed = True
            self.process.kill()

        def _error(self, error):
            if error == QProcess.ProcessError.FailedToStart:
                self._failed = True
                self._complete('환경 점검을 시작하지 못했습니다. 터미널의 --safe-mode를 사용하세요.')

        def _finished(self, code, exit_status):
            self._read()
            try:
                if self._failed or exit_status != QProcess.ExitStatus.NormalExit:
                    raise ValueError('diagnostic failed')
                text = parse_report(bytes(self._raw), code)
            except ValueError:
                text = '환경 점검 결과를 확인하지 못했습니다. 터미널의 --safe-mode를 사용하세요.'
            self._complete(text)

        def _complete(self, text):
            self.deadline.stop()
            self._raw.clear()
            self._busy = False
            self._set_report(text)
            self.refresh()
            self.changed.emit()

        @Slot(bool)
        def requestRetry(self, confirmed):
            if not confirmed or not self.canRetry:
                return
            if not self.session.can_retry():
                self.refresh()
                return
            self.requested = True
            self.changed.emit()
            self.retryRequested.emit()

        def close(self):
            self.poll.stop()
            self.deadline.stop()
            if self.process.state() != QProcess.ProcessState.NotRunning:
                self.process.kill()
                self.process.waitForFinished(1500)

    return Controller


def make_engine(controller):
    from PySide6.QtQml import QQmlApplicationEngine
    from PySide6.QtCore import QUrl
    engine = QQmlApplicationEngine()
    engine.setInitialProperties({'host': controller})
    engine.load(QUrl.fromLocalFile(str(HERE / 'RecoveryWindow.qml')))
    return engine


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('display', type=Path)
    args = parser.parse_args(argv)
    try:
        if os.getuid() == 0 or os.getuid() != os.geteuid() or os.environ.get('WAYLAND_SOCKET'):
            raise ValueError('ordinary desktop user with a named Wayland socket required')
        runtime = Path(os.environ.get('XDG_RUNTIME_DIR', ''))
        if not runtime.is_absolute():
            raise ValueError('absolute XDG_RUNTIME_DIR required')
        name = os.environ.get('WAYLAND_DISPLAY', '')
        if not name:
            raise ValueError('Wayland display required')
        display = Path(name) if Path(name).is_absolute() else runtime / name
        session = RecoverySession(runtime, args.display)
        if session.key != RecoverySession(runtime, display).key:
            raise ValueError('Wayland display changed')
        # Preserve the original environment for the regular shell retry.
        original_env = dict(os.environ)
        with installed_guard(HERE.parents[1]):
            from PySide6.QtGui import QGuiApplication
            from PySide6.QtQuick import QQuickWindow, QSGRendererInterface
            from PySide6.QtQuickControls2 import QQuickStyle
            QQuickStyle.setStyle('Basic')
            QQuickWindow.setGraphicsApi(QSGRendererInterface.GraphicsApi.Software)
            app = QGuiApplication([sys.argv[0], '-platform', 'wayland'])
            app.setApplicationName('Marshmallow Recovery')
            controller = qt_controller()(session)
            controller.retryRequested.connect(app.quit)
            try:
                engine = make_engine(controller)
                if not engine.rootObjects():
                    raise ValueError('recovery QML failed to load')
                result = app.exec()
            finally:
                controller.close()
            requested = controller.requested
        if requested and result == 0:
            if not session.can_retry():
                raise ValueError('session changed or another start is active')
            command = retry_command(HERE)
            os.execve(command[0], command, original_env)
        return result
    except (ImportError, OSError, ValueError) as error:
        print('그래픽 복구 화면을 열거나 재시도할 수 없습니다. --safe-mode로 점검하세요: ' + str(error), file=sys.stderr)
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
