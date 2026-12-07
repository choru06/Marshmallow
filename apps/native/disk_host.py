"""Qt adapter for explicit, cancellable read-only directory scans."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Event
from PySide6.QtCore import Property, Signal, Slot, QTimer, QUrl
from .host import AppHost
from .disk_scan import scan


def display(value):
    return ''.join(c if c.isprintable() else '\ufffd' for c in value)


class DiskHost(AppHost):
    diskChanged = Signal()
    diskStateChanged = Signal()

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix='mallow-disk')
        self._future = None
        self._cancel = Event()
        self._result = {}
        self._view = {}
        self._target = ''
        self._status = ''
        self._poll = QTimer(self)
        self._poll.setInterval(80)
        self._poll.timeout.connect(self._finish)

    @Property('QVariantMap', notify=diskChanged)
    def diskResult(self):
        return self._view

    @Property(bool, notify=diskStateChanged)
    def diskBusy(self):
        return self._future is not None

    @Property(str, notify=diskStateChanged)
    def diskStatus(self):
        return self._status

    def _message(self, value):
        self._status = value
        self.diskStateChanged.emit()

    def _start(self, path):
        if self.diskBusy:
            return False
        self._cancel.clear()
        self._target = path
        self._future = self._pool.submit(scan, path, self._cancel.is_set)
        self._message('분석 중: ' + display(path))
        self._poll.start()
        return True

    @Slot(QUrl, result=bool)
    def scanDisk(self, url):
        if not url.isLocalFile() or url.host() or url.hasQuery() or url.hasFragment():
            self._message('로컬 폴더를 선택하세요.')
            return False
        return self._start(url.toLocalFile())

    @Slot(int, result=bool)
    def drillDisk(self, index):
        return self.drillDiskRank(index, False)

    @Slot(int, bool, result=bool)
    def drillDiskRank(self, index, logical):
        rows = self._result.get('logicalChildren' if logical else 'children', [])
        if not 0 <= index < len(rows) or not rows[index]['directory']:
            return False
        return self._start(rows[index]['path'])

    @Slot(result=bool)
    def parentDisk(self):
        path = self._result.get('path')
        if not path or Path(path).parent == Path(path):
            return False
        return self._start(str(Path(path).parent))

    @Slot(result=bool)
    def refreshDisk(self):
        path = self._result.get('path') or self._target
        return self._start(path) if path else False

    @Slot()
    def cancelDisk(self):
        if self.diskBusy:
            self._cancel.set()
            self._message('분석 중단 요청…')

    def _finish(self):
        if self._future is None or not self._future.done():
            return
        self._poll.stop()
        future, self._future = self._future, None
        try:
            result = future.result()
            def rows(key):
                return [dict(r, path=display(r['path']), name=display(r['name'])) for r in result[key]]
            self._result = result
            self._view = dict(result, path=display(result['path']), children=rows('children'), files=rows('files'),
                              logicalChildren=rows('logicalChildren'), logicalFiles=rows('logicalFiles'),
                              hasParent=Path(result['path']).parent != Path(result['path']))
            self.diskChanged.emit()
            self._message('')
        except (OSError, ValueError, OverflowError):
            self._message('폴더를 분석하지 못했습니다. 경로, 접근 권한 및 심볼릭 링크를 확인하세요. 이전 결과는 유지됩니다.')

    def close_disk(self):
        self._poll.stop()
        self._cancel.set()
        self._pool.shutdown(wait=True, cancel_futures=True)
        self._future = None
