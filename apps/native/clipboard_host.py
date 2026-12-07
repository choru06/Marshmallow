"""Foreground-only opt-in clipboard access; history remains in process memory."""
import base64
import time
from PySide6.QtCore import Property, Signal, Slot, QTimer, QBuffer, QIODevice
from PySide6.QtGui import QGuiApplication, QImage, QPixmap
from .host import AppHost
from .clipboard_history import History, sensitive, MAX_TEXT, MAX_IMAGE


def session_clock():
    return time.clock_gettime(time.CLOCK_BOOTTIME) if hasattr(time, 'CLOCK_BOOTTIME') else time.monotonic()


class ClipboardHost(AppHost):
    clipboardChanged = Signal()
    clipboardStateChanged = Signal()
    clipboardReset = Signal()

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._history = History(session_clock)
        self._clipboard = QGuiApplication.clipboard()
        self._recording = False
        self._active = False
        self._writing = False
        self._closed = False
        self._status = ''
        self._clipboard.dataChanged.connect(self._changed)
        self._timer = QTimer(self)
        self._timer.setInterval(1000)
        self._timer.timeout.connect(self._tick)

    @Property(bool, notify=clipboardStateChanged)
    def clipboardRecording(self):
        return self._recording

    @Property(str, notify=clipboardStateChanged)
    def clipboardStatus(self):
        return self._status

    @Property(int, notify=clipboardStateChanged)
    def clipboardSeconds(self):
        return max(0, int(self._history.deadline - session_clock() + 0.999)) if self._history.deadline is not None else 0

    def _message(self, value):
        self._status = value
        self.clipboardStateChanged.emit()

    def _check(self):
        if self._history.expire():
            self._recording = False
            self._timer.stop()
            self._message('15분 세션이 끝나 모든 기록을 지웠습니다.')
            self.clipboardReset.emit()
            self.clipboardChanged.emit()
            return False
        return not self._closed

    def _tick(self):
        if self._check():
            self.clipboardStateChanged.emit()

    @Slot(bool)
    def setClipboardActive(self, active):
        self._active = active
        self._check()

    @Slot(bool)
    def setClipboardRecording(self, enabled):
        if not self._check():
            if self._closed or not enabled:
                return
        if enabled and not self._active:
            return
        if enabled:
            self._recording = True
            self._history.begin()
            self._timer.start()
            self._message('활성 창에서 새 복사 이벤트만 기록합니다.')
        else:
            self.clearClipboardHistory()

    @Slot()
    def clearClipboardHistory(self):
        self._recording = False
        self._history.clear()
        self._timer.stop()
        self._message('기록을 지웠습니다. 시스템 클립보드는 변경하지 않았습니다.')
        self.clipboardReset.emit()
        self.clipboardChanged.emit()

    def _changed(self):
        if self._check() and self._recording and self._active and not self._writing:
            self.captureClipboard()

    @Slot(result=bool)
    def captureClipboard(self):
        if not self._check() or not self._active or self._writing:
            return False
        try:
            mime = self._clipboard.mimeData()
            if mime is None or sensitive(mime.formats()) or mime.hasUrls():
                raise ValueError('private-or-file')
            if mime.hasImage():
                value = mime.imageData()
                image = value.toImage() if isinstance(value, QPixmap) else QImage(value)
                if image.isNull() or max(image.width(), image.height()) > 2048 or image.sizeInBytes() > 16 * 1024 * 1024:
                    raise ValueError('image-limit')
                buffer = QBuffer()
                buffer.open(QIODevice.OpenModeFlag.WriteOnly)
                if not image.save(buffer, 'PNG') or buffer.size() > MAX_IMAGE:
                    raise ValueError('image-limit')
                kind, data = 'image', bytes(buffer.data())
            elif mime.hasText():
                text = mime.text()
                if len(text) > MAX_TEXT:
                    raise ValueError('text-limit')
                kind, data = 'text', text.encode('utf-8')
            else:
                raise ValueError('unsupported')
            if not self._check():
                return False
            self._history.add(kind, data)
        except (ValueError, TypeError, RuntimeError):
            self._message('보호 표시, 파일 목록, 지원하지 않는 형식 또는 크기 한도로 기록하지 않았습니다.')
            return False
        if not self._timer.isActive():
            self._timer.start()
        self._message('현재 복사본을 기록했습니다.')
        self.clipboardChanged.emit()
        return True

    @Slot(str, str, bool, bool, result='QVariantList')
    def clipboardRows(self, query, kind, pinned, literal):
        if not self._check():
            return []
        try:
            return self._history.view(query, kind, pinned, literal)
        except ValueError:
            return []

    @Slot(str, result='QVariantMap')
    def clipboardPreview(self, entry_id):
        if not self._check() or not self._active:
            return {}
        entry = self._history.get(entry_id)
        if entry is None:
            return {}
        if entry.kind == 'text':
            return {'kind': 'text', 'text': entry.data.decode('utf-8')}
        return {'kind': 'image', 'source': 'data:image/png;base64,' + base64.b64encode(entry.data).decode('ascii')}

    @Slot(str, bool, result=bool)
    def pinClipboard(self, entry_id, enabled):
        if not self._check():
            return False
        try:
            self._history.pin(entry_id, enabled)
        except ValueError:
            self._message('고정 한도(16개) 또는 기록을 확인하세요.')
            return False
        self.clipboardChanged.emit()
        return True

    @Slot(str, result=bool)
    def removeClipboard(self, entry_id):
        if not self._check():
            return False
        try:
            self._history.remove(entry_id)
        except ValueError:
            return False
        self.clipboardChanged.emit()
        return True

    @Slot(str, result=bool)
    def copyClipboardEntry(self, entry_id):
        if not self._check() or not self._active:
            return False
        entry = self._history.get(entry_id)
        if entry is None:
            return False
        self._writing = True
        try:
            if entry.kind == 'text':
                self._clipboard.setText(entry.data.decode('utf-8'))
            else:
                image = QImage.fromData(entry.data, 'PNG')
                if image.isNull():
                    return False
                self._clipboard.setImage(image)
        finally:
            self._writing = False
        self._message('시스템 클립보드에 복사했습니다. 직접 붙여넣으세요.')
        return True

    def close_clipboard(self):
        if self._closed:
            return
        self._closed = True
        self._clipboard.dataChanged.disconnect(self._changed)
        self.clearClipboardHistory()
