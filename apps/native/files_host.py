"""Qt host for the read-only file browser; scans and previews use independent workers."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from queue import Empty, Queue
from threading import Event

from PySide6.QtCore import Property, Signal, Slot, QTimer, QUrl
from PySide6.QtGui import QGuiApplication, QDesktopServices

from .host import AppHost
from .files import scan_directory, filter_rows, SORT_ORDERS
from .files_open import validate_open
from .files_image_preview import load_preview, load_preview_channel
from .files_preview import PreviewPathChanged
from .files_preview_cache import PreviewCache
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
        self._open_url = QDesktopServices.openUrl
        self._preview = {}
        self._preview_future = None
        self._preview_channel_mode = None
        self._preview_key = None
        self._preview_cache = PreviewCache()
        self._preview_updates = None
        self._preview_cancel = None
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
        if self._closed or self.busy or self.previewBusy or self._preview_wanted or self._preview:
            return False
        row = next((row for row in self._rows
                    if row['path'] == path and row['kind'] == 'file' and row['previewKind']), None)
        expected = self._tab.snapshot.get('identities', {}).get(path)
        if row is None or expected is None:
            return False
        self._preview_wanted = True
        self._preview_key = (path, expected)
        self._preview_channel_mode = None
        self._preview = {'kind': 'loading', 'name': row['name']}
        self._preview_updates = Queue(maxsize=1)
        self._preview_cancel = Event()
        self._preview_future = self._preview_pool.submit(
            self._preview_cache.load, path, expected, load_preview,
            publish=self._preview_updates.put_nowait,
            cancelled=self._preview_cancel.is_set)
        self._preview_poll.start()
        self.previewChanged.emit()
        return True

    @Slot(str, result=bool)
    def requestPreviewChannel(self, mode):
        if (self._closed or self.busy or self.previewBusy or not self._preview_wanted
                or self._preview_key is None
                or self._preview.get('kind') != 'image' or not self._preview.get('source')
                or self._preview.get('blendVersion') or mode not in ('rgba', 'r', 'g', 'b', 'a')):
            return False
        if mode == 'rgba':
            self._preview.pop('channelSource', None)
            self._preview.pop('channelError', None)
            self._preview['channelMode'] = 'rgba'
            self.previewChanged.emit()
            return True
        self._preview_channel_mode = mode
        self._preview_cancel = Event()
        self._preview_future = self._preview_pool.submit(
            self._preview_cache.load_channel, *self._preview_key,
            self._preview.get('refinedSource', self._preview['source']), mode, load_preview_channel,
            cancelled=self._preview_cancel.is_set)
        self._preview_poll.start()
        self.previewChanged.emit()
        return True

    def _finish_preview(self):
        if self._preview_future is None:
            return
        fast = None
        if self._preview_updates is not None:
            try:
                fast = self._preview_updates.get_nowait()
            except Empty:
                pass
        if not self._preview_future.done():
            if fast is not None and self._preview_wanted and not self._closed:
                self._preview = dict(fast, name=self._preview['name'], refining=True)
                self.previewChanged.emit()
            return
        future, self._preview_future = self._preview_future, None
        # If the worker published between the first queue read and completion,
        # keep the validated fast result available for an error fallback.
        if fast is None and self._preview_updates is not None:
            try:
                fast = self._preview_updates.get_nowait()
            except Empty:
                pass
        self._preview_updates = None
        self._preview_cancel = None
        self._preview_poll.stop()
        channel, self._preview_channel_mode = self._preview_channel_mode, None
        if channel is not None:
            if self._preview_wanted and not self._closed:
                try:
                    source = future.result()
                except PreviewPathChanged:
                    self._preview = {'kind': 'error', 'name': self._preview['name'],
                                     'message': '파일이 변경됐거나 읽을 수 없습니다. 새로고침 후 다시 확인하세요.'}
                except (OSError, ValueError, RuntimeError):
                    self._preview['channelError'] = '채널을 표시할 수 없습니다.'
                else:
                    self._preview['channelMode'] = channel
                    self._preview['channelSource'] = source
                    self._preview.pop('channelError', None)
            self.previewChanged.emit()
            return
        if self._preview_wanted and not self._closed:
            name = self._preview['name']
            try:
                result = future.result()
            except PreviewPathChanged:
                self._preview = {'kind': 'error', 'name': name,
                                 'message': '파일이 변경됐거나 읽을 수 없습니다. 새로고침 후 다시 확인하세요.'}
            except (OSError, ValueError, RuntimeError):
                if self._preview.get('refining') or fast is not None:
                    if fast is not None:
                        self._preview = dict(fast, name=name)
                    self._preview.pop('refining', None)
                    self._preview['refinementFailed'] = True
                else:
                    self._preview = {'kind': 'error', 'name': name,
                                     'message': '파일이 변경됐거나 형식·크기 제한 또는 읽기 오류로 미리 볼 수 없습니다.'}
            else:
                if self._preview.get('refining'):
                    # Keep the first image alive for stable viewport geometry.
                    # QML swaps visibility only after the refined image is ready.
                    if result['source'] != self._preview['source']:
                        self._preview['refinedSource'] = result['source']
                    self._preview['imageInfo'] = result['imageInfo']
                    self._preview.pop('refining', None)
                else:
                    self._preview = dict(result, name=name)
        self.previewChanged.emit()

    @Slot()
    def stopPreviewWork(self):
        # Stop at the start of modal exit, but preserve its painted contents.
        self._preview_wanted = False
        self._preview_key = None
        if self._preview_cancel is not None:
            self._preview_cancel.set()
        self._preview_updates = None

    @Slot()
    def cancelPreview(self):
        self.stopPreviewWork()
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
            self._preview_cache.close()
            self._pool.shutdown(wait=False, cancel_futures=True)
            self._preview_pool.shutdown(wait=False, cancel_futures=True)

    def wait_for_scan(self):
        self.closeBrowser()
        self._pool.shutdown(wait=True)
        self._preview_pool.shutdown(wait=True)
