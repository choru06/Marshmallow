"""Qt host for the read-only file browser; scans and previews use independent workers."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Event, Lock

from PySide6.QtCore import Property, Signal, Slot, QTimer, QUrl
from PySide6.QtGui import QGuiApplication, QDesktopServices

from .host import AppHost
from .files import scan_directory, filter_rows, SORT_ORDERS
from .files_open import validate_open
from .files_image_preview import load_preview
from .files_places import PlacesStore, places_path
from .files_tabs import BrowserTabs, MAX_TABS, empty_snapshot
from .files_transfer import copy_file, CopyCancelled, move_file, MoveUnsupported, MoveUncertain


class FilesHost(AppHost):
    snapshotChanged = Signal()
    pathChanged = Signal()
    busyChanged = Signal()
    previewChanged = Signal()
    placesChanged = Signal()
    tabsChanged = Signal()
    activeTabChanged = Signal()
    viewChanged = Signal()
    openMessageChanged = Signal()
    splitChanged = Signal()
    transferMessageChanged = Signal()
    transferProgressChanged = Signal()

    def __init__(self, *args, files_home=None, favorites_path=None, **kwargs):
        super().__init__(*args, **kwargs)
        self._home = str(Path.home() if files_home is None else files_home)
        self._tabs = BrowserTabs()
        self._rows = []
        self._order = 'name'
        self._closed = False
        self._future = None
        self._action = ''
        self._open_target = ''
        self._open_message = ''
        self._split = empty_snapshot()
        self._split_query = ''
        self._split_hidden = False
        self._split_order = 'name'
        self._transfer_message = ''
        self._copy_cancel = Event()
        self._transfer_lock = Lock()
        self._transfer_progress = -1.0
        self._transfer_reported = -1.0
        self._open_url = QDesktopServices.openUrl
        self._preview = {}
        self._preview_future = None
        self._preview_wanted = False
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
        self._places = PlacesStore(places_path() if favorites_path is None else favorites_path)
        self._favorites = []
        self._places_error = ''
        self.reloadPlaces()

    @property
    def _tab(self):
        return self._tabs.active

    @Property('QVariantList', notify=tabsChanged)
    def tabs(self):
        return self._tabs.labels()

    @Property(int, notify=tabsChanged)
    def activeTab(self):
        return self._tabs.index

    @Property(bool, notify=tabsChanged)
    def canReopenTab(self):
        return bool(self._tabs.closed_paths) and len(self._tabs.tabs) < MAX_TABS

    @Slot(int, result=bool)
    def moveActiveTab(self, delta):
        if not self._can_change_tabs() or not self._tabs.move_current(delta):
            return False
        self.tabsChanged.emit()
        return True

    @Slot(result=bool)
    def reopenTab(self):
        if not self._can_change_tabs() or not self.canReopenTab:
            return False
        # Reopen only after a fresh successful scan; do not retain closed snapshots.
        self._start(self._tabs.closed_paths[-1], 'reopen-tab')
        return True

    @Property(int, constant=True)
    def tabLimit(self):
        return MAX_TABS

    @Property(str, notify=snapshotChanged)
    def searchQuery(self):
        return self._tab.query

    @Property(bool, notify=snapshotChanged)
    def showHidden(self):
        return self._tab.hidden

    @Property(bool, notify=viewChanged)
    def gridMode(self):
        return self._tab.grid

    @Slot(bool)
    def setGridMode(self, grid):
        if not self._closed and grid != self._tab.grid:
            self._tab.grid = grid
            self.viewChanged.emit()

    def _can_change_tabs(self):
        return not (self._closed or self.busy or self.previewBusy or self._preview_wanted)

    def _activate_tab(self):
        # Re-filter the cached snapshot; there is no new directory scan.
        self._rows = filter_rows(self._tab.snapshot['rows'], self._tab.query, self._tab.hidden, self._order)
        self.snapshotChanged.emit()
        self.pathChanged.emit()
        self.placesChanged.emit()
        self.viewChanged.emit()
        self.tabsChanged.emit()
        self.activeTabChanged.emit()

    @Slot(result=bool)
    def newTab(self):
        if not self._can_change_tabs() or not self._tabs.new():
            return False
        self._activate_tab()
        return True

    @Slot(int, result=bool)
    def selectTab(self, index):
        if not self._can_change_tabs() or not self._tabs.select(index):
            return False
        self._activate_tab()
        return True

    @Slot(result=bool)
    def closeTab(self):
        if not self._can_change_tabs() or not self._tabs.close_current():
            return False
        self._activate_tab()
        return True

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
        return self._tab.snapshot['path']

    @Property('QVariantList', notify=snapshotChanged)
    def rows(self):
        return self._rows

    @Property(str, notify=snapshotChanged)
    def order(self):
        return self._order

    @Property(str, notify=snapshotChanged)
    def error(self):
        return self._tab.error

    @Property(bool, notify=snapshotChanged)
    def limited(self):
        return self._tab.snapshot['limited']

    @Property(int, notify=snapshotChanged)
    def skipped(self):
        return self._tab.snapshot['skipped']

    @Property(bool, notify=snapshotChanged)
    def canBack(self):
        return bool(self._tab.back)

    @Property(bool, notify=snapshotChanged)
    def canForward(self):
        return bool(self._tab.forward)

    @Property(bool, notify=snapshotChanged)
    def canUp(self):
        return bool(self.currentPath and self.currentPath != self._tab.snapshot['parent'])

    @Property(bool, notify=busyChanged)
    def busy(self):
        return self._future is not None

    @Property(str, notify=splitChanged)
    def splitPath(self):
        return self._split['path']

    @Property('QVariantList', notify=splitChanged)
    def splitRows(self):
        return filter_rows(self._split['rows'], self._split_query, self._split_hidden, self._split_order)

    @Slot(str, bool, str)
    def filterSplit(self, query, hidden, order):
        if self._closed or self.busy or order not in SORT_ORDERS:
            return
        state = query[:256], hidden, order
        if state == (self._split_query, self._split_hidden, self._split_order):
            return
        self._split_query, self._split_hidden, self._split_order = state
        self.splitChanged.emit()

    @Property(bool, notify=splitChanged)
    def splitCanUp(self):
        return bool(self.splitPath and self.splitPath != self._split['parent'])

    @Property(bool, notify=splitChanged)
    def splitLimited(self):
        return self._split['limited'] or self._split['skipped'] > 0

    @Property(str, notify=transferMessageChanged)
    def transferMessage(self):
        return self._transfer_message

    @Property(bool, notify=busyChanged)
    def transferBusy(self):
        return self.busy and self._action in ('split-copy', 'split-move')

    @Property(bool, notify=busyChanged)
    def transferCanCancel(self):
        return self.busy and self._action == 'split-copy'

    @Property(float, notify=transferProgressChanged)
    def transferProgress(self):
        with self._transfer_lock:
            return self._transfer_progress

    @Property(bool, notify=transferMessageChanged)
    def transferCancelling(self):
        return self._copy_cancel.is_set()

    @Slot()
    def cancelTransfer(self):
        if self.transferCanCancel and not self._copy_cancel.is_set():
            self._copy_cancel.set()
            self._transfer_status('복사를 취소하는 중…')

    def _transfer_status(self, message):
        self._transfer_message = message
        self.transferMessageChanged.emit()

    @Slot(str)
    def openSplit(self, path):
        if self._closed or self.busy or self.previewBusy or self._preview:
            return
        self._action = 'split-scan'
        self._future = self._pool.submit(scan_directory, path)
        self._transfer_status('다른 폴더를 읽는 중…')
        self.busyChanged.emit()
        self._poll.start()

    @Slot(str)
    def activateSplit(self, path):
        if any(row['path'] == path and row['kind'] == 'directory' for row in self.splitRows):
            self.openSplit(path)

    @Slot()
    def splitUp(self):
        if self.splitCanUp:
            self.openSplit(self._split['parent'])

    @Slot()
    def refreshSplit(self):
        self.openSplit(self.splitPath or self.currentPath or self._home)

    @Slot(str, bool, result=bool)
    def copyBetween(self, path, from_right):
        return self._transfer_between(path, from_right, False)

    @Slot(str, bool, result=bool)
    def moveBetween(self, path, from_right):
        return self._transfer_between(path, from_right, True)

    def _transfer_between(self, path, from_right, move):
        if self._closed or self.busy or self.previewBusy or self._preview:
            return False
        left = self._tab.snapshot
        source, destination = (self._split, left) if from_right else (left, self._split)
        rows = self.splitRows if from_right else self._rows
        if not any(row['path'] == path and row['kind'] == 'file' for row in rows):
            return False
        expected = source.get('transferIdentities', {}).get(path)
        source_id = source.get('directoryIdentity')
        destination_id = destination.get('directoryIdentity')
        if expected is None or not source_id or not destination_id or source_id == destination_id:
            self._transfer_status('서로 다른 두 폴더를 선택하고 새로고침하세요.')
            return False

        folders = (left['path'], self._split['path'])
        folder_ids = (left['directoryIdentity'], self._split['directoryIdentity'])
        self._copy_cancel.clear()
        with self._transfer_lock:
            self._transfer_progress = -1.0
        self._transfer_reported = -1.0
        self.transferProgressChanged.emit()
        cancel = self._copy_cancel
        lock = self._transfer_lock

        def report(done, total):
            with lock:
                self._transfer_progress = done / total if total else 1.0

        def work():
            uncertain = False
            try:
                if move:
                    synced = move_file(path, expected, source_id, destination['path'], destination_id)
                else:
                    synced = copy_file(path, expected, source_id, destination['path'], destination_id,
                                       progress=report, cancelled=cancel.is_set)
            except MoveUncertain:
                synced = False
                uncertain = True
            snapshots = []
            for folder, folder_id in zip(folders, folder_ids):
                try:
                    snapshot = scan_directory(folder)
                    snapshots.append(snapshot if snapshot['directoryIdentity'] == folder_id else None)
                except (OSError, ValueError, RuntimeError):
                    snapshots.append(None)
            return synced, snapshots, uncertain

        self._action = 'split-move' if move else 'split-copy'
        self._future = self._pool.submit(work)
        self._transfer_status('파일을 이동하는 중…' if move else '파일을 복사하는 중…')
        self.busyChanged.emit()
        self._poll.start()
        return True

    def _finish_split(self, future):
        try:
            result = future.result()
        except CopyCancelled:
            self._transfer_status('복사를 취소했습니다. 원본과 기존 파일은 유지됩니다.')
        except FileExistsError:
            self._transfer_status('같은 이름의 파일이 있습니다. 기존 파일은 변경하지 않았습니다.')
        except MoveUnsupported:
            self._transfer_status('이 위치로 안전하게 이동할 수 없습니다. 복사를 사용하세요.')
        except (OSError, ValueError, RuntimeError):
            self._transfer_status('작업을 완료하지 못했습니다. 파일과 폴더를 새로고침한 후 다시 시도하세요.')
        else:
            if self._action == 'split-scan':
                self._split = result
                self.splitChanged.emit()
                self._transfer_status('')
            else:
                synced, (left, right), uncertain = result
                move = self._action == 'split-move'
                if left is not None:
                    self._tab.commit(left, 'refresh')
                    self._rows = filter_rows(left['rows'], self._tab.query, self._tab.hidden, self._order)
                    self.snapshotChanged.emit()
                else:
                    # Disable subsequent copies from a snapshot we could not refresh.
                    self._tab.snapshot = dict(self._tab.snapshot, transferIdentities={})
                self._split = right if right is not None else dict(self._split, transferIdentities={}, directoryIdentity=None)
                self.splitChanged.emit()
                if uncertain:
                    self._transfer_status('이동 결과를 확인하지 못했습니다. 양쪽 폴더를 확인하세요.')
                elif not synced:
                    self._transfer_status('파일 작업은 실행됐지만 저장 완료를 확인하지 못했습니다. 양쪽 폴더를 확인하세요.')
                elif left is None or right is None:
                    self._transfer_status('작업했습니다. 목록을 새로고침하세요.')
                else:
                    self._transfer_status('파일을 이동했습니다.' if move else '파일을 복사했습니다. 원본은 유지됩니다.')

    def _start(self, path, action='open'):
        if self._closed or self.busy:
            return
        self.cancelPreview()
        self._set_open_message('')
        self._action = action
        self._future = self._pool.submit(scan_directory, path)
        self._tab.error = ''
        self.snapshotChanged.emit()
        self.busyChanged.emit()
        self._poll.start()

    def _finish(self):
        if self.transferBusy:
            progress = self.transferProgress
            if progress != self._transfer_reported:
                self._transfer_reported = progress
                self.transferProgressChanged.emit()
        if self._future is None or not self._future.done():
            return
        future, self._future = self._future, None
        self._poll.stop()
        if self._action in ('split-scan', 'split-copy', 'split-move'):
            self._finish_split(future)
            if self._action == 'split-copy':
                self._copy_cancel.clear()
                self.transferMessageChanged.emit()
            self.busyChanged.emit()
            return
        if self._action == 'open-file':
            self._finish_open(future)
            self.busyChanged.emit()
            return
        try:
            result = future.result()
        except (OSError, ValueError, RuntimeError):
            self._tab.error = '폴더를 열 수 없습니다. 경로와 접근 권한을 확인하세요.'
        else:
            if self._action == 'reopen-tab':
                if self._tabs.new():
                    self._tabs.closed_paths.pop()
                    self._tab.commit(result, 'refresh')
                    self._activate_tab()
                self.busyChanged.emit()
                return
            changed = self._tab.commit(result, self._action)
            self._rows = filter_rows(result['rows'], self._tab.query, self._tab.hidden, self._order)
            if changed:
                self.pathChanged.emit()
                self.placesChanged.emit()
                self.tabsChanged.emit()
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
            self._start(self._tab.snapshot['parent'])

    @Slot()
    def goBack(self):
        if self.canBack:
            self._start(self._tab.back[-1], 'back')

    @Slot()
    def goForward(self):
        if self.canForward:
            self._start(self._tab.forward[-1], 'forward')

    @Slot()
    def refreshFiles(self):
        self._start(self.currentPath or self._home, 'refresh')

    @Slot(str, bool)
    def filterFiles(self, query, hidden):
        query = query[:256]
        if (query, hidden) != (self._tab.query, self._tab.hidden):
            self._tab.query, self._tab.hidden = query, hidden
            self._open_target = ''
            self._set_open_message('')
            self._rows = filter_rows(self._tab.snapshot['rows'], query, hidden, self._order)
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
        expected = self._tab.snapshot.get('identities', {}).get(path)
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
        self._rows = filter_rows(self._tab.snapshot['rows'], self._tab.query, self._tab.hidden, order)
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
        expected = self._tab.snapshot.get('identities', {}).get(path)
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
            self.cancelPreview()
            self._pool.shutdown(wait=False, cancel_futures=True)
            self._preview_pool.shutdown(wait=False, cancel_futures=True)

    def wait_for_scan(self):
        self.closeBrowser()
        self._pool.shutdown(wait=True)
        self._preview_pool.shutdown(wait=True)
