"""Qt adapter: only explicit local file selections reach the player."""
from pathlib import Path
from PySide6.QtCore import Property, Signal, Slot, QUrl
from PySide6.QtGui import QGuiApplication
from .host import AppHost
from .video_core import VideoQueue, load_subtitles, MAX_QUEUE


def local_path(value):
    if not isinstance(value, (QUrl, str)):
        raise ValueError('file-type')
    url = QUrl(value)
    if not url.isLocalFile() or url.host() or url.hasQuery() or url.hasFragment():
        raise ValueError('file-type')
    return url.toLocalFile()


class VideoHost(AppHost):
    queueChanged = Signal()

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._queue = VideoQueue()
        self._subtitles = None

    @Property('QVariantList', notify=queueChanged)
    def videoQueue(self):
        return self._queue.rows()

    @staticmethod
    def _error(error):
        messages = {'file-type': '지원되는 로컬 일반 파일을 선택하세요.',
                    'queue-limit': '재생 목록은 최대 128개입니다.',
                    'changed-file': '파일이 변경되었습니다. 파일을 다시 선택한 뒤 재생하세요.',
                    'subtitle-limit': '자막은 2 MiB, 5000개 구간까지 지원합니다.',
                    'subtitle-overlap-limit': '동시에 표시할 외부 자막은 최대 4개입니다.',
                    'subtitle-format': 'UTF-8 SRT 또는 평문 WebVTT 자막 형식을 확인하세요.'}
        return {'ok': False, 'error': messages.get(str(error), '파일을 읽지 못했습니다. 경로와 형식을 확인하세요.')}

    @Slot('QVariantList', result='QVariantMap')
    def addVideoFiles(self, urls):
        try:
            if not urls or len(urls) > MAX_QUEUE:
                raise ValueError('queue-limit')
            refreshed = self._queue.add([local_path(url) for url in urls])
        except (OSError, ValueError) as error:
            return self._error(error)
        self.queueChanged.emit()
        return {'ok': True, 'refreshed': refreshed}

    @Slot(int, result='QVariantMap')
    def videoSource(self, index):
        try:
            return {'ok': True, 'value': QUrl.fromLocalFile(self._queue.source(index))}
        except (OSError, ValueError) as error:
            return self._error(error)

    @Slot(int, result=bool)
    def removeVideo(self, index):
        try:
            self._queue.remove(index)
        except ValueError:
            return False
        self.queueChanged.emit()
        return True

    @Slot(QUrl, result='QVariantMap')
    def openSubtitles(self, url):
        try:
            path = local_path(url)
            subtitles = load_subtitles(path)
        except (OSError, ValueError) as error:
            return self._error(error)
        self._subtitles = subtitles
        return {'ok': True, 'value': Path(path).name}

    @Slot(str, result=bool)
    def copyVideoReviewText(self, text):
        # The general AppHost.copyText limit is intentionally unchanged.
        # This is an explicit, bounded plain-text review handoff.
        if not text or len(text) > 65536 or '\0' in text:
            return False
        QGuiApplication.clipboard().setText(text)
        return True

    @Slot()
    def clearSubtitles(self):
        self._subtitles = None

    @Slot(float, result=str)
    def subtitleAt(self, position):
        if self._subtitles is None or not 0 <= position <= 360000000:
            return ''
        return self._subtitles.at(position)
