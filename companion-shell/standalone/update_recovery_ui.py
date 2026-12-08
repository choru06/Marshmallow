"""Optional read-only update recovery panel; no installation mutation slots."""
import math
from pathlib import Path
import sys
import time

from PySide6.QtCore import QObject, Property, QProcess, QTimer, Qt, Signal, Slot

from update_recovery_model import MAX_STATUS, decode_status, status_command

ROOT = Path(__file__).resolve().parents[2]


class UpdateRecoveryController(QObject):
    changed = Signal()

    def __init__(self, parent=None, *, root=ROOT, timeout_ms=30000):
        super().__init__(parent)
        self._argv = status_command(root, sys.executable)
        self._timeout_ms = timeout_ms
        self._busy = False
        self._expires = None
        self._failed = False
        self._closed = False
        self._raw = bytearray()
        self._view = {}
        self._message = '업데이트 복구 상태를 조회하세요.'
        self.process = QProcess(self)
        self.process.setStandardErrorFile(QProcess.nullDevice())
        self.process.readyReadStandardOutput.connect(self._read)
        self.process.finished.connect(self._finished)
        self.process.errorOccurred.connect(self._error)
        self.deadline = QTimer(self)
        self.deadline.setSingleShot(True)
        self.deadline.setTimerType(Qt.TimerType.PreciseTimer)
        self.deadline.timeout.connect(self._timeout)

    @Property(bool, notify=changed)
    def busy(self):
        return self._busy

    @Property(str, notify=changed)
    def message(self):
        return self._message

    @Property(str, notify=changed)
    def summary(self):
        return '\n'.join(self._view[k] for k in ('journal', 'installation', 'checkpoint', 'optional')) if self._view else ''

    @Property(str, notify=changed)
    def advice(self):
        return self._view.get('advice', '')

    @Property(str, notify=changed)
    def command(self):
        return self._view.get('command', '')

    def _remaining_ms(self):
        if self._expires is None:
            return 0
        try:
            remaining = self._expires - time.clock_gettime(time.CLOCK_BOOTTIME)
        except (AttributeError, OSError):
            return 0
        return math.ceil(remaining * 1000) if math.isfinite(remaining) and remaining > 0 else 0

    @Slot()
    def refresh(self):
        if self._busy or self._closed or self.process.state() != QProcess.ProcessState.NotRunning:
            return
        self._raw.clear()
        self._view = {}
        self._failed = False
        self._busy = True
        self._message = '설치 기록과 보관본을 확인하고 있습니다…'
        try:
            self._expires = time.clock_gettime(time.CLOCK_BOOTTIME) + self._timeout_ms / 1000
        except (AttributeError, OSError):
            self._expires = None
        self.changed.emit()
        # A direct signal handler may have closed the panel before dispatch.
        if self._closed or not self._busy:
            return
        remaining = self._remaining_ms()
        if not remaining:
            self._complete(None)
            return
        self.deadline.start(min(remaining, self._timeout_ms))
        self.process.start(self._argv[0], self._argv[1:])

    def _read(self):
        if self._closed or not self._busy:
            return
        if not self._remaining_ms():
            self._timeout()
            return
        remaining = MAX_STATUS + 1 - len(self._raw)
        if remaining > 0:
            self._raw.extend(bytes(self.process.read(remaining)))
        if len(self._raw) > MAX_STATUS or self.process.bytesAvailable() > 0:
            self._failed = True
            self.process.kill()

    def _timeout(self):
        if self._closed or not self._busy:
            return
        self._failed = True
        if self.process.state() != QProcess.ProcessState.NotRunning:
            self.process.kill()

    def _error(self, error):
        if error == QProcess.ProcessError.FailedToStart and self._busy and not self._closed:
            self._complete(None)

    def _finished(self, code, status):
        if self._closed or not self._busy:
            return
        self._read()
        result = None
        if not self._failed and code == 0 and status == QProcess.ExitStatus.NormalExit:
            try:
                result = decode_status(bytes(self._raw))
            except ValueError:
                pass
        # Qt timers can be delayed by suspend or a busy event loop. The
        # absolute elapsed deadline is authoritative even after decoding.
        self._complete(result if self._remaining_ms() else None)

    def _complete(self, result):
        if self._closed or not self._busy:
            return
        self.deadline.stop()
        self._expires = None
        self._raw.clear()
        self._busy = False
        self._view = result or {}
        self._message = ('조회 시점의 상태입니다. 작업 전 외부 배포 폴더에서 다시 확인하세요.'
                         if result is not None else
                         '업데이트 상태를 확인하지 못했습니다. 터미널에서 recovery-status를 다시 실행하세요.')
        self.changed.emit()

    def close(self):
        # waitForFinished may emit finished synchronously. Retire the request
        # before entering it, so closing can never publish a new result.
        self._closed = True
        self._busy = False
        self._expires = None
        self.deadline.stop()
        self._raw.clear()
        self._view = {}
        if self.process.state() != QProcess.ProcessState.NotRunning:
            self.process.kill()
            self.process.waitForFinished(1500)
