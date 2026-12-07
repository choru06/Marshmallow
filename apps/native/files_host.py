"""Qt host for the read-only file browser; scans and previews use independent workers."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from PySide6.QtCore import Property, Signal, Slot, QTimer, QUrl
from PySide6.QtGui import QGuiApplication, QDesktopServices

from .host import AppHost
from .files import scan_directory, filter_rows, SORT_ORDERS
from .files_open import validate_open
from .files_compat import inspect_compat, prepare_compat, start_approved
from .files_image_preview import load_preview
from .files_places import PlacesStore, places_path
from .files_tabs import BrowserTabs, MAX_TABS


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
    compatChanged = Signal()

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
        self._compat = {}
        self._compat_target = ''
        self._compat_plan = None
        self._compat_expected = None
        self._compat_process = None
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
        self._compat_poll = QTimer(self)
        self._compat_poll.setInterval(250)
        self._compat_poll.timeout.connect(self._poll_compat_process)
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
        return not (self._closed or self.busy or self.previewBusy or self._preview_wanted or self._compat_target)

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
        self.cancelCompat()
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
        if self._action == 'compat-plan':
            self._finish_compat_plan(future)
            self.busyChanged.emit()
            return
        if self._action == 'compat-file':
            self._finish_compat(future)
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
            self.cancelCompat()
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

    @Property('QVariantMap', notify=compatChanged)
    def compatInfo(self):
        return self._compat

    @Slot(str, result=bool)
    def requestCompat(self, path):
        if self._closed or self.busy or self.previewBusy or self._preview or self._compat_target:
            return False
        if not any(row['path'] == path and row.get('canCompat') is True for row in self._rows):
            return False
        expected = self._tab.snapshot.get('identities', {}).get(path)
        if expected is None:
            return False
        self._compat_target = path
        self._compat_expected = expected
        self._compat_plan = None
        self._compat = {'loading': True, 'name': Path(path).name}
        self._action = 'compat-file'
        self._future = self._pool.submit(inspect_compat, path, expected)
        self.compatChanged.emit()
        self.busyChanged.emit()
        self._poll.start()
        return True

    def _finish_compat(self, future):
        target = self._compat_target
        if self._closed or not target or not any(
                row['path'] == target and row.get('canCompat') is True for row in self._rows):
            self.cancelCompat()
            return
        try:
            result = future.result()
        except (OSError, ValueError, RuntimeError):
            self._compat = {'error': '파일이 변경됐거나 읽을 수 없습니다. 새로고침 후 다시 확인하세요.',
                            'name': Path(target).name}
        else:
            self._compat = dict(result, name=Path(target).name)
        self.compatChanged.emit()

    @Property(bool, notify=compatChanged)
    def compatRunning(self):
        return self._compat_process is not None

    def _compat_visible(self):
        return bool(self._compat_target and any(
            row['path'] == self._compat_target and row.get('canCompat') is True for row in self._rows))

    @Slot(str, str, result=bool)
    def planCompat(self, engine, prefix):
        if (self._closed or self.busy or self.compatRunning or not self._compat_visible()
                or self._compat_expected is None or self._compat_plan is not None):
            return False
        candidates = self._compat.get('candidates', [])
        if not any(c['engine'] == engine and c['status'] in ('command-found', 'file-required')
                   for c in candidates):
            return False
        self._compat = dict(self._compat, planning=True, planError='')
        self._action = 'compat-plan'
        self._future = self._pool.submit(prepare_compat, self._compat_target,
                                         self._compat_expected, engine, prefix or None)
        self.compatChanged.emit()
        self.busyChanged.emit()
        self._poll.start()
        return True

    def _finish_compat_plan(self, future):
        if self._closed or not self._compat_visible():
            self.cancelCompat()
            return
        try:
            plan = future.result()
        except (OSError, ValueError, RuntimeError) as exc:
            from apps.compat.core import CompatError
            message = str(exc) if isinstance(exc, CompatError) else '파일 또는 실행 환경을 확인해 주세요.'
            self._compat = dict(self._compat, planning=False, planError=message)
        else:
            self._compat_plan = plan
            self._compat = dict(self._compat, planning=False, plan=plan.public(), planError='')
        self.compatChanged.emit()

    @Slot()
    def discardCompatPlan(self):
        if self.busy or self._compat_plan is None:
            return
        self._compat_plan = None
        self._compat = {key: value for key, value in self._compat.items() if key != 'plan'}
        self.compatChanged.emit()

    @Slot(result=bool)
    def confirmCompat(self):
        if (self._closed or self.busy or self.compatRunning or not self._compat_visible()
                or self._compat_expected is None or self._compat_plan is None):
            return False
        # Consume even on failure: retry always requires a new approved snapshot.
        plan, self._compat_plan = self._compat_plan, None
        self._compat = {key: value for key, value in self._compat.items() if key != 'plan'}
        try:
            self._compat_process = start_approved(self._compat_target, self._compat_expected, plan)
        except (OSError, ValueError, RuntimeError) as exc:
            from apps.compat.core import CompatError
            message = str(exc) if isinstance(exc, CompatError) else '호환 실행 요청을 시작하지 못했습니다.'
            self._set_open_message(message)
            self.compatChanged.emit()
            return False
        self._set_open_message('호환 실행 요청을 전달했습니다. 실제 앱 준비 상태는 확인하지 않았습니다.')
        self._compat_poll.start()
        self.compatChanged.emit()
        return True

    def _poll_compat_process(self):
        if self._compat_process is None:
            self._compat_poll.stop()
            return
        code = self._compat_process.poll()
        if code is None:
            return
        self._compat_process = None
        self._compat_poll.stop()
        self._set_open_message(
            '호환 실행 호출이 종료되었습니다. 앱의 정상 동작을 보장하지 않습니다.' if code == 0
            else f'호환 실행 호출이 실패하거나 종료되었습니다 (코드 {code}). 파일과 실행 환경을 다시 확인하세요.')
        self.compatChanged.emit()

    @Slot()
    def cancelCompat(self):
        self._compat_target = ''
        self._compat_expected = None
        self._compat_plan = None
        if self._compat:
            self._compat = {}
            self.compatChanged.emit()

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
            self._compat_poll.stop()
            if self._compat_process is not None:
                self._compat_process.poll()
            self.cancelPreview()
            self.cancelCompat()
            self._pool.shutdown(wait=False, cancel_futures=True)
            self._preview_pool.shutdown(wait=False, cancel_futures=True)

    def wait_for_scan(self):
        self.closeBrowser()
        self._pool.shutdown(wait=True)
        self._preview_pool.shutdown(wait=True)
