"""Explicit clipboard capture only; never subscribe to clipboard changes."""
import base64
import math
import time
from PySide6.QtCore import QByteArray, QBuffer, QIODevice, Property, Signal, Slot, QTimer
from PySide6.QtGui import QGuiApplication, QImage, QPainter, QPixmap
from .host import AppHost
from .clipboard_history import History, MAX_TEXT, MAX_IMAGE, sensitive, transform_text


def boot_clock():
    return time.clock_gettime(time.CLOCK_BOOTTIME)


class ClipboardHost(AppHost):
    historyChanged = Signal()
    historyCleared = Signal()
    clipboardStateChanged = Signal()

    def __init__(self, *args, clipboard=None, clipboard_clock=boot_clock, **kwargs):
        super().__init__(*args, **kwargs)
        self._clipboard = clipboard if clipboard is not None else QGuiApplication.clipboard()
        self._history = History(clipboard_clock)
        self._reported_expirations = 0
        self._status = ''
        self._capturing = False
        self._closed = False
        self._timer = QTimer(self)
        self._timer.setInterval(500)
        self._timer.timeout.connect(self._tick)

    @Property(str, notify=clipboardStateChanged)
    def clipboardStatus(self):
        return self._status

    @Property(int, notify=clipboardStateChanged)
    def clipboardSeconds(self):
        deadline = self._history.deadline
        return max(0, math.ceil(deadline-self._history.clock())) if deadline is not None else 0

    @Property(bool, notify=historyChanged)
    def clipboardCanKeepPinned(self):
        items = self._history.items
        return any(entry.pinned for entry in items) and any(not entry.pinned for entry in items)

    @Property(int, notify=historyChanged)
    def clipboardGeneration(self):
        return self._history.generation

    def _message(self, status):
        if self._closed:
            return
        self._status = status
        self.clipboardStateChanged.emit()

    def _expire(self):
        if self._closed:
            return
        self._history.expire()
        if self._reported_expirations != self._history.expirations:
            self._reported_expirations = self._history.expirations
            self._timer.stop()
            self._publish_cleared('15분 보존 시간이 끝나 기록을 모두 지웠습니다.')

    def _publish_cleared(self, status):
        # Retire the old view before status observers can start a new session.
        self._status = status
        self.historyCleared.emit()
        if not self._closed:
            self.historyChanged.emit()
        if not self._closed:
            self.clipboardStateChanged.emit()

    def _live_entry(self, entry_id):
        """The entry only if its session survived the lookup."""
        if self._closed:
            return None
        generation = self._history.generation
        entry = self._history.get(entry_id)
        self._expire()
        return entry if not self._closed and generation == self._history.generation else None

    def _tick(self):
        self._expire()
        if not self._closed:
            self.clipboardStateChanged.emit()

    @Slot(str, str, bool, bool, result='QVariantList')
    def clipboardRows(self, query, kind, pinned, literal):
        self._expire()
        try:
            generation = self._history.generation
            rows = self._history.view(query, kind, pinned, literal)
            self._expire()
            return rows if generation == self._history.generation else []
        except ValueError:
            return []

    @Slot(str, bool, result='QVariantList')
    def clipboardHiddenRows(self, kind, pinned):
        self._expire()
        try:
            generation = self._history.generation
            rows = self._history.view(kind=kind, pinned=pinned, concealed=True)
            self._expire()
            return rows if generation == self._history.generation else []
        except ValueError:
            return []

    @Slot(str, result='QVariantMap')
    def clipboardDetail(self, entry_id):
        self._expire()
        entry = self._live_entry(entry_id)
        if entry is None:
            return {}
        detail = dict(id=entry.id, kind=entry.kind, pinned=entry.pinned,
                      text=entry.data.decode('utf-8') if entry.kind == 'text' else '',
                      image='data:image/png;base64,' + base64.b64encode(entry.data).decode('ascii') if entry.kind == 'image' else '')
        return detail if self._live_entry(entry_id) is entry else {}

    @Slot(result=str)
    def captureClipboard(self):
        if self._closed or self._capturing:
            return ''
        self._capturing = True
        try:
            return self._capture()
        finally:
            self._capturing = False

    def _capture(self):
        self._expire()
        if self._closed:
            return ''
        generation = self._history.generation
        expirations = self._history.expirations
        try:
            mime = self._clipboard.mimeData()
            if self._closed:
                return ''
            if mime is None or sensitive(mime.formats()):
                raise ValueError('sensitive')
            if mime.hasUrls():
                raise ValueError('unsupported')
            if mime.hasImage():
                # Read from the MIME object whose sensitivity was checked,
                # not a second clipboard lookup that can use another owner.
                image = mime.imageData()
                if isinstance(image, QPixmap):
                    image = image.toImage()
                if not isinstance(image, QImage):
                    raise ValueError('image-limit')
                if image.isNull() or max(image.width(), image.height()) > 2048 or image.width()*image.height() > 4*1024*1024:
                    raise ValueError('image-limit')
                # Copy only the pixels, not arbitrary image text/metadata.
                pixels = QImage(image.size(), QImage.Format.Format_ARGB32_Premultiplied)
                if pixels.isNull():
                    raise ValueError('image-limit')
                pixels.fill(0)
                painter = QPainter(pixels)
                try:
                    painter.drawImage(0, 0, image)
                finally:
                    painter.end()
                raw = QByteArray()
                buffer = QBuffer(raw)
                if not buffer.open(QIODevice.OpenModeFlag.WriteOnly):
                    raise ValueError('image-limit')
                try:
                    if not pixels.save(buffer, 'PNG') or raw.size() > MAX_IMAGE:
                        raise ValueError('image-limit')
                finally:
                    buffer.close()
                kind, data = 'image', bytes(raw)
            elif mime.hasFormat('text/plain') and mime.hasText():
                text = mime.text()
                if len(text) > MAX_TEXT or '\0' in text:
                    raise ValueError('text-limit')
                kind, data = 'text', text.encode('utf-8')
            else:
                raise ValueError('unsupported')
            # Acquisition can reenter the event loop or span suspend.
            # An invalidated Qt MIME object can also raise RuntimeError.
            if self._history.generation != generation:
                raise ValueError('session-expired')
            if self._clipboard.mimeData() is not mime:
                raise ValueError('clipboard-changed')
            if sensitive(mime.formats()):
                raise ValueError('sensitive')
            if mime.hasUrls() or (kind == 'image' and not mime.hasImage()) \
                    or (kind == 'text' and (mime.hasImage() or not mime.hasFormat('text/plain') or not mime.hasText())):
                raise ValueError('clipboard-changed')
            entry_id = self._history.add(kind, data, expected_generation=generation)
        except (ValueError, RuntimeError, OverflowError) as error:
            self._expire()
            if str(error) == 'session-expired':
                # Expiry has its own message; only explain a manual clear.
                if expirations == self._history.expirations:
                    self._message('보관 세션이 변경되어 가져오지 않았습니다.')
                return ''
            messages = {'sensitive': '민감 정보 표시가 있는 클립보드는 가져오지 않습니다.',
                        'unsupported': '일반 텍스트 또는 이미지만 가져올 수 있습니다. 파일 목록은 제외합니다.',
                        'image-limit': '이미지는 최대 2048px, PNG 1MiB까지 보관합니다.',
                        'text-limit': '빈 텍스트 또는 32KiB를 넘는 텍스트는 보관하지 않습니다.',
                        'clipboard-changed': '클립보드 내용이 바뀌어 가져오지 않았습니다. 다시 확인하세요.',
                        'history-full': '고정 항목으로 보관 한도에 도달했습니다.'}
            self._message(messages.get(str(error), '클립보드 내용을 가져오지 못했습니다.'))
            return ''
        if self._live_entry(entry_id) is None:
            return ''
        self._timer.start()
        self._message('현재 클립보드를 임시 보관했습니다.')
        if not self._closed:
            self.historyChanged.emit()
        return entry_id if self._live_entry(entry_id) is not None else ''

    @Slot(str, bool, result=bool)
    def pinClipboard(self, entry_id, enabled):
        self._expire()
        try:
            self._history.pin(entry_id, enabled)
        except ValueError:
            self._expire()
            self._message('항목이 없거나 고정 한도(16개)에 도달했습니다.')
            return False
        self.historyChanged.emit()
        self._message('고정했습니다.' if enabled else '고정을 해제했습니다.')
        return True

    @Slot(str, result=bool)
    def removeClipboard(self, entry_id):
        self._expire()
        try:
            self._history.remove(entry_id)
        except ValueError:
            self._expire()
            return False
        self.historyChanged.emit()
        self._message('보관함에서 제거했습니다. 시스템 클립보드는 변경하지 않았습니다.')
        return True

    @Slot(str, result=bool)
    def copyClipboard(self, entry_id):
        self._expire()
        entry = self._live_entry(entry_id)
        if entry is None:
            self._message('만료되었거나 제거된 항목입니다.')
            return False
        try:
            if entry.kind == 'text':
                text = entry.data.decode('utf-8')
                if self._live_entry(entry_id) is not entry:
                    return False
                self._clipboard.setText(text)
            else:
                image = QImage.fromData(entry.data, 'PNG')
                if image.isNull():
                    raise ValueError('invalid-image')
                if self._live_entry(entry_id) is not entry:
                    return False
                self._clipboard.setImage(image)
        except (ValueError, RuntimeError):
            self._message('복사 요청을 완료하지 못했습니다.')
            return False
        self._message('시스템 클립보드에 복사 요청했습니다. 원하는 앱에서 직접 붙여넣으세요.')
        return True

    @Slot(str, str, result='QVariantMap')
    def previewClipboardTransform(self, entry_id, mode):
        self._expire()
        entry = self._live_entry(entry_id)
        if entry is None or entry.kind != 'text':
            return {'ok': False}
        try:
            text = transform_text(entry.data, mode)
            if self._live_entry(entry_id) is not entry:
                return {'ok': False}
            return {'ok': True, 'text': text}
        except ValueError:
            return {'ok': False}

    @Slot(str, str, result=bool)
    def copyClipboardTransform(self, entry_id, mode):
        result = self.previewClipboardTransform(entry_id, mode)
        if not result['ok']:
            self._message('만료되었거나 변환 결과가 보관 한도를 초과했습니다.')
            return False
        try:
            if self._live_entry(entry_id) is None:
                return False
            self._clipboard.setText(result['text'])
        except RuntimeError:
            return False
        self._message('변환된 텍스트를 복사했습니다. 보관 원문은 유지됩니다.')
        return True

    @Slot(int, result=bool)
    def clearClipboardHistoryIfCurrent(self, generation):
        # Expiry may synchronously notify observers that start a new session.
        # Compare after those callbacks, not just when the dialog was opened.
        self._expire()
        if generation != self._history.generation or self._history.deadline is None:
            return False
        self.clearClipboardHistory()
        return True

    @Slot(int, result=int)
    def clearUnpinnedClipboard(self, generation):
        self._expire()
        if generation != self._history.generation:
            return 0
        removed = self._history.clear_unpinned()
        self._expire()
        if not removed or self._history.generation != generation + 1:
            return 0
        self._message(f'고정하지 않은 {removed}개 항목을 지웠습니다. 고정 항목의 만료 시간은 그대로입니다.')
        self.historyChanged.emit()
        return removed

    @Slot()
    def clearClipboardHistory(self):
        if self._closed:
            return
        self._history.clear()
        self._timer.stop()
        self._publish_cleared('보관함을 비웠습니다. 시스템 클립보드는 변경하지 않았습니다.')

    def close_clipboard(self):
        if self._closed:
            return
        self._closed = True
        self._timer.stop()
        self._history.clear()
