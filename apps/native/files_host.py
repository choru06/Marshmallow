"""Qt host for the read-only file browser; one scan runs outside the UI thread."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from PySide6.QtCore import Property, Signal, Slot, QTimer
from PySide6.QtGui import QGuiApplication

from .host import AppHost
from .files import scan_directory, filter_rows


class FilesHost(AppHost):
    snapshotChanged = Signal()
    pathChanged = Signal()
    busyChanged = Signal()

    def __init__(self, *args, files_home=None, **kwargs):
        super().__init__(*args, **kwargs)
        self._home = str(Path.home() if files_home is None else files_home)
        self._snapshot = {'path': '', 'parent': '', 'rows': [], 'skipped': 0, 'limited': False}
        self._rows = []
        self._query = ''
        self._hidden = False
        self._error = ''
        self._back = []
        self._forward = []
        self._closed = False
        self._future = None
        self._action = ''
        self._pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix='mallow-files')
        self._poll = QTimer(self)
        self._poll.setInterval(30)
        self._poll.timeout.connect(self._finish)

    @Property(str, constant=True)
    def homePath(self):
        return self._home

    @Property(str, notify=pathChanged)
    def currentPath(self):
        return self._snapshot['path']

    @Property('QVariantList', notify=snapshotChanged)
    def rows(self):
        return self._rows

    @Property(str, notify=snapshotChanged)
    def error(self):
        return self._error

    @Property(bool, notify=snapshotChanged)
    def limited(self):
        return self._snapshot['limited']

    @Property(int, notify=snapshotChanged)
    def skipped(self):
        return self._snapshot['skipped']

    @Property(bool, notify=snapshotChanged)
    def canBack(self):
        return bool(self._back)

    @Property(bool, notify=snapshotChanged)
    def canForward(self):
        return bool(self._forward)

    @Property(bool, notify=snapshotChanged)
    def canUp(self):
        return bool(self.currentPath and self.currentPath != self._snapshot['parent'])

    @Property(bool, notify=busyChanged)
    def busy(self):
        return self._future is not None

    def _start(self, path, action='open'):
        if self._closed or self.busy:
            return
        self._action = action
        self._future = self._pool.submit(scan_directory, path)
        self._error = ''
        self.snapshotChanged.emit()
        self.busyChanged.emit()
        self._poll.start()

    def _finish(self):
        if self._future is None or not self._future.done():
            return
        future, self._future = self._future, None
        self._poll.stop()
        try:
            result = future.result()
        except (OSError, ValueError, RuntimeError):
            self._error = '폴더를 열 수 없습니다. 경로와 접근 권한을 확인하세요.'
        else:
            previous = self.currentPath
            if self._action == 'back':
                self._back.pop()
                self._forward.append(previous)
            elif self._action == 'forward':
                self._forward.pop()
                self._back.append(previous)
            elif previous and previous != result['path'] and self._action != 'refresh':
                self._back.append(previous)
                self._forward.clear()
            # Keep history bounded without touching user data.
            self._back = self._back[-100:]
            self._forward = self._forward[-100:]
            self._snapshot = result
            self._rows = filter_rows(result['rows'], self._query, self._hidden)
            if previous != self.currentPath:
                self.pathChanged.emit()
        self.snapshotChanged.emit()
        self.busyChanged.emit()

    @Slot(str)
    def openDirectory(self, path):
        self._start(path)

    @Slot()
    def goHome(self):
        self._start(self._home)

    @Slot()
    def goUp(self):
        if self.canUp:
            self._start(self._snapshot['parent'])

    @Slot()
    def goBack(self):
        if self.canBack:
            self._start(self._back[-1], 'back')

    @Slot()
    def goForward(self):
        if self.canForward:
            self._start(self._forward[-1], 'forward')

    @Slot()
    def refreshFiles(self):
        self._start(self.currentPath or self._home, 'refresh')

    @Slot(str, bool)
    def filterFiles(self, query, hidden):
        query = query[:256]
        if (query, hidden) != (self._query, self._hidden):
            self._query, self._hidden = query, hidden
            self._rows = filter_rows(self._snapshot['rows'], query, hidden)
            self.snapshotChanged.emit()

    @Slot(str)
    def activateEntry(self, path):
        # Only a currently visible directory can trigger entry navigation.
        if not self.busy and any(row['path'] == path and row['kind'] == 'directory'
                                 for row in self._rows):
            self._start(path)

    @Slot(str, result=bool)
    def copyEntryPath(self, path):
        if self.busy or not path:
            return False
        if path != self.currentPath and not any(row['path'] == path for row in self._rows):
            return False
        QGuiApplication.clipboard().setText(path)
        return True

    @Slot()
    def closeBrowser(self):
        if not self._closed:
            self._closed = True
            self._poll.stop()
            self._pool.shutdown(wait=False, cancel_futures=True)

    def wait_for_scan(self):
        self.closeBrowser()
        self._pool.shutdown(wait=True)
