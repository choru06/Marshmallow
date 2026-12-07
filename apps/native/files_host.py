"""Qt host for the read-only file browser; scans and previews use independent workers."""
from concurrent.futures import ThreadPoolExecutor
from threading import Event
from pathlib import Path

from PySide6.QtCore import Property, Signal, Slot, QTimer, QUrl
from PySide6.QtGui import QGuiApplication, QDesktopServices

from .host import AppHost
from .files import scan_directory, filter_rows, SORT_ORDERS
from .files_open import validate_open
from .files_image_preview import load_preview
from .files_places import PlacesStore, places_path
from .files_tabs import BrowserTabs, MAX_TABS
from .files_trash import TrashStore
from .files_trash_selection import TrashApproval, eligible, invalidate_trash_snapshots
from .files_batch import Selection, BatchApproval, move_batch, MAX_BATCH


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
    trashChanged = Signal()
    batchChanged = Signal()

    def __init__(self, *args, files_home=None, favorites_path=None, trash_store=None, **kwargs):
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
        self._open_url = QDesktopServices.openUrl
        try:
            self._trash_store = TrashStore() if trash_store is None else trash_store
        except (OSError, ValueError):
            self._trash_store = None
        self._trash_approval = TrashApproval()
        self._batch = Selection()
        self._batch_approval = BatchApproval()
        self._batch_mode = False
        self._batch_allowed = ()
        self._batch_allowed_set = set()
        self._batch_cancel = Event()
        self._trash_entries = {}
        self._trash_message = ''
        self.snapshotChanged.connect(self._trash_approval.clear)
        self.snapshotChanged.connect(self._reset_batch)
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
        if self._future is None or not self._future.done():
            return
        future, self._future = self._future, None
        self._poll.stop()
        if self._action == 'open-file':
            self._finish_open(future)
            self.busyChanged.emit()
            return
        if self._action in ('trash-list', 'trash-move', 'trash-restore', 'trash-batch'):
            self._finish_trash(future)
            return
        try:
            result = future.result()
        except (OSError, ValueError, RuntimeError):
            self._tab.error = '폴더를 열 수 없습니다. 경로와 접근 권한을 확인하세요.'
        else:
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

    @Property(bool, constant=True)
    def trashAvailable(self):
        return self._trash_store is not None

    @Property(bool, notify=snapshotChanged)
    def trashReady(self):
        return bool(self._tab.snapshot.get('trashDirectoryIdentity'))

    @Property(str, notify=trashChanged)
    def trashMessage(self):
        return self._trash_message

    @Property('QVariantList', notify=trashChanged)
    def trashRows(self):
        return [{'key': row.key, 'name': Path(row.original).name,
                 'original': row.original, 'deleted': row.deleted,
                 'size': row.payload_id[3]} for row in self._trash_entries.values()]

    def _trash_idle(self):
        return (self.trashAvailable and not self._closed and not self.busy
                and not self.previewBusy and not self._preview)

    @Slot(str, result=bool)
    def trashEligible(self, path):
        return eligible(self._trash_store, self._tab.snapshot, self._rows, path)

    def _trash_status(self, message):
        self._trash_message = message
        self.trashChanged.emit()

    @Property(bool, notify=batchChanged)
    def batchMode(self):
        return self._batch_mode

    @Property('QStringList', notify=batchChanged)
    def batchPaths(self):
        return list(self._batch.paths)

    @Property(int, constant=True)
    def batchLimit(self):
        return MAX_BATCH

    @Property(bool, notify=busyChanged)
    def batchRunning(self):
        return self.busy and self._action == 'trash-batch'

    @Property(bool, notify=batchChanged)
    def batchCancelPending(self):
        return self._batch_cancel.is_set()

    def _reset_batch(self):
        self._batch_mode = False
        self._batch.clear()
        self._batch_allowed = ()
        self._batch_allowed_set = set()
        self._batch_approval.clear()
        self.batchChanged.emit()

    @Slot(bool, result=bool)
    def setBatchMode(self, enabled):
        if not self._trash_idle():
            return False
        if not enabled:
            self._reset_batch()
            return True
        if self._batch_mode:
            return True
        allowed = Selection.allowed(self._trash_store, self._tab.snapshot, self._rows)
        if not allowed:
            self._trash_status('현재 목록에 선택할 수 있는 일반 파일이 없습니다.')
            return False
        self._batch_allowed = allowed
        self._batch_allowed_set = set(allowed)
        self._batch_mode = True
        self._trash_approval.clear()
        self.batchChanged.emit()
        return True

    @Slot(str, result=bool)
    def batchEligible(self, path):
        return path in self._batch_allowed_set

    @Slot(str, result=bool)
    def toggleBatchPath(self, path):
        if not self._trash_idle() or not self._batch_mode:
            return False
        self._batch_approval.clear()
        if not self._batch.toggle(path, self._batch_allowed_set):
            self._trash_status('지원하는 파일만 최대 %s개 선택할 수 있습니다.' % MAX_BATCH)
            return False
        self.batchChanged.emit()
        return True

    @Slot(result=bool)
    def selectBatchAll(self):
        if not self._trash_idle() or not self.setBatchMode(True):
            return False
        self._batch_approval.clear()
        if not self._batch.select_all(self._batch_allowed):
            self._trash_status('선택 가능한 파일이 %s개를 넘습니다. 검색하거나 일부를 선택하세요.' % MAX_BATCH)
            return False
        self.batchChanged.emit()
        return True

    @Slot()
    def clearBatchPaths(self):
        if self._trash_idle() and self._batch_mode:
            self._batch.clear()
            self._batch_approval.clear()
            self.batchChanged.emit()

    @Slot(result=str)
    def prepareBatchTrash(self):
        if not self._trash_idle() or not self._batch_mode:
            return ''
        self._trash_approval.clear()
        return self._batch_approval.prepare(self._trash_store, self._tab, self._rows, self._batch.paths)

    @Slot(str, result=bool)
    def confirmBatchTrash(self, token):
        if not self._trash_idle() or not self._batch_mode:
            self._batch_approval.clear()
            return False
        args = self._batch_approval.consume(self._trash_store, self._tab, self._rows, self._batch.paths, token)
        if args is None:
            self._trash_status('선택이 바뀌었습니다. 다시 확인하세요.')
            return False
        self._batch_cancel = Event()
        self._submit_trash('trash-batch', move_batch, self._trash_store, args, self._batch_cancel)
        self.batchChanged.emit()
        return True

    @Slot()
    def cancelBatchTrash(self):
        if self.batchRunning and not self.batchCancelPending:
            self._batch_cancel.set()
            self._trash_status('현재 파일 작업 이후 중단을 요청했습니다…')
            self.batchChanged.emit()

    @Slot(str, result=str)
    def prepareTrash(self, path):
        if not self._trash_idle() or self._batch_mode:
            return ''
        return self._trash_approval.prepare(self._trash_store, self._tab, self._rows, path)

    @Slot()
    def cancelTrashApproval(self):
        self._trash_approval.clear()
        self._batch_approval.clear()

    def _submit_trash(self, action, function, *args):
        self._action = action
        self._future = self._pool.submit(function, *args)
        self._trash_status('휴지통을 확인하는 중…' if action == 'trash-list' else '파일 작업 중…')
        self.busyChanged.emit()
        self._poll.start()

    @Slot(str, result=bool)
    def confirmTrash(self, token):
        if not self._trash_idle() or self._batch_mode:
            self._trash_approval.clear()
            return False
        args = self._trash_approval.consume(self._trash_store, self._tab, self._rows, token)
        if args is None:
            self._trash_status('목록이 바뀌었습니다. 다시 선택하세요.')
            return False
        self._submit_trash('trash-move', self._trash_store.trash, *args)
        return True

    @Slot(result=bool)
    def reloadTrash(self):
        if not self._trash_idle():
            return False
        self._trash_approval.clear()
        self._trash_entries = {}
        self._submit_trash('trash-list', self._trash_store.entries)
        return True

    @Slot(str, result=bool)
    def restoreTrash(self, key):
        if not self._trash_idle() or key not in self._trash_entries:
            return False
        self._submit_trash('trash-restore', self._trash_store.restore, self._trash_entries[key])
        return True

    def _finish_trash(self, future):
        action = self._action
        try:
            result = future.result()
        except FileExistsError:
            message = '같은 이름이 이미 있습니다. 기존 파일을 덮어쓰지 않았습니다.'
        except (OSError, ValueError, RuntimeError):
            message = ('휴지통을 읽지 못했습니다. 저장 위치와 권한을 확인하세요.' if action == 'trash-list'
                       else '작업 상태를 확인하지 못했습니다. 원래 위치와 휴지통을 다시 확인하세요.')
        else:
            if action == 'trash-list':
                self._trash_entries = {entry.key: entry for entry in result.entries}
                message = '%s개 항목' % len(result.entries)
                if result.limited:
                    message += ' · 조회 한도 도달'
                if result.skipped:
                    message += ' · 확인 불가 %s개' % result.skipped
            elif action == 'trash-batch':
                message = '%s개 이동 완료 · %s개 미시도' % (result.moved, result.unattempted)
                if result.reason == 'uncertain':
                    message += ' · 1개 상태 확인 필요. 휴지통과 원래 위치를 확인하세요.'
                elif result.reason == 'sync':
                    message += ' · 동기화 확인 필요'
                elif result.reason == 'cancelled':
                    message += ' · 작업 중단'
            elif action == 'trash-move':
                _, durable = result
                message = '휴지통으로 이동했습니다.' if durable else '이동했습니다. 저장 동기화 확인이 필요합니다.'
            else:
                message = '원래 위치로 복원했습니다.' if result else '복원했습니다. 저장 동기화 또는 기록 정리를 확인하세요.'
        if action == 'trash-list':
            self._trash_status(message)
            self.busyChanged.emit()
            return
        # Even a reported failure can follow an external change or a committed
        # rename. Never reuse write identities from any old tab.
        self._trash_entries = {}
        if action == 'trash-batch':
            self._batch_cancel.clear()
        invalidate_trash_snapshots(self._tabs.tabs)
        self._trash_status(message)
        self._start(self.currentPath, 'refresh')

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
            self._batch_cancel.set()
            self._pool.shutdown(wait=False, cancel_futures=True)
            self._preview_pool.shutdown(wait=False, cancel_futures=True)

    def wait_for_scan(self):
        self.closeBrowser()
        self._pool.shutdown(wait=True)
        self._preview_pool.shutdown(wait=True)
