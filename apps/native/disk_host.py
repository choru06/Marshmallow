"""Qt adapter for explicit, cancellable read-only directory scans."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Event
from PySide6.QtCore import Property, Signal, Slot, QTimer, QUrl
from PySide6.QtGui import QGuiApplication
from .host import AppHost
from .future_delivery import FutureDelivery
from .disk_scan import scan


def display(value):
    return ''.join(c if c.isprintable() else '\ufffd' for c in value)


class DiskHost(AppHost):
    diskChanged = Signal()
    diskLocationChanged = Signal()
    diskStateChanged = Signal()

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix='mallow-disk')
        self._future = None
        self._closed = False
        self._cancel = Event()
        self._result = {}
        self._view = {}
        self._target = ''
        self._status = ''
        self._progress_count = 0
        self._reported_count = 0
        self._history = []
        self._going_back = False
        self._poll = QTimer(self)
        self._poll.setInterval(80)
        self._poll.timeout.connect(self._progress_tick)
        self._completion = FutureDelivery(self, self._finish)

    @Property('QVariantMap', notify=diskChanged)
    def diskResult(self):
        return self._view

    @Property(bool, notify=diskStateChanged)
    def diskBusy(self):
        return self._future is not None

    @Property(bool, notify=diskStateChanged)
    def diskCanBack(self):
        return bool(self._history) and not self.diskBusy

    @Property(int, notify=diskStateChanged)
    def diskEntries(self):
        return self._reported_count

    @Property(str, notify=diskStateChanged)
    def diskStatus(self):
        return self._status

    def _message(self, value):
        self._status = value
        self.diskStateChanged.emit()

    def _start(self, path, going_back=False):
        if self._closed or self.diskBusy:
            return False
        self._cancel.clear()
        self._progress_count = 0
        # ThreadPoolExecutor can enqueue before Thread.start() raises. A
        # later successful submission must not run that rejected scan or
        # publish its progress under the new request's cancellation state.
        admission = Event()
        accepted = False

        def admitted_scan():
            admission.wait()
            if accepted:
                return scan(path, self._cancel.is_set, progress=self._update_progress)

        try:
            try:
                future = self._pool.submit(admitted_scan)
                accepted = True
            finally:
                # Release even on failure, before notifying reentrant observers.
                admission.set()
        except (RuntimeError, OSError):
            # The admission gate protects against execution, but repeated
            # failed starts would still accumulate queued closures. Retire
            # the rejected lane before a synchronous observer can retry.
            self._pool.shutdown(wait=False, cancel_futures=True)
            self._pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix='mallow-disk')
            self._message('분석을 시작하지 못했습니다. 다시 시도하세요. 이전 결과는 유지됩니다.')
            return False
        self._target = path
        self._going_back = going_back
        self._reported_count = 0
        self._future = future
        # Install ownership and delivery before synchronous observers can
        # cancel or close the host. FutureDelivery queues even inline callbacks.
        self._poll.start()
        self._completion.watch(future)
        self._message('분석 중: ' + display(path))
        return not self._closed

    def _update_progress(self, count):
        # The worker publishes only an integer; Qt signals stay on the owner thread.
        self._progress_count = count

    @Slot(result=bool)
    def backDisk(self):
        if not self.diskCanBack:
            return False
        return self._start(self._history[-1], True)

    @Slot(int, bool, bool, result=bool)
    @Slot(int, bool, bool, int, result=bool)
    def copyDiskPath(self, index, logical, largest, generation=None):
        if self._closed or self.diskBusy:
            return False
        if generation is not None and generation != self._view.get('generation'):
            self._message('분석 결과가 변경되었습니다. 다시 선택하세요.')
            return False
        rows = self._result.get(('logicalFiles' if logical else 'files') if largest
                                else ('logicalChildren' if logical else 'children'), [])
        if not 0 <= index < len(rows):
            self._message('복사할 파일이 없습니다. 분석 목록을 다시 확인하세요.')
            return False
        path = rows[index]['path']
        try:
            path.encode('utf-8', 'strict')
        except UnicodeError:
            self._message('이 경로는 UTF-8로 복사할 수 없습니다.')
            return False
        observed = self._view
        QGuiApplication.clipboard().setText(path)
        if not self._closed and not self.diskBusy and self._view is observed:
            self._message('파일 경로를 복사했습니다.')
        return True

    @Slot(bool, result=bool)
    def copyDiskSummary(self, logical):
        if self.diskBusy:
            return False
        if not self._result:
            self._message('복사할 분석 결과가 없습니다.')
            return False
        result = self._result
        key = 'logical' if logical else 'allocated'
        lines = ['Marshmallow Disk', '폴더: ' + display(result['path']),
                 '부분 결과' if not result['complete'] else '분석 결과',
                 '할당량(B): ' + str(result['allocated']), '논리 크기(B): ' + str(result['logical']),
                 '조사 항목: ' + str(result['counters']['entries']),
                 '읽기 전용; 실제 볼륨 사용량과 다를 수 있음', '', '상위 항목 (' + key + ', B)']
        for row in result['logicalChildren' if logical else 'children'][:20]:
            lines.append(str(row[key]) + '  ' + display(row['name']))
        text = '\n'.join(lines)
        if len(text) > 32768:
            self._message('분석 요약이 복사할 수 있는 크기를 초과했습니다.')
            return False
        QGuiApplication.clipboard().setText(text)
        self._message('분석 요약을 복사했습니다.')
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
    @Slot(int, bool, int, result=bool)
    def drillDiskRank(self, index, logical, generation=None):
        if self._closed or self.diskBusy:
            return False
        if generation is not None and generation != self._view.get('generation'):
            self._message('분석 결과가 변경되었습니다. 다시 선택하세요.')
            return False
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
        if self._future is not None and not self._future.done():
            self._cancel.set()
            self._message('분석 중단 요청…')

    def _progress_tick(self):
        if (self._future is not None and not self._future.done()
                and self._reported_count != self._progress_count):
            self._reported_count = self._progress_count
            self.diskStateChanged.emit()

    def _finish(self):
        future = self._future
        if self._closed or future is None or not future.done():
            return
        self._poll.stop()
        try:
            try:
                result = future.result()
                def rows(key):
                    return [dict(r, path=display(r['path']), name=display(r['name']), rankIndex=i)
                            for i, r in enumerate(result[key])]
                view = dict(result, path=display(result['path']), children=rows('children'), files=rows('files'),
                            logicalChildren=rows('logicalChildren'), logicalFiles=rows('logicalFiles'),
                            hasParent=Path(result['path']).parent != Path(result['path']),
                            generation=self._view.get('generation', 0) + 1)
            except (OSError, ValueError, OverflowError) as error:
                if str(error) == 'root-directory-changed':
                    self._status = '분석 중 선택한 폴더가 교체되었습니다. 이전 결과만 유지합니다. 다시 분석하세요.'
                else:
                    self._status = '폴더를 분석하지 못했습니다. 경로, 접근 권한 및 심볼릭 링크를 확인하세요. 이전 결과는 유지됩니다.'
                return
            previous = self._result.get('path')
            if previous and previous != result['path']:
                if self._going_back and self._history and self._history[-1] == result['path']:
                    self._history.pop()
                else:
                    self._history.append(previous)
                    self._history = self._history[-32:]
            self._reported_count = result['counters']['entries']
            self._result = result
            self._view = view
            self._status = ''
            # Hold ownership through both synchronous result notifications.
            # A new operation may start only after the final idle signal.
            if previous != result['path']:
                self.diskLocationChanged.emit()
            if not self._closed:
                self.diskChanged.emit()
        finally:
            if not self._closed:
                self._future = None
                self.diskStateChanged.emit()

    def close_disk(self):
        if self._closed:
            return
        self._closed = True
        self._completion.close()
        self._poll.stop()
        self._cancel.set()
        self._pool.shutdown(wait=True, cancel_futures=True)
        self._future = None
