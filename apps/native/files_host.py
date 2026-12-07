"""Qt host for the read-only file browser; scans and previews use independent workers."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from PySide6.QtCore import Property, Signal, Slot, QTimer, QUrl
from PySide6.QtGui import QGuiApplication, QDesktopServices

from .host import AppHost
from .files import scan_directory, filter_rows, SORT_ORDERS
from .files_open import validate_open
from .files_image_preview import load_preview
from .files_places import PlacesStore, places_path
from .files_copy import CopyCancelled, CopyControl, copy_file


class FilesHost(AppHost):
    snapshotChanged = Signal()
    pathChanged = Signal()
    busyChanged = Signal()
    previewChanged = Signal()
    placesChanged = Signal()
    copyChanged = Signal()
    openMessageChanged = Signal()

    def __init__(self, *args, files_home=None, favorites_path=None, **kwargs):
        super().__init__(*args, **kwargs)
        self._home = str(Path.home() if files_home is None else files_home)
        self._snapshot = {'path': '', 'parent': '', 'rows': [], 'skipped': 0, 'limited': False}
        self._rows = []
        self._query = ''
        self._hidden = False
        self._order = 'name'
        self._error = ''
        self._back = []
        self._forward = []
        self._closed = False
        self._future = None
        self._action = ''
        self._open_target = ''
        self._open_message = ''
        self._open_url = QDesktopServices.openUrl
        self._preview = {}
        self._preview_future = None
        self._preview_wanted = False
        self._copy_source = None
        self._copy_future = None
        self._copy_control = None
        self._copy_message = ''
        self._pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix='mallow-files')
        # A cancelled preview may still be reading or decoding. Never queue
        # folder navigation behind it; each lane admits only one in-flight job.
        self._preview_pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix='mallow-preview')
        self._poll = QTimer(self)
        self._poll.setInterval(30)
        self._poll.timeout.connect(self._finish)
        self._preview_poll = QTimer(self)
        self._preview_poll.setInterval(30)
        self._preview_poll.timeout.connect(self._finish_preview)
        self._copy_poll = QTimer(self)
        self._copy_poll.setInterval(100)
        self._copy_poll.timeout.connect(self._finish_copy)
        self._places = PlacesStore(places_path() if favorites_path is None else favorites_path)
        self._favorites = []
        self._places_error = ''
        self.reloadPlaces()

    @Property('QVariantList', notify=placesChanged)
    def favorites(self):
        return [{'path': path, 'name': Path(path).name or '/'} for path in self._favorites]

    @Property(str, notify=placesChanged)
    def placesError(self):
        return self._places_error

    @Property(bool, notify=placesChanged)
    def currentFavorite(self):
        return self.currentPath in self._favorites

    @Slot()
    def reloadPlaces(self):
        try:
            self._favorites = self._places.list()
        except (OSError, ValueError, RuntimeError):
            self._places_error = '즐겨찾기를 읽지 못했습니다. 기존 설정은 변경하지 않습니다.'
        else:
            self._places_error = ''
        self.placesChanged.emit()

    def _set_favorite(self, path, present):
        if self._closed or self.busy:
            return
        try:
            self._favorites = self._places.set(path, present)
        except (OSError, ValueError, RuntimeError):
            self._places_error = '즐겨찾기를 저장하지 못했습니다. 최대 32개와 저장소 권한을 확인하세요.'
        else:
            self._places_error = ''
        self.placesChanged.emit()

    @Slot()
    def toggleCurrentFavorite(self):
        if self.currentPath:
            self._set_favorite(self.currentPath, not self.currentFavorite)

    @Slot(str)
    def removeFavorite(self, path):
        if path in self._favorites:
            self._set_favorite(path, False)

    @Slot(str)
    def openFavorite(self, path):
        if path in self._favorites:
            self._start(path)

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
    def order(self):
        return self._order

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
        return self._future is not None or self._copy_future is not None

    def _start(self, path, action='open'):
        if self._closed or self.busy:
            return
        self.cancelPreview()
        self._set_open_message('')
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
        if self._action == 'open-file':
            self._finish_open(future)
            self.busyChanged.emit()
            return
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
            self._rows = filter_rows(result['rows'], self._query, self._hidden, self._order)
            if previous != self.currentPath:
                self.pathChanged.emit()
                self.placesChanged.emit()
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
            self._open_target = ''
            self._set_open_message('')
            self._rows = filter_rows(self._snapshot['rows'], query, hidden, self._order)
            self.snapshotChanged.emit()

    @Property(str, notify=openMessageChanged)
    def openMessage(self):
        return self._open_message

    def _set_open_message(self, message):
        if self._open_message != message:
            self._open_message = message
            self.openMessageChanged.emit()

    @Slot(str, result=bool)
    def openEntry(self, path):
        if self._closed or self.busy or self.previewBusy or self._preview:
            return False
        if not any(row['path'] == path and row.get('canOpen') is True for row in self._rows):
            return False
        expected = self._snapshot.get('identities', {}).get(path)
        if expected is None:
            return False
        self._open_target = path
        self._action = 'open-file'
        self._future = self._pool.submit(validate_open, path, expected)
        self._set_open_message('파일을 확인하는 중…')
        self.busyChanged.emit()
        self._poll.start()
        return True

    def _finish_open(self, future):
        target, self._open_target = self._open_target, ''
        if self._closed or not target or not any(row['path'] == target and row.get('canOpen') is True
                                                for row in self._rows):
            return
        try:
            if future.result() != target:
                raise ValueError('unexpected open target')
        except (OSError, ValueError, RuntimeError):
            self._set_open_message('파일 상태나 형식이 맞지 않습니다. 새로고침 후 다시 확인하세요.')
            return
        # Only a local URL, never an executable command or a shell argument.
        # openUrl confirms dispatch, not the external application's success.
        try:
            accepted = self._open_url(QUrl.fromLocalFile(target))
        except RuntimeError:
            accepted = False
        self._set_open_message('기본 앱에 열기 요청을 전달했습니다.' if accepted else
                               '기본 앱으로 열지 못했습니다. 파일 연결을 확인하세요.')

    @Slot(str, result=bool)
    def sortFiles(self, order):
        if self._closed or self.busy or order not in SORT_ORDERS or order == self._order:
            return False
        self._order = order
        self._rows = filter_rows(self._snapshot['rows'], self._query, self._hidden, order)
        self.snapshotChanged.emit()
        return True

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

    @Property('QVariantMap', notify=copyChanged)
    def copySource(self):
        if not self._copy_source:
            return {}
        path, expected = self._copy_source
        return {'name': Path(path).name, 'path': path, 'size': expected[3]}

    @Property(bool, notify=copyChanged)
    def copyBusy(self):
        return self._copy_future is not None

    @Property(float, notify=copyChanged)
    def copyProgress(self):
        if not self._copy_control or not self._copy_source:
            return 0.0
        total = self._copy_source[1][3]
        return min(1.0, self._copy_control.done / total) if total else 0.0

    @Property(str, notify=copyChanged)
    def copyMessage(self):
        return self._copy_message

    @Slot(str, result=bool)
    def stageCopy(self, path):
        if self._closed or self.busy or self.previewBusy or self._preview_wanted:
            return False
        expected = self._snapshot.get('copyIdentities', {}).get(path)
        if expected is None or not any(row['path'] == path and row['kind'] == 'file' for row in self._rows):
            return False
        self._copy_source = (path, expected)
        self._copy_message = ''
        self.copyChanged.emit()
        return True

    @Slot()
    def clearCopy(self):
        if not self.copyBusy:
            self._copy_source = None
            self._copy_message = ''
            self.copyChanged.emit()

    @Slot(str, str, result=bool)
    def pasteCopy(self, source, destination):
        if (self._closed or self.busy or self.previewBusy or self._preview_wanted
                or not self._copy_source or self._copy_source[0] != source
                or not destination or destination != self.currentPath):
            return False
        identity = self._snapshot.get('directoryIdentity')
        if identity is None:
            return False
        self._copy_control = CopyControl()
        self._copy_message = '복사 중…'
        self._copy_future = self._pool.submit(copy_file, source, self._copy_source[1],
                                             destination, identity, self._copy_control)
        self._copy_poll.start()
        self.copyChanged.emit()
        self.busyChanged.emit()
        return True

    @Slot()
    def cancelCopy(self):
        if self.copyBusy:
            self._copy_control.cancelled.set()
            self._copy_message = '취소 요청 중…'
            self.copyChanged.emit()

    def _finish_copy(self):
        if not self._copy_future.done():
            self.copyChanged.emit()
            return
        future, self._copy_future = self._copy_future, None
        self._copy_poll.stop()
        self._copy_control = None
        published = False
        try:
            result = future.result()
        except CopyCancelled:
            self._copy_message = '복사를 취소했습니다.'
        except FileExistsError:
            self._copy_message = '같은 이름이 이미 있습니다. 덮어쓰지 않았습니다.'
        except (OSError, ValueError, RuntimeError):
            self._copy_message = '복사하지 못했습니다. 원본 변경, 권한, 공간 또는 파일시스템을 확인하세요.'
        else:
            published = True
            self._copy_message = ('복사했습니다. 저장장치 동기화를 확인하지 못했습니다.'
                                  if result == 'published-unsynced' else '복사했습니다.')
        self.copyChanged.emit()
        self.busyChanged.emit()
        if published:
            # The completed publication is not undone by a refresh failure.
            self.refreshFiles()

    @Property('QVariantMap', notify=previewChanged)
    def preview(self):
        return self._preview

    @Property(bool, notify=previewChanged)
    def previewBusy(self):
        return self._preview_future is not None

    @Slot(str, result=bool)
    def requestPreview(self, path):
        if self._closed or self.busy or self.previewBusy:
            return False
        row = next((row for row in self._rows
                    if row['path'] == path and row['kind'] == 'file' and row['previewKind']), None)
        expected = self._snapshot.get('identities', {}).get(path)
        if row is None or expected is None:
            return False
        self._preview_wanted = True
        self._preview = {'kind': 'loading', 'name': row['name']}
        self._preview_future = self._preview_pool.submit(load_preview, path, expected)
        self._preview_poll.start()
        self.previewChanged.emit()
        return True

    def _finish_preview(self):
        if self._preview_future is None or not self._preview_future.done():
            return
        future, self._preview_future = self._preview_future, None
        self._preview_poll.stop()
        if self._preview_wanted and not self._closed:
            name = self._preview['name']
            try:
                self._preview = dict(future.result(), name=name)
            except (OSError, ValueError, RuntimeError):
                self._preview = {'kind': 'error', 'name': name,
                                 'message': '파일이 변경됐거나 형식·크기 제한 또는 읽기 오류로 미리 볼 수 없습니다.'}
        self.previewChanged.emit()

    @Slot()
    def cancelPreview(self):
        self._preview_wanted = False
        if self._preview:
            self._preview = {}
            self.previewChanged.emit()
        # Keep the in-flight future until it finishes; no unbounded queue.

    @Slot()
    def closeBrowser(self):
        if not self._closed:
            self._closed = True
            self._poll.stop()
            self._preview_poll.stop()
            self._copy_poll.stop()
            self.cancelCopy()
            self.cancelPreview()
            self._pool.shutdown(wait=False, cancel_futures=True)
            self._preview_pool.shutdown(wait=False, cancel_futures=True)

    def wait_for_scan(self):
        self.closeBrowser()
        self._pool.shutdown(wait=True)
        self._preview_pool.shutdown(wait=True)
