"""Qt host for tabbed navigation, previews and serialized file operations."""
import errno
import os
import stat
from threading import Event
from uuid import uuid4
from weakref import ref
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from PySide6.QtCore import Property, Signal, Slot, QTimer, QUrl, QFileSystemWatcher, QSocketNotifier, Qt
from PySide6.QtGui import QGuiApplication, QDesktopServices

from .host import AppHost
from .future_delivery import FutureDelivery
from .worker_submission import WorkerStartError, submit_lane
from .files import FILTER_CATEGORIES, SORT_ORDERS, scan_directory
from .files_open import validate_open, verify_open_dispatch
from .files_open_request import OpenDispatch
from .files_open_with import OpenWithCall, choices, daemon_path
from .files_compat import (inspect_compat, prepare_compat, start_approved, apk_readiness,
                           elf_library_readiness)
from .files_image_preview import load_preview, load_preview_channel, load_thumbnail
from .files_preview import (PreviewError, PreviewPathChanged, preview_failure, preview_for_display,
                            preview_with_alternatives, verify_path_identity, verified_file)
from .open_with import open_with_candidates
from .files_preview_cache import PreviewCache
from .files_thumbnail_window import ThumbnailWindow, MAX_VISIBLE, submit_thumbnail
from .files_places import PlacesStore, places_path
from .files_properties import inspect_entry, property_identity
from .files_tabs import BrowserTab, BrowserTabs, MAX_TABS, RefreshQueue, retains_selection, watch_needs_reset
from .files_mutations import MutationCheckRequired, create_folder, rename_entry, validate_name
from .files_copy import copy_file, CopyCancelled
from .files_move import CrossDeviceMove, move_file
from .files_progress import CopyProgress
from .files_batch_copy import BatchItem, copy_batch
from .files_batch import make_trash_batch, move_trash_batch, select_all_trash_files
from .files_folder_copy import copy_folder
from .files_copy_selection import CopySelection, make_plan, remaining_batch_plan, selection_path_text
from .files_operation_tabs import invalidate_operation_snapshots
from .files_write_watch import DirectoryWriteWatch
from .files_standard_trash import StandardTrashStore
from .files_trash import TrashStore, trash_path
from .files_trash_selection import TrashApproval


_AUTO_REFRESH_ERROR = '폴더 변경을 확인하지 못했습니다. 새로고침하거나 다른 폴더를 여세요.'
_TRANSFER_STORAGE_ERRORS = {
    errno.ENOSPC: '저장 공간이 부족합니다.',
    errno.EDQUOT: '저장 할당량을 초과했습니다.',
    errno.EROFS: '읽기 전용 저장소입니다.',
    errno.EFBIG: '파일 크기 제한을 초과했습니다.',
}
_TRASH_STORAGE_ERRORS = {
    **_TRANSFER_STORAGE_ERRORS,
    errno.ENODEV: '저장 장치를 사용할 수 없습니다.',
    errno.ENXIO: '저장 장치를 사용할 수 없습니다.',
    errno.EIO: '저장소 입출력 오류가 발생했습니다.',
    errno.EACCES: '파일 접근 권한이 부족합니다.',
    errno.EPERM: '작업 권한이 부족합니다.',
}
_TRASH_CHECK_LOCATIONS = '원래 위치와 휴지통을 확인하세요.'


def _trash_move_problem(number):
    if number == errno.EXDEV:
        return '같은 파일시스템에서만 휴지통을 쓸 수 있습니다.'
    if number in (errno.ENOSYS, errno.EOPNOTSUPP):
        return '이 파일시스템에서는 덮어쓰기 없는 이동을 지원하지 않습니다.'
    return _TRASH_STORAGE_ERRORS.get(number)


class _IntactTrashCollision(FileExistsError):
    """The same complete trash record was observed after a name collision."""


def _restore_trash(store, record):
    try:
        return store.restore(record)
    except FileExistsError as error:
        # EEXIST can also arrive after publication. Only keep the retry
        # available if the worker can still verify the original identities.
        try:
            rows, _ = store.list()
            intact = record in rows
        except (OSError, ValueError, RuntimeError, TypeError, OverflowError):
            intact = False
        if intact:
            raise _IntactTrashCollision from error
        raise


def _transfer_problem(error, fallback, *, move=False):
    # A storage error can surface during final verification, after publication.
    # Report the cause, not whether the original or target still exists.
    if isinstance(error, OSError):
        if move and isinstance(error, CrossDeviceMove):
            return '다른 파일시스템으로 이동할 수 없습니다. 원본을 삭제하지 않았습니다.'
        if error.errno in _TRANSFER_STORAGE_ERRORS:
            return _TRANSFER_STORAGE_ERRORS[error.errno] + ' 양쪽 폴더를 확인하세요.'
    return fallback


class _CopyRecovery:
    """A proposed copy with original identities, never a write approval."""

    def __init__(self, kind, plan, destination, from_right=None):
        self.kind = kind
        self.plan = plan
        self.destination = destination['path']
        self.directory_id = destination['directoryIdentity']
        self.from_right = from_right  # None for ordinary paste, False for left → right.


class FilesHost(AppHost):
    snapshotChanged = Signal()
    pathChanged = Signal()
    busyChanged = Signal()
    previewChanged = Signal()
    placesChanged = Signal()
    tabsChanged = Signal()
    activeTabChanged = Signal()
    tabRestoreFailedChanged = Signal()
    viewChanged = Signal()
    openMessageChanged = Signal()
    openWithChanged = Signal()
    compatChanged = Signal()
    thumbnailsChanged = Signal()
    _thumbnail_ready = Signal()
    _preview_progress_ready = Signal(object, object)
    mutationChanged = Signal()
    trashChanged = Signal()
    copyChanged = Signal()
    copySelectionChanged = Signal()
    splitChanged = Signal()
    splitPathChanged = Signal()
    autoRefreshApplying = Signal()
    autoRefreshApplied = Signal()
    manualRefreshApplied = Signal(str)

    def __init__(self, *args, files_home=None, files_start=None, favorites_path=None, trash_root=None,
                 standard_trash_data_home=None, **kwargs):
        super().__init__(*args, **kwargs)
        self._home = str(Path.home() if files_home is None else files_home)
        self._startup_directory = files_start
        self._tabs = BrowserTabs()
        self._private_trash = TrashStore(trash_path() if trash_root is None else trash_root)
        try:
            self._standard_trash = StandardTrashStore(self._home, standard_trash_data_home)
        except ValueError:
            self._standard_trash = None
        self._trash_store = 'private'
        self._trash = self._private_trash
        self._trash_approval = TrashApproval()
        self.snapshotChanged.connect(self.cancelTrashApproval)
        self._trash_records = []
        self._trash_message = ''
        self._trash_batch_cancel = Event()
        self._trash_restore_id = ''
        self._tab_restore_failed = False
        self._rows = []
        self._order = 'name'
        self._split = BrowserTab()
        self._split_rows = []
        self._split_order = 'name'
        self._closed = False
        self._future = None
        self._action = ''
        self._mutation_serial = 0
        self._mutation_message = ''
        self._copy_source = None
        self._copy_selection = None
        self.snapshotChanged.connect(self._reset_copy_selection)
        self.copySelectionChanged.connect(self.cancelTrashApproval)
        self._cut_mode = False
        self._transfer_approval = None
        self._between_approval = None
        self._queued_recovery = None
        self._copy_recovery = None
        self._recovery_approval = None
        self.splitChanged.connect(self._clear_split_recovery)
        self._copy_progress = None
        self._last_progress = 0
        self.snapshotChanged.connect(self._clear_transfer_approval)
        self._copy_cancel = Event()
        self._copy_message = ''
        self._open_dispatch = OpenDispatch()
        self._open_with_info = {}
        self._open_with_tokens = {}
        self._open_with_call = None
        self._open_with_helper = None
        self.snapshotChanged.connect(self.cancelOpenWith)
        self.copySelectionChanged.connect(self.cancelOpenWith)
        self._open_message = ''
        self._compat = {}
        self._compat_target = ''
        self._compat_expected = None
        self._compat_plan = None
        self._compat_process = None
        self._open_url = QDesktopServices.openUrl
        self._preview = {}
        self._preview_future = None
        self._preview_request = None
        self._preview_properties = False
        self._preview_fast = None
        self.snapshotChanged.connect(self._cancel_properties_on_snapshot)
        self._preview_cancel = None
        self._preview_channel = None
        self._preview_cache = PreviewCache()
        self._thumbnail_cache = PreviewCache(max_entries=96, max_bytes=8 * 1024 * 1024)
        self._thumbnail_window = ThumbnailWindow()
        self._thumbnail_future = None
        self._thumbnail_job = None
        self._thumbnail_epoch = 0
        self._thumbnail_paused = True
        self._preserve_refresh_thumbnails = False
        self._pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix='mallow-files')
        self._refresh_pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix='mallow-refresh')
        # A cancelled preview may still be reading or decoding. Never queue
        # folder navigation behind it; each lane admits only one in-flight job.
        self._preview_pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix='mallow-preview')
        self._thumbnail_pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix='mallow-thumbnail')
        self._poll = QTimer(self)
        self._poll.setInterval(30)
        self._poll.timeout.connect(self._progress_tick)
        self._completion = FutureDelivery(self, self._finish)
        self._preview_completion = FutureDelivery(self, self._finish_preview)
        self._preview_progress_ready.connect(self._apply_preview_progress, Qt.ConnectionType.QueuedConnection)
        self._compat_poll = QTimer(self)
        self._compat_poll.setInterval(250)
        self._compat_poll.timeout.connect(self._poll_compat_process)
        # Always queue delivery, including an already completed Future.
        # Only the host thread may change viewport state or start another job.
        self._thumbnail_ready.connect(self._finish_thumbnail, Qt.ConnectionType.QueuedConnection)
        self.snapshotChanged.connect(self._thumbnail_snapshot_changed)
        self.viewChanged.connect(self.suspendThumbnails)
        self.busyChanged.connect(self._thumbnail_busy_changed)
        # Watch only the active folder. No recursive watches or periodic scans.
        self._refresh = RefreshQueue()
        self._auto_future = None
        self._auto_token = None
        self._refresh_candidate = None
        self._manual_refresh_path = ''
        self._watcher = QFileSystemWatcher(self)
        self._watcher.directoryChanged.connect(self._directory_changed)
        self._write_watch = None
        self._write_notifier = None
        self._write_watch_lost = False
        self._refresh_delay = QTimer(self)
        self._refresh_delay.setSingleShot(True)
        self._refresh_delay.setInterval(350)
        self._refresh_delay.timeout.connect(self._start_auto_refresh)
        self._auto_completion = FutureDelivery(self, self._finish_auto_refresh)
        self.busyChanged.connect(self._schedule_refresh)
        self.previewChanged.connect(self._schedule_refresh)
        self.compatChanged.connect(self._schedule_refresh)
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
        return bool(self._tabs.reopen_path)

    @Property(bool, notify=busyChanged)
    def tabRestoreBusy(self):
        return self.busy and self._action == 'reopen-tab'

    @Property(bool, notify=tabRestoreFailedChanged)
    def tabRestoreFailed(self):
        return self._tab_restore_failed

    def _set_tab_restore_failed(self, failed):
        if failed != self._tab_restore_failed:
            self._tab_restore_failed = failed
            self.tabRestoreFailedChanged.emit()

    @Slot(result=bool)
    def discardFailedTab(self):
        if not self._can_change_tabs() or self.copySelectionMode or not self.tabRestoreFailed:
            return False
        if not self._tabs.discard_closed():
            return False
        self._set_tab_restore_failed(False)
        self._set_open_message('닫은 탭 기록에서 제외했습니다.')
        self.tabsChanged.emit()
        return True

    @Slot(result=bool)
    def reopenTab(self):
        path = self._tabs.reopen_path
        if not self._can_change_tabs() or self.copySelectionMode or not path:
            return False
        self._start_aux_scan(path, 'reopen-tab')
        return True

    @Slot(int, result=bool)
    def moveActiveTab(self, delta):
        if not self._can_change_tabs() or not self._tabs.move_current(delta):
            return False
        self.tabsChanged.emit()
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
        if not self._closed and not self.tabRestoreBusy and grid != self._tab.grid:
            self._tab.grid = grid
            self.viewChanged.emit()

    def _can_change_tabs(self):
        return not (self._closed or self.busy or self.previewBusy or self._preview_request or self._compat_target)

    def _activate_tab(self):
        self._mutation_serial += 1
        self._set_mutation_message('')
        # Show cached rows immediately, then catch up with the active folder.
        self._rows = self._tab.visible_rows(self._order)
        self.snapshotChanged.emit()
        self.pathChanged.emit()
        self.placesChanged.emit()
        self.viewChanged.emit()
        self.tabsChanged.emit()
        self.activeTabChanged.emit()
        self._watch_current(catch_up_if_unwatched=True)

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
        if self.tabRestoreFailed:
            self._set_tab_restore_failed(False)
            self._set_open_message('')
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

    @Slot(str, result=int)
    def visibleRowIndex(self, path):
        """Find an exact path in the current filtered and sorted view."""
        if path:
            for index, row in enumerate(self._rows):
                if row['path'] == path:
                    return index
        return -1

    @Property(str, notify=snapshotChanged)
    def order(self):
        return self._order

    @Property(str, notify=snapshotChanged)
    def error(self):
        return self._tab.error or self._tab.refresh_error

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

    def _watch_current(self, *, catch_up_if_unwatched=False):
        self._refresh_delay.stop()
        self._close_write_watch()
        self._write_watch_lost = False
        watched = self._watcher.directories()
        if watched:
            self._watcher.removePaths(watched)
        path = self.currentPath
        watched_ok = bool(path and not self._closed and self._watcher.addPath(path))
        if watched_ok:
            self._open_write_watch(path)
        # Tab switches get one catch-up even when watch registration fails.
        # Watch-rebind attempts in the refresh completion path must not poll.
        catch_up = watched_ok or catch_up_if_unwatched
        self._refresh.reset(path if catch_up else '', catch_up=catch_up)
        self._schedule_refresh()

    def _open_write_watch(self, path):
        try:
            watch = DirectoryWriteWatch(path)
        except (OSError, AttributeError, NotImplementedError):
            # Keep the original Qt structural watch when inotify is unavailable.
            return
        self._write_watch = watch
        try:
            notifier = QSocketNotifier(watch.fd, QSocketNotifier.Type.Read, self)
            self._write_notifier = notifier
            notifier.activated.connect(
                lambda *_, current=watch: self._file_write_ready(current, path))
        except (OSError, RuntimeError, TypeError):
            self._close_write_watch()

    def _close_write_watch(self):
        notifier, self._write_notifier = self._write_notifier, None
        watch, self._write_watch = self._write_watch, None
        if notifier is not None:
            # Retire the notifier before closing its fd; a new watch may reuse it.
            notifier.setEnabled(False)
            notifier.deleteLater()
        if watch is not None:
            watch.close()

    def _file_write_ready(self, watch, path):
        if self._closed or self._write_watch is not watch:
            return
        try:
            dirty, retired = watch.drain()
        except (OSError, ValueError):
            dirty = retired = True
        if retired:
            self._close_write_watch()
            self._write_watch_lost = True
        if dirty:
            self._directory_changed(path)

    def _directory_changed(self, path):
        if not self._closed and self._refresh.request(path):
            self._schedule_refresh()

    def _invalidate_auto_refresh(self):
        self._refresh_delay.stop()
        self._refresh.invalidate(requeue=self._auto_future is not None)

    @Slot(bool)
    def setAutoRefreshBlocked(self, blocked):
        self._refresh.set_blocked(blocked, in_flight=self._auto_future is not None)
        if blocked:
            self._refresh_delay.stop()
        else:
            self._schedule_refresh()

    def _can_auto_refresh(self):
        return not (self._closed or self.busy or self.previewBusy or self._preview_request
                    or self._refresh.blocked or self._compat_target)

    def _schedule_refresh(self):
        if (self._can_auto_refresh() and self._refresh.pending and self._auto_future is None
                and not self._refresh_delay.isActive()):
            self._refresh_delay.start()

    def _start_auto_refresh(self):
        if not self._can_auto_refresh() or self._auto_future is not None:
            return
        token = self._refresh.take()
        if token is None:
            return
        self._auto_token = token
        # A slow passive scan must not queue foreground navigation behind it.
        self._refresh_pool, self._auto_future = submit_lane(
            self._refresh_pool, 'mallow-refresh', scan_directory, token[1])
        self._auto_completion.watch(self._auto_future)

    @Slot(str, result=bool)
    def retainsRefreshSelection(self, path):
        return self._refresh_candidate is not None and retains_selection(
            self._tab.snapshot, self._refresh_candidate, path)

    def _publish_auto_refresh(self, result, error=''):
        # Capture selection before changing the model. Never retain the old
        # approval mapping even when the displayed row list can be reused.
        self._refresh_candidate = result
        try:
            self.autoRefreshApplying.emit()
        finally:
            self._refresh_candidate = None
        changed = result is not self._tab.snapshot
        if changed:
            manual_error = self._tab.error
            self._tab.commit(result, 'refresh')
            self._tab.error = manual_error
            self._mutation_serial += 1
            self._rows = self._tab.visible_rows(self._order)
        if error:
            # Keep the read-only listing for recovery, but do not offer writes
            # against a directory whose current identity could not be read.
            invalidate_operation_snapshots((self._tab,))
            self._mutation_serial += 1
        self._tab.refresh_error = error
        self._preserve_refresh_thumbnails = changed and not error
        try:
            self.snapshotChanged.emit()
        finally:
            self._preserve_refresh_thumbnails = False
        self.autoRefreshApplied.emit()

    def _finish_auto_refresh(self):
        if self._auto_future is None or not self._auto_future.done():
            return
        future, self._auto_future = self._auto_future, None
        token, self._auto_token = self._auto_token, None
        if not self._closed and self._refresh.current(token):
            if not self._can_auto_refresh():
                self._refresh.request(token[1])
            else:
                try:
                    result = future.result()
                    if result['path'] != token[1] or self.currentPath != token[1]:
                        raise ValueError('watched path changed')
                except (OSError, ValueError, RuntimeError):
                    if not self._tab.refresh_error:
                        self._publish_auto_refresh(self._tab.snapshot, _AUTO_REFRESH_ERROR)
                else:
                    rebind = self._write_watch_lost or watch_needs_reset(
                self._tab.snapshot, result, self._watcher.directories())
                    if result != self._tab.snapshot:
                        self._publish_auto_refresh(result)
                    elif self._tab.refresh_error:
                        self._publish_auto_refresh(self._tab.snapshot)
                    if rebind:
                        self._watch_current()
        self._schedule_refresh()

    @Property(str, notify=splitPathChanged)
    def splitPath(self):
        return self._split.path

    @Property('QVariantList', notify=splitChanged)
    def splitRows(self):
        return self._split_rows

    @Property(bool, notify=splitPathChanged)
    def splitCanUp(self):
        return bool(self.splitPath and self.splitPath != self._split.snapshot['parent'])

    @Property(bool, notify=splitChanged)
    def splitLimited(self):
        return self._split.snapshot['limited'] or self._split.snapshot['skipped'] > 0

    @Property(str, notify=splitChanged)
    def splitError(self):
        return self._split.error

    @Slot(str, bool, str)
    def filterSplit(self, query, hidden, order):
        if self._closed or order not in SORT_ORDERS:
            return
        state = query[:256], hidden, order
        if state != (self._split.query, self._split.hidden, self._split_order):
            self._split.query, self._split.hidden, self._split_order = state
            self._split_rows = self._split.visible_rows(order)
            self._between_approval = None
            self.splitChanged.emit()

    @Slot(str, result=bool)
    def openSplit(self, path):
        if not self._can_change_tabs() or self.copySelectionMode:
            return False
        self._start_aux_scan(path, 'split-scan')
        return True

    @Slot(str)
    def activateSplit(self, path):
        if any(row['path'] == path and row['kind'] == 'directory' for row in self._split_rows):
            self.openSplit(path)

    @Slot()
    def splitUp(self):
        if self.splitCanUp:
            self.openSplit(self._split.snapshot['parent'])

    @Slot()
    def refreshSplit(self):
        self.openSplit(self.splitPath or self.currentPath or self._home)

    @Slot(str, bool, bool, result=str)
    def prepareBetween(self, path, from_right, move):
        self._clear_transfer_approval()
        if not self._selection_idle() or self.copySelectionMode:
            return ''
        source = self._split if from_right else self._tab
        destination = self._tab if from_right else self._split
        rows = self._split_rows if from_right else self._rows
        try:
            plan = make_plan(source.snapshot, rows, (path,))
        except ValueError:
            return ''
        target_id = destination.snapshot.get('directoryIdentity')
        if plan.kind != 'file' or not target_id or target_id == plan.parent_id:
            return ''
        token = uuid4().hex
        self._between_approval = (token, move, plan, self._tab, self._tab.snapshot,
                                  self._split.snapshot, from_right)
        return token

    @Slot(str)
    def cancelBetweenApproval(self, token):
        if self._between_approval is not None and self._between_approval[0] == token:
            self._between_approval = None

    @Slot(str, result=bool)
    def confirmBetween(self, token):
        pending, self._between_approval = self._between_approval, None
        if pending is None or pending[0] != token:
            return False
        _, move, plan, tab, left, right, from_right = pending
        if (not self._selection_idle() or self.copySelectionMode or self._tab is not tab
                or self._tab.snapshot is not left or self._split.snapshot is not right):
            return False
        return self._begin_between(move, plan, left, right, from_right)

    def _begin_between(self, move, plan, left, right, from_right):
        destination = left if from_right else right
        self._invalidate_auto_refresh()
        self._copy_cancel = Event()
        cancel = self._copy_cancel
        self._copy_progress = None if move else CopyProgress(plan.total)
        progress = self._copy_progress
        item = plan.items[0]
        staged = self._copy_source

        def work():
            error, clean = None, False
            try:
                if move:
                    clean = move_file(item.path, item.entry, plan.parent_id,
                                      destination['path'], destination['directoryIdentity'], cancel)
                else:
                    clean = copy_file(item.path, item.expected, destination['path'],
                                      destination['directoryIdentity'], cancel, progress.update,
                                      source_directory=plan.parent_id)
            except (OSError, ValueError, RuntimeError) as caught:
                error = caught
            # Reconcile both directories even after cancellation, collisions or
            # an uncertain publication. Never retain stale write approvals.
            refreshed = []
            for snapshot in (left, right):
                try:
                    result = scan_directory(snapshot['path'])
                    if result['directoryIdentity'] != snapshot['directoryIdentity']:
                        raise ValueError('directory replaced during transfer')
                except (OSError, ValueError, RuntimeError):
                    result = None
                refreshed.append(result)
            keep_staged = move and _unchanged_after_split_move(staged, item, destination['path'], refreshed)
            recovery = (_CopyRecovery('move', plan, destination, from_right)
                        if move and isinstance(error, CrossDeviceMove) else None)
            return clean, error, refreshed, keep_staged, recovery

        self._last_progress = 0
        self._action = 'split-move' if move else 'split-copy'
        self._future = self._submit_foreground(work)
        self._set_copy_message('파일을 이동하는 중…' if move else '파일을 복사하는 중…')
        self.busyChanged.emit()
        if progress is not None:
            self._poll.start()
        self._completion.watch(self._future)
        return True

    def _finish_between(self, future):
        move = self._action == 'split-move'
        self._copy_progress = None
        # Cancel may arrive after the worker returns but before Qt dispatch.
        cancelled = self._copy_cancel.is_set()
        self._copy_cancel.clear()
        try:
            clean, error, refreshed, keep_staged, recovery = future.result()
        except WorkerStartError:
            self._set_copy_message('파일 작업을 시작하지 못했습니다. 다시 시도하세요.')
            self.busyChanged.emit()
            return
        invalidate_operation_snapshots((*self._tabs.tabs, self._split))
        for tab, snapshot in zip((self._tab, self._split), refreshed):
            if snapshot is not None:
                tab.commit(snapshot, 'refresh')
            else:
                tab.error = '폴더를 새로고침하지 못했습니다. 경로와 접근 권한을 확인하세요.'
        self._rows = self._tab.visible_rows(self._order)
        self._split_rows = self._split.visible_rows(self._split_order)
        self._mutation_serial += 1
        if isinstance(error, CopyCancelled):
            message = '파일 작업을 취소했습니다.'
        elif isinstance(error, FileExistsError):
            message = '같은 이름이 이미 있습니다. 덮어쓰지 않았습니다.'
        elif error is not None:
            message = _transfer_problem(error, '파일 작업 결과를 확인하지 못했습니다. 양쪽 폴더를 확인하세요.', move=move)
        else:
            self._last_progress = 100
            message = '파일을 이동했습니다.' if move else '파일을 복사했습니다. 원본은 그대로입니다.'
            if not clean:
                message += ' 저장 동기화 또는 임시 데이터 정리를 확인하세요.'
        if any(snapshot is None for snapshot in refreshed):
            message += ' 양쪽 폴더를 새로고침하세요.'
        if move and not keep_staged:
            self._copy_source = None
            self._cut_mode = False
        self._set_copy_message(message)
        self.snapshotChanged.emit()
        self.splitChanged.emit()
        if recovery is not None and not cancelled and all(refreshed):
            self._offer_copy_recovery(recovery)
        self._watch_current()
        self.busyChanged.emit()

    def _start_aux_scan(self, path, action):
        # The right pane and failed tab reopens must not publish a left snapshot.
        self._invalidate_auto_refresh()
        self._between_approval = None
        self._action = action
        self._future = self._submit_foreground(scan_directory, path)
        self.busyChanged.emit()
        self._completion.watch(self._future)

    def _finish_aux_scan(self, future):
        split = self._action == 'split-scan'
        try:
            result = future.result()
            if not split and not self._tabs.reopen(result):
                raise ValueError('closed folder path changed')
        except (OSError, ValueError, RuntimeError):
            if split:
                self._split.error = '다른 폴더를 열 수 없습니다. 경로와 접근 권한을 확인하세요.'
                self.splitChanged.emit()
            else:
                self._set_tab_restore_failed(True)
                self._set_open_message('닫은 탭의 폴더를 열 수 없습니다. 경로와 접근 권한을 확인하세요.')
        else:
            if split:
                self._split.commit(result, 'refresh')
                self._split_rows = self._split.visible_rows(self._split_order)
                self.splitPathChanged.emit()
                self.splitChanged.emit()
            else:
                self._set_tab_restore_failed(False)
                self._set_open_message('')
                self._activate_tab()
        self.busyChanged.emit()

    def _submit_foreground(self, work, *args, **kwargs):
        self._pool, future = submit_lane(self._pool, 'mallow-files', work, *args, **kwargs)
        return future

    def _submit_preview(self, work, *args, **kwargs):
        self._preview_pool, future = submit_lane(self._preview_pool, 'mallow-preview', work, *args, **kwargs)
        return future

    def _start(self, path, action='open'):
        if self._closed or self.busy:
            return
        self.cancelPreview()
        self.cancelCompat()
        self._invalidate_auto_refresh()
        self._set_open_message('')
        if action != 'mutation-refresh':
            self._set_mutation_message('')
        self._mutation_serial += 1
        self._action = action
        self._future = self._submit_foreground(scan_directory, path)
        self._tab.error = ''
        self._tab.refresh_error = ''
        self.snapshotChanged.emit()
        self.busyChanged.emit()
        self._completion.watch(self._future)

    def _progress_tick(self):
        if (self._future is not None and not self._future.done()
                and self._action in ('copy-file', 'copy-batch', 'copy-folder', 'split-copy')
                and self._copy_progress is not None):
            percent = self._copy_progress.percent
            if percent != self._last_progress:
                self._last_progress = percent
                self.copyChanged.emit()

    def _finish(self):
        if self._future is None or not self._future.done():
            return
        future, self._future = self._future, None
        self._poll.stop()
        if self._action in ('split-copy', 'split-move'):
            self._finish_between(future)
            return
        if self._action in ('split-scan', 'reopen-tab'):
            self._finish_aux_scan(future)
            return
        if self._action in ('compat-file', 'compat-plan', 'compat-apk-readiness', 'compat-elf-libraries'):
            if self._action == 'compat-file':
                self._finish_compat(future)
            elif self._action == 'compat-apk-readiness':
                self._finish_apk_readiness(future)
            elif self._action == 'compat-elf-libraries':
                self._finish_elf_libraries(future)
            else:
                self._finish_compat_plan(future)
            self.busyChanged.emit()
            return
        if self._action == 'copy-batch':
            self._finish_batch_copy(future)
            return
        if self._action in ('copy-file', 'move-file', 'copy-folder'):
            self._finish_copy(future)
            return
        if self._action in ('trash-list', 'trash-put', 'trash-restore', 'trash-batch'):
            self._finish_trash(future, self._action)
            return
        if self._action in ('mkdir', 'rename'):
            self._finish_mutation(future)
            return
        if self._action in ('open-file', 'open-with-file'):
            self._finish_open(future)
            self.busyChanged.emit()
            return
        selected_path, self._manual_refresh_path = self._manual_refresh_path, ''
        retained_path = ''
        try:
            result = future.result()
        except (OSError, ValueError, RuntimeError):
            if self._action in ('refresh', 'mutation-refresh'):
                invalidate_operation_snapshots((self._tab,))
                self._mutation_serial += 1
            self._tab.error = '폴더를 열 수 없습니다. 경로와 접근 권한을 확인하세요.'
        else:
            if selected_path and retains_selection(self._tab.snapshot, result, selected_path):
                retained_path = selected_path
            rebind = self._write_watch_lost or watch_needs_reset(
                        self._tab.snapshot, result, self._watcher.directories())
            changed = self._tab.commit(result, 'refresh' if self._action == 'mutation-refresh' else self._action)
            self._mutation_serial += 1
            self._rows = self._tab.visible_rows(self._order)
            if changed:
                self.pathChanged.emit()
                self.placesChanged.emit()
                self.tabsChanged.emit()
            if rebind:
                self._watch_current()
        self.snapshotChanged.emit()
        recovery, self._queued_recovery = self._queued_recovery, None
        if recovery is not None and self._action == 'refresh':
            self._offer_copy_recovery(recovery)
        if retained_path:
            self.manualRefreshApplied.emit(retained_path)
        self.busyChanged.emit()

    @Slot(str)
    def openDirectory(self, path):
        self._start(path)

    @Slot()
    def goHome(self):
        # Files.qml calls goHome on completion. Consume the launch target once,
        # keeping the real home for subsequent navigation and standard trash.
        directory, self._startup_directory = self._startup_directory, None
        self._start(directory or self._home)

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
    @Slot(str)
    def refreshFiles(self, selected_path=''):
        if self._closed or self.busy:
            return
        self._manual_refresh_path = selected_path if self.visibleRowIndex(selected_path) >= 0 else ''
        self._start(self.currentPath or self._home, 'refresh')

    @Property(str, notify=snapshotChanged)
    def filterCategory(self):
        return self._tab.category

    @Property(int, notify=snapshotChanged)
    def scannedCount(self):
        return len(self._tab.snapshot['rows'])

    @Slot(str, bool, result=bool)
    @Slot(str, bool, str, result=bool)
    def filterFiles(self, query, hidden, category=None):
        query = query[:256]
        if category is None:
            category = self._tab.category
        if self._closed or self.tabRestoreBusy or category not in FILTER_CATEGORIES:
            return False
        if (query, hidden, category) == (self._tab.query, self._tab.hidden, self._tab.category):
            return False
        self._tab.query, self._tab.hidden, self._tab.category = query, hidden, category
        self._mutation_serial += 1
        self._open_dispatch.cancel()
        self._rows = self._tab.visible_rows(self._order)
        self.cancelCompat()
        self._set_open_message('')
        if self._manual_refresh_path and self.visibleRowIndex(self._manual_refresh_path) < 0:
            self._manual_refresh_path = ''
        self.snapshotChanged.emit()
        return True

    @Property(str, notify=openMessageChanged)
    def openMessage(self):
        return self._open_message

    def _set_open_message(self, message):
        if self._open_message != message:
            self._open_message = message
            self.openMessageChanged.emit()

    @Property('QVariantMap', notify=openWithChanged)
    def openWithInfo(self):
        return self._open_with_info

    @Property(bool, notify=openWithChanged)
    def openWithPending(self):
        return self._open_with_call is not None and not self._open_with_info

    @Slot(str, result=bool)
    def requestOpenWith(self, path):
        return self._begin_open(path, choose=True)

    @Slot()
    def cancelOpenWith(self):
        # Dismissal can cancel discovery, never a submitted launch.
        if self._open_with_info:
            self._open_dispatch.cancel()
            self._open_with_info = {}
            self._open_with_tokens.clear()
            call, self._open_with_call = self._open_with_call, None
            if call is not None:
                call.kill()
            self.openWithChanged.emit()

    def _open_with_error(self, message):
        self._open_dispatch.cancel()
        self._open_with_tokens.clear()
        self._open_with_info.update(state='error', message=message, apps=[])
        self.openWithChanged.emit()

    def _call_open_with(self, *args):
        call = self._open_with_call = OpenWithCall(self)
        call.replied.connect(self._open_with_reply)
        if self.openWithPending:
            self._set_open_message('선택한 앱에 열기를 요청하는 중…')
        call.run(self._open_with_helper, *args)

    def _open_with_reply(self, call, value, refusal):
        if self._closed or call is not self._open_with_call:
            return
        self._open_with_call = None
        message = {
            'changed': '파일이나 앱이 변경되었습니다. 다시 선택하세요.',
            'unavailable': '실행 도구나 앱을 사용할 수 없습니다. 설치 상태를 확인하세요.',
            'invalid': '파일 상태나 형식이 맞지 않습니다. 새로고침 후 다시 선택하세요.',
        }.get(refusal)
        if self._open_with_info:
            try:
                apps, self._open_with_tokens = choices(value or {})
            except ValueError:
                self._open_with_error(message or '앱 목록을 불러오지 못했습니다. 마시멜로 실행 도구를 확인하세요.')
                return
            if not apps:
                self._open_with_error('이 파일 형식을 지원하는 앱을 찾지 못했습니다.')
                return
            self._open_with_info.update(state='ready', apps=apps, message='')
        else:
            self._set_open_message('선택한 앱에 열기 요청을 전달했습니다.' if value and value.get('code') == 'requested'
                                   else message or '열기 요청을 확인하지 못했습니다. 파일과 앱 상태를 확인하세요.')
        self.openWithChanged.emit()

    @Slot(str, str, result=bool)
    def confirmOpenWith(self, path, desktop_id):
        if self._closed or self._open_with_info.get('state') != 'ready':
            return False
        # Consume before any observable state change, even on rejection.
        request = self._open_dispatch.consume(self._tab, self._rows)
        token = self._open_with_tokens.get(desktop_id)
        if (not token or not request or path != request.path or self.copySelectionMode
                or self.busy or self.previewBusy or self._preview or self._compat_target):
            self._set_open_message('선택이 변경되었습니다. 파일과 앱을 다시 선택하세요.')
            self.cancelOpenWith()
            return False
        try:
            verify_open_dispatch(request.path, request.identity, path)
        except (OSError, ValueError):
            self._set_open_message('파일이 변경되었습니다. 새로고침 후 다시 선택하세요.')
            self.cancelOpenWith()
            return False
        self._open_with_info = {}
        self._open_with_tokens.clear()
        self._call_open_with('open-with', path, desktop_id, token, '--confirm')
        self.openWithChanged.emit()
        return True

    @Slot(str, result=bool)
    def openEntry(self, path):
        return self._begin_open(path, choose=False)

    def _begin_open(self, path, *, choose):
        if self._open_with_info or self.openWithPending:
            return False
        if self.copySelectionMode or self._closed or self.busy or self.previewBusy or self._preview or self._compat_target:
            return False
        if not any(row['path'] == path and row.get('canOpen') is True for row in self._rows):
            return False
        expected = self._tab.snapshot.get('identities', {}).get(path)
        if expected is None:
            return False
        self._invalidate_auto_refresh()
        self._open_dispatch.begin(self._tab, path, expected)
        self._action = 'open-with-file' if choose else 'open-file'
        self._future = self._submit_foreground(validate_open, path, expected)
        if choose:
            self._open_with_info = dict(state='loading', message='앱을 찾는 중…', apps=[], path=path)
            self._set_open_message('')
            self.openWithChanged.emit()
        else:
            self._set_open_message('파일을 확인하는 중…')
        self.busyChanged.emit()
        self._completion.watch(self._future)
        return True

    def _finish_open(self, future):
        request = self._open_dispatch.consume(self._tab, self._rows)
        if self._closed or request is None:
            self.cancelOpenWith()
            return
        target, expected = request.path, request.identity
        try:
            # The worker may have completed before this Qt poll. Do not
            # dispatch a different inode at the approved pathname.
            verify_open_dispatch(target, expected, future.result())
        except (OSError, ValueError, RuntimeError):
            report = self._open_with_error if self._action == 'open-with-file' else self._set_open_message
            report('파일 상태나 형식이 맞지 않습니다. 새로고침 후 다시 확인하세요.')
            return
        if self._action == 'open-with-file':
            self._open_with_helper = daemon_path()
            if not self._open_with_helper:
                self._open_with_error('마시멜로 실행 도구가 없습니다. 기본 앱으로 열기를 이용하세요.')
                return
            self._open_dispatch.begin(self._tab, target, expected)
            self._call_open_with('open-with-list', target)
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
        if self.copySelectionMode or self._closed or self.busy or self.previewBusy or self._preview or self._compat_target:
            return False
        if not any(row['path'] == path and row.get('canCompat') is True for row in self._rows):
            return False
        expected = self._tab.snapshot.get('identities', {}).get(path)
        if expected is None:
            return False
        self._invalidate_auto_refresh()
        self.suspendThumbnails()
        self._compat_target = path
        self._compat_expected = expected
        self._compat_plan = None
        self._compat = {'loading': True, 'name': Path(path).name}
        self._action = 'compat-file'
        self._future = self._submit_foreground(inspect_compat, path, expected)
        self.compatChanged.emit()
        self.busyChanged.emit()
        self._completion.watch(self._future)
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
        return bool(self._compat_target and not self.copySelectionMode
                    and self._tab.snapshot.get('identities', {}).get(self._compat_target) == self._compat_expected and any(
            row['path'] == self._compat_target and row.get('canCompat') is True for row in self._rows))

    @Slot(result=bool)
    def diagnoseApk(self):
        if (self._closed or self.busy or self.compatRunning or not self._compat_visible()
                or self._compat_expected is None or self._compat_plan is not None
                or self._compat.get('inspection', {}).get('format') != 'apk-candidate'):
            return False
        self._compat = {key: value for key, value in self._compat.items() if key != 'package_readiness'}
        self._compat = dict(self._compat, readinessLoading=True, readinessError='')
        self._action = 'compat-apk-readiness'
        self._future = self._submit_foreground(apk_readiness, self._compat_target, self._compat_expected)
        self.compatChanged.emit()
        self.busyChanged.emit()
        self._completion.watch(self._future)
        return True

    def _finish_apk_readiness(self, future):
        if self._closed or not self._compat_visible():
            self.cancelCompat()
            return
        try:
            report = future.result()
        except (OSError, ValueError, RuntimeError):
            self._compat = dict(self._compat, readinessLoading=False,
                                readinessError='APK 또는 환경이 변경되었습니다. 다시 확인해 주세요.')
        else:
            self._compat = dict(self._compat, readinessLoading=False, package_readiness=report)
        self.compatChanged.emit()

    @Slot(str, result=bool)
    def diagnoseElfLibraries(self, sysroot):
        if (self._closed or self.busy or self.compatRunning or not self._compat_visible()
                or self._compat_expected is None or self._compat_plan is not None
                or self._compat.get('inspection', {}).get('format') != 'elf'):
            return False
        self._compat = {key: value for key, value in self._compat.items() if key != 'elf_libraries'}
        self._compat = dict(self._compat, elfLoading=True, elfError='', elfInput=sysroot)
        self._action = 'compat-elf-libraries'
        self._future = self._submit_foreground(elf_library_readiness, self._compat_target,
                                         self._compat_expected, sysroot or None)
        self.compatChanged.emit()
        self.busyChanged.emit()
        self._completion.watch(self._future)
        return True

    def _finish_elf_libraries(self, future):
        if self._closed or not self._compat_visible():
            self.cancelCompat()
            return
        try:
            report = future.result()
        except (OSError, ValueError, RuntimeError) as exc:
            from apps.compat.core import CompatError
            message = str(exc) if isinstance(exc, CompatError) else 'ELF 또는 실행 환경을 다시 확인해 주세요.'
            self._compat = dict(self._compat, elfLoading=False, elfError=message)
        else:
            self._compat = dict(self._compat, elfLoading=False, elf_libraries=report)
        self.compatChanged.emit()

    @Slot(str, str, result=bool)
    @Slot(str, str, str, result=bool)
    def planCompat(self, engine, prefix, sysroot=""):
        if (self._closed or self.busy or self.compatRunning or not self._compat_visible()
                or self._compat_expected is None or self._compat_plan is not None):
            return False
        candidates = self._compat.get('candidates', [])
        if not any(c['engine'] == engine and (c['status'] in ('command-found', 'file-required')
                                               or (engine == 'wine' and prefix))
                   for c in candidates):
            return False
        self._compat = dict(self._compat, planning=True, planError='')
        self._action = 'compat-plan'
        self._future = self._submit_foreground(prepare_compat, self._compat_target,
                                         self._compat_expected, engine, prefix or None,
                                         **({"sysroot": sysroot} if sysroot else {}))
        self.compatChanged.emit()
        self.busyChanged.emit()
        self._completion.watch(self._future)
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
        if self._closed or self.busy or self._compat_target or order not in SORT_ORDERS or order == self._order:
            return False
        self._order = order
        self._mutation_serial += 1
        self._rows = self._tab.visible_rows(order)
        self.snapshotChanged.emit()
        return True

    @Property(str, notify=snapshotChanged)
    def mutationToken(self):
        return str(self._mutation_serial) if self._tab.snapshot.get('directoryIdentity') else ''

    @Property(str, notify=mutationChanged)
    def mutationMessage(self):
        return self._mutation_message

    def _set_mutation_message(self, message):
        if self._mutation_message != message:
            self._mutation_message = message
            self.mutationChanged.emit()

    @Slot(str, str, str, result=bool)
    def mutateEntry(self, token, target, name):
        if (self.copySelectionMode or self._closed or self.busy or self.previewBusy or self._preview
                or self._compat_target or not token or token != self.mutationToken):
            self._set_mutation_message('목록이 바뀌었습니다. 다시 선택하세요.')
            return False
        try:
            validate_name(name)
            if target:
                row = next((row for row in self._rows
                            if row['path'] == target and row['kind'] in ('file', 'directory')), None)
                expected = self._tab.snapshot.get('mutationIdentities', {}).get(target)
                if row is None or expected is None or validate_name(row['name']) == name:
                    raise ValueError('invalid source')
        except ValueError:
            self._set_mutation_message('이름을 확인하세요. 기존 이름, 경로 구분 문자 및 잘못된 이름은 사용할 수 없습니다.')
            return False
        self._invalidate_auto_refresh()
        # Consume approval before the worker runs, even on a failed operation.
        self._mutation_serial += 1
        directory = self.currentPath
        directory_id = self._tab.snapshot['directoryIdentity']
        if target:
            self._action = 'rename'
            self._future = self._submit_foreground(rename_entry, directory, directory_id, row['name'], expected, name)
        else:
            self._action = 'mkdir'
            self._future = self._submit_foreground(create_folder, directory, directory_id, name)
        self._set_mutation_message('파일 작업 중…')
        self.snapshotChanged.emit()
        self.busyChanged.emit()
        self._completion.watch(self._future)
        return True

    def _finish_mutation(self, future):
        try:
            future.result()
        except WorkerStartError:
            self._set_mutation_message('파일 작업을 시작하지 못했습니다. 다시 시도하세요.')
        except MutationCheckRequired:
            self._set_mutation_message('작업은 실행됐지만 저장 또는 파일 상태를 확인하지 못했습니다. 새로고침 후 결과를 확인하세요.')
        except FileExistsError:
            self._set_mutation_message('같은 이름의 항목이 이미 있습니다. 덮어쓰지 않았습니다.')
        except (OSError, ValueError, RuntimeError) as error:
            if isinstance(error, OSError) and error.errno in (errno.ENOSYS, errno.EOPNOTSUPP, errno.EINVAL):
                self._set_mutation_message('이 저장소에서는 안전한 작업을 지원하지 않습니다.')
            else:
                self._set_mutation_message('작업하지 못했습니다. 권한과 파일 상태를 확인하고 새로고침하세요.')
        else:
            self._set_mutation_message('폴더를 만들었습니다.' if self._action == 'mkdir' else '이름을 변경했습니다.')
        self._refresh_after_operation('mutation-refresh')

    def _refresh_after_operation(self, action='refresh'):
        # Failed operations can expose a collision or leave staging entries.
        # Always retire write approvals and reconcile once, even without a watch.
        invalidate_operation_snapshots(self._tabs.tabs)
        self._mutation_serial += 1
        self._start(self.currentPath, action)

    @Property('QVariantList', notify=trashChanged)
    def trashRows(self):
        return [{field: row[field] for field in ('id', 'path', 'name', 'time', 'size')}
                for row in self._trash_records]

    @Property(str, notify=trashChanged)
    def trashMessage(self):
        return self._trash_message

    def _trash_ready(self, *, selection=False):
        return (self.copySelectionMode == selection
                and not (self._closed or self.busy or self.previewBusy
                         or self._preview_request or self._preview or self._compat_target))

    def _start_trash(self, action, job, *args):
        self._invalidate_auto_refresh()
        self._action = action
        self._future = self._submit_foreground(job, *args)
        self._trash_message = '휴지통 확인 중…' if action == 'trash-list' else '휴지통 작업 중…'
        self.trashChanged.emit()
        self.busyChanged.emit()
        self._completion.watch(self._future)

    @Property(str, notify=trashChanged)
    def trashStore(self):
        return self._trash_store

    @Property(bool, constant=True)
    def standardTrashAvailable(self):
        return self._standard_trash is not None

    @Slot(str, result=bool)
    def selectTrashStore(self, name):
        store = {'private': self._private_trash, 'standard': self._standard_trash}.get(name)
        if store is None or not self._trash_ready():
            return False
        if store is not self._trash:
            self.cancelTrashApproval()
            self._trash_store = name
            self._trash = store
            self._trash_records = []
            self._trash_message = ''
            self.trashChanged.emit()
        return True

    @Slot(str, str, result=bool)
    def trashPathSupported(self, store, path):
        if store != self._trash_store:
            return False
        if self._standard_trash is not None and Path(path).is_relative_to(self._standard_trash.path):
            return False
        if Path(path).is_relative_to(self._private_trash.path):
            return False
        if store == 'standard':
            try:
                self._trash.source_path(path)
            except ValueError:
                return False
        return True

    def _trash_entry_identity(self, path):
        if not self.mutationToken or not self.trashPathSupported(self._trash_store, path):
            return None
        if not any(row['path'] == path and row.get('canTrash') is True for row in self._rows):
            return None
        return self._tab.snapshot.get('mutationIdentities', {}).get(path)

    @Slot()
    def cancelTrashApproval(self):
        self._trash_approval.clear()

    def _prepare_trash_approval(self, action, source, payload):
        return self._trash_approval.prepare(self._trash, self._tab, action, source, payload)

    def _consume_trash_approval(self, token, action, source, *, selection=False):
        if not self._trash_ready(selection=selection):
            self.cancelTrashApproval()
            return None
        return self._trash_approval.consume(self._trash, self._tab, token, action, source)

    @Slot(str, result=str)
    def prepareTrashEntry(self, path):
        self.cancelTrashApproval()
        if self._trash_ready():
            expected = self._trash_entry_identity(path)
            if expected is not None:
                return self._prepare_trash_approval('put', path, expected)
        return ''

    @Slot(str, str, result=bool)
    def confirmTrashEntry(self, token, path):
        expected = self._consume_trash_approval(token, 'put', path)
        if expected is None or expected != self._trash_entry_identity(path):
            return False
        return self._put_trash(path, expected)

    def trashEntry(self, token, path):
        # Python callers of the original private-store API use the scan token.
        if self._trash is not self._private_trash or not self._trash_ready() or token != self.mutationToken:
            return False
        expected = self._trash_entry_identity(path)
        return expected is not None and self._put_trash(path, expected)

    def _put_trash(self, path, expected):
        self._mutation_serial += 1
        self._start_trash('trash-put', self._trash.put, path, expected, self._tab.snapshot['directoryIdentity'])
        self.snapshotChanged.emit()
        return True

    @Slot(result=bool)
    def listTrash(self):
        if not self._trash_ready():
            return False
        self.cancelTrashApproval()
        self._trash_records = []
        self._start_trash('trash-list', self._trash.list)
        return True

    @Slot(str, result=str)
    def prepareTrashRestore(self, key):
        self.cancelTrashApproval()
        if self._trash_ready():
            record = next((row for row in self._trash_records if row['id'] == key), None)
            if record is not None:
                return self._prepare_trash_approval('restore', key, record)
        return ''

    @Slot(str, str, result=bool)
    def confirmTrashRestore(self, token, key):
        record = self._consume_trash_approval(token, 'restore', key)
        if record is None or not any(row is record for row in self._trash_records):
            return False
        self._trash_restore_id = key
        self._start_trash('trash-restore', _restore_trash, self._trash, record)
        return True

    def _trash_path_supported(self, path):
        return self.trashPathSupported(self._trash_store, path)

    def _selected_trash_plan(self):
        if self._copy_selection is None:
            return None
        try:
            return make_trash_batch(self._tab.snapshot, self._rows, self._copy_selection.paths,
                                    self._trash_path_supported)
        except ValueError:
            return None

    @Property(bool, notify=copySelectionChanged)
    def trashSelectionReady(self):
        return self._selected_trash_plan() is not None

    @Slot(result=bool)
    def selectAllTrashFiles(self):
        if not self._trash_ready(selection=True):
            return False
        if not select_all_trash_files(self._tab.snapshot, self._rows, self._copy_selection,
                                      self._trash_path_supported):
            self._set_copy_message('이동할 수 있는 파일이 없거나 100개를 넘습니다. 검색하거나 일부를 선택하세요.')
            return False
        self.copySelectionChanged.emit()
        return True

    @Slot(result=str)
    def prepareTrashBatch(self):
        self.cancelTrashApproval()
        if self._trash_ready(selection=True):
            plan = self._selected_trash_plan()
            if plan is not None:
                return self._prepare_trash_approval('batch', self.currentPath, plan)
        return ''

    @Slot(str, result=bool)
    def confirmTrashBatch(self, token):
        plan = self._consume_trash_approval(token, 'batch', self.currentPath, selection=True)
        if plan is None or plan != self._selected_trash_plan():
            return False
        self._trash_batch_cancel = Event()
        self._mutation_serial += 1
        self._start_trash('trash-batch', move_trash_batch, self._trash, plan, self._trash_batch_cancel)
        self.snapshotChanged.emit()
        return True

    @Property(bool, notify=trashChanged)
    def trashBatchRunning(self):
        return self.busy and self._action == 'trash-batch'

    @Property(bool, notify=trashChanged)
    def trashBatchCancelPending(self):
        return self.trashBatchRunning and self._trash_batch_cancel.is_set()

    @Slot()
    def cancelTrashBatch(self):
        if self.trashBatchRunning and not self.trashBatchCancelPending:
            self._trash_batch_cancel.set()
            self._trash_message = '휴지통 이동 중단을 요청했습니다. 현재 파일을 처리 중입니다…'
            self.trashChanged.emit()

    def _finish_trash_batch(self, result):
        label = {'complete': '휴지통 이동 완료', 'cancelled': '휴지통 이동 중단',
                 'sync-warning': '저장 동기화 확인 필요',
                 'check-required': '파일 상태 확인 필요'}[result.status]
        if result.status == 'check-required':
            reason = _trash_move_problem(result.error_number)
            if reason:
                label = reason + ' ' + label
        self._trash_message = f'{label} · 이동 {result.moved}개 · 미시도 {result.unattempted}개'
        if result.status == 'check-required':
            self._trash_message += ' · 중단 항목 1개\n' + _TRASH_CHECK_LOCATIONS
        if result.check_path is not None:
            self._trash_message += '\n' + result.check_path

    def _finish_trash(self, future, action):
        retire_id, self._trash_restore_id = self._trash_restore_id, ''
        try:
            result = future.result()
        except WorkerStartError:
            retire_id = ''
            self._trash_message = '휴지통 작업을 시작하지 못했습니다. 다시 시도하세요.'
        except _IntactTrashCollision:
            retire_id = ''
            self._trash_message = '원래 위치에 같은 이름이 있습니다. ' + _TRASH_CHECK_LOCATIONS
        except FileExistsError:
            self._trash_message = ('같은 이름 충돌로 복원 여부를 확인하지 못했습니다. ' + _TRASH_CHECK_LOCATIONS
                                   if action == 'trash-restore' else '휴지통 저장 이름이 충돌했습니다.')
        except OSError as error:
            # Even a storage error may be reported after the payload moved.
            if action == 'trash-list':
                self._trash_message = '휴지통 목록을 확인하지 못했습니다.'
                if error.errno in _TRASH_STORAGE_ERRORS:
                    self._trash_message += ' ' + _TRASH_STORAGE_ERRORS[error.errno]
            else:
                reason = _trash_move_problem(error.errno) or '휴지통 작업 결과를 확인하지 못했습니다.'
                self._trash_message = reason + ' ' + _TRASH_CHECK_LOCATIONS
        except (ValueError, RuntimeError, OverflowError):
            self._trash_message = ('파일이나 복구 기록이 변경됐을 수 있습니다. ' + _TRASH_CHECK_LOCATIONS
                                   if action == 'trash-restore' else '파일이나 복구 기록이 변경됐거나 휴지통 한도에 도달했습니다.')
        else:
            if action == 'trash-list':
                self._trash_records, skipped = result
                self._trash_message = (f'확인할 수 없는 기록 {skipped}개를 보존했습니다.' if skipped
                                       else ('' if self._trash_records else '휴지통이 비어 있습니다.'))
            elif action == 'trash-batch':
                self._finish_trash_batch(result)
            else:
                if result.endswith('-unconfirmed'):
                    self._trash_message = '이동 후 파일 상태를 확인하지 못했습니다. ' + _TRASH_CHECK_LOCATIONS
                else:
                    self._trash_message = ('원래 위치에 복원했습니다.' if action == 'trash-restore'
                                           else '휴지통으로 이동했습니다.')
                    if result.endswith('-unsynced'):
                        self._trash_message += ' 저장 또는 복구 기록 정리를 확인하지 못했습니다.'
        if retire_id:
            # A successful or uncertain restore invalidates only the attempted
            # row. A manual re-list allows a new approval, never an automatic retry.
            self._trash_records = [row for row in self._trash_records if row['id'] != retire_id]
        if action == 'trash-list':
            self.busyChanged.emit()
        else:
            self._refresh_after_operation('mutation-refresh')
        self.trashChanged.emit()

    @Property(str, notify=copyChanged)
    def copiedName(self):
        if self._copy_source is None:
            return ''
        if self._copy_source.kind == 'batch':
            return '%s개 파일' % len(self._copy_source.items)
        return Path(self._copy_source.items[0].path).name

    @Property(str, notify=copyChanged)
    def copySourcePath(self):
        return self._copy_source.items[0].path if self._copy_source else ''

    @Property(bool, notify=copyChanged)
    def cutMode(self):
        return self._cut_mode

    @Property(int, notify=copyChanged)
    def copyPercent(self):
        return self._last_progress

    @Property(bool, notify=busyChanged)
    def moving(self):
        return self.busy and self._action in ('move-file', 'split-move')

    @Property(str, notify=copyChanged)
    def copyMessage(self):
        return self._copy_message

    @Property(bool, notify=busyChanged)
    def copying(self):
        return self.busy and self._action in ('copy-file', 'move-file', 'copy-batch', 'copy-folder', 'split-copy', 'split-move')

    @Property(bool, notify=copyChanged)
    def copyCancelPending(self):
        return self._copy_cancel.is_set()

    @Property(bool, notify=snapshotChanged)
    def copyDestinationReady(self):
        return bool(self._tab.snapshot.get('directoryIdentity'))

    def _set_copy_message(self, message):
        self._copy_message = message
        self.copyChanged.emit()

    def _clear_transfer_approval(self):
        self._transfer_approval = None
        self._between_approval = None
        self.dismissCopyRecovery()

    def _clear_split_recovery(self):
        if self._copy_recovery is not None and self._copy_recovery.from_right is not None:
            self.dismissCopyRecovery()

    def _queue_copy_recovery(self, kind, plan):
        # Preserve the original destination across the mandatory rescan.
        self._queued_recovery = _CopyRecovery(kind, plan, self._tab.snapshot)

    def _recovery_current(self, recovery):
        if not self._selection_idle() or self.copySelectionMode:
            return False
        destination = (self._split if recovery.from_right is False else self._tab).snapshot
        if (destination['path'] != recovery.destination
                or destination.get('directoryIdentity') != recovery.directory_id):
            return False
        if recovery.kind == 'batch':
            return self._copy_source is None
        source = recovery.plan.items[0].path
        target = os.path.join(recovery.destination, os.path.basename(source))
        if target in destination['selectionIdentities']:
            return False
        if recovery.from_right is None:
            return self._cut_mode and self._copy_source is recovery.plan
        pane = self._split if recovery.from_right else self._tab
        rows = self._split_rows if recovery.from_right else self._rows
        try:
            return make_plan(pane.snapshot, rows, (source,)) == recovery.plan
        except ValueError:
            return False

    def _offer_copy_recovery(self, recovery):
        if self._recovery_current(recovery):
            self._copy_recovery = recovery
            self.copyChanged.emit()

    @Property('QVariantMap', notify=copyChanged)
    def copyRecovery(self):
        recovery = self._copy_recovery
        if recovery is None:
            return {}
        items = recovery.plan.items
        result = dict(kind=recovery.kind, source=items[0].path, destination=recovery.destination,
                      count=len(items), split=recovery.from_right is not None)
        if recovery.kind == 'batch':
            result['names'] = [os.path.basename(item.path) for item in items]
        return result

    @Slot(result=bool)
    def dismissCopyRecovery(self):
        if self._copy_recovery is None:
            return False
        self._copy_recovery = self._recovery_approval = None
        self.copyChanged.emit()
        return True

    @Slot(result=str)
    def prepareCopyRecovery(self):
        recovery = self._copy_recovery
        self._recovery_approval = None
        if recovery is None or not self._recovery_current(recovery):
            return ''
        token = uuid4().hex
        self._recovery_approval = (token, recovery, self._tab, self._tab.snapshot, self._split.snapshot)
        return token

    @Slot(str)
    def cancelCopyRecovery(self, token):
        if self._recovery_approval is not None and self._recovery_approval[0] == token:
            self._recovery_approval = None

    @Slot(str, result=bool)
    def confirmCopyRecovery(self, token):
        pending = self._recovery_approval
        if pending is None or pending[0] != token:
            return False
        self._recovery_approval = None
        _, recovery, tab, left, right = pending
        if (self._copy_recovery is not recovery or self._tab is not tab or self._tab.snapshot is not left
                or (recovery.from_right is not None and self._split.snapshot is not right)
                or not self._recovery_current(recovery)):
            self.dismissCopyRecovery()
            return False
        # The normal workers recheck the source and destination identities and
        # publish without replacement. Neither path can move or unlink a source.
        self._copy_recovery = None
        if recovery.from_right is not None:
            return self._begin_between(False, recovery.plan, left, right, recovery.from_right)
        return self._begin_transfer(False, recovery_plan=recovery.plan)

    @Property(bool, notify=copySelectionChanged)
    def copySelectionMode(self):
        return self._copy_selection is not None

    @Property('QStringList', notify=copySelectionChanged)
    def copySelectionPaths(self):
        return list(self._copy_selection.paths) if self._copy_selection else []

    def _reset_copy_selection(self):
        if self._copy_selection is not None:
            self._copy_selection = None
            self.copySelectionChanged.emit()

    def _selection_idle(self):
        return (not self._closed and not self.busy and not self.previewBusy and not self._preview and not self._compat_target
                and self.copyDestinationReady)

    @Slot(bool, result=bool)
    def setCopySelectionMode(self, enabled):
        if not enabled:
            self._reset_copy_selection()
            return True
        if not self._selection_idle():
            return False
        if self._copy_selection is None:
            self._clear_transfer_approval()
            self._copy_selection = CopySelection(self._tab.snapshot, self._rows)
            self.copySelectionChanged.emit()
        return True

    @Slot(str, result=bool)
    def copySelectionEligible(self, path):
        return self._copy_selection is not None and path in self._copy_selection.allowed

    @Slot(str, result=bool)
    def toggleCopySelection(self, path):
        if not self._selection_idle() or self._copy_selection is None:
            return False
        if not self._copy_selection.toggle(path):
            self._set_copy_message('일반 파일 최대 100개 또는 폴더 하나를 선택하세요.')
            return False
        self.copySelectionChanged.emit()
        return True

    @Slot(result=bool)
    def selectAllCopyFiles(self):
        if not self.setCopySelectionMode(True):
            return False
        if not self._copy_selection.select_all_files():
            self._set_copy_message('표시된 일반 파일이 없거나 100개를 넘습니다. 검색하거나 일부를 선택하세요.')
            return False
        self.copySelectionChanged.emit()
        return True

    def _capture_plan(self, paths, cut):
        if not self._selection_idle():
            return False
        try:
            plan = make_plan(self._tab.snapshot, self._rows, paths)
        except ValueError:
            return False
        if cut and plan.kind != 'file':
            return False
        self._clear_transfer_approval()
        self._copy_source = plan
        self._cut_mode = cut
        self._reset_copy_selection()
        self._set_copy_message('이동할 파일을 선택했습니다. 대상 폴더에서 붙여넣으세요.' if cut else
                               '복사 대상을 선택했습니다. 대상 폴더에서 붙여넣으세요.')
        return True

    @Slot(result=bool)
    def copySelected(self):
        return self._copy_selection is not None and self._capture_plan(self._copy_selection.paths, False)

    def _select_transfer(self, path, cut):
        if self.copySelectionMode:
            return False
        return self._capture_plan((path,), cut)

    @Slot(str, result=bool)
    def copyEntry(self, path):
        return self._select_transfer(path, False)

    @Slot(str, result=bool)
    def cutEntry(self, path):
        return self._select_transfer(path, True)

    def _transfer_ready(self):
        return (not self._closed and not self.busy and not self.previewBusy and not self._preview and not self._compat_target
                and self._copy_source is not None and self.copyDestinationReady and not self.copySelectionMode)

    @Property(bool, notify=copyChanged)
    def singleCopyStaged(self):
        return self._copy_source is not None and self._copy_source.kind == 'file' and not self._cut_mode

    @Slot(result=bool)
    def clearCopy(self):
        if self._closed or self.busy or self._copy_source is None:
            return False
        cut = self._cut_mode
        self._copy_source = None
        self._cut_mode = False
        self._clear_transfer_approval()
        self._set_copy_message('이동 선택을 해제했습니다.' if cut else '복사 선택을 해제했습니다.')
        return True

    def _prepare_transfer(self, move):
        self._clear_transfer_approval()
        if not self._transfer_ready() or self._cut_mode != move or self._copy_source.kind != 'file':
            return ''
        token = uuid4().hex
        self._transfer_approval = (
            token, move, self._copy_source, self._tab, self._tab.snapshot, self.currentPath
        )
        return token

    def _confirm_transfer(self, token, move, paths=None):
        pending = self._transfer_approval
        if pending is not None and pending[:2] == (token, move):
            _, _, plan, tab, snapshot, destination = pending
            self._clear_transfer_approval()
            if (self._transfer_ready() and self._cut_mode == move and self._copy_source is plan
                    and self._tab is tab and self._tab.snapshot is snapshot
                    and self.currentPath == destination
                    and (paths is None or paths == (plan.items[0].path, destination))):
                return self._begin_transfer(move)
        self._set_copy_message('대상 폴더가 바뀌었습니다. 다시 확인하세요.' if move else
                               '복사 원본 또는 대상 폴더가 바뀌었습니다. 다시 확인하세요.')
        return False

    @Slot(result=str)
    def prepareMove(self):
        return self._prepare_transfer(True)

    @Slot()
    def cancelMoveApproval(self):
        if self._transfer_approval is not None and self._transfer_approval[1]:
            self._clear_transfer_approval()

    @Slot(str, result=bool)
    def confirmMove(self, token):
        return self._confirm_transfer(token, True)

    @Slot(result=str)
    def prepareCopy(self):
        return self._prepare_transfer(False)

    @Slot(str)
    def cancelCopyApproval(self, token):
        if self._transfer_approval is not None and self._transfer_approval[:2] == (token, False):
            self._clear_transfer_approval()

    @Slot(str, str, str, result=bool)
    def confirmCopy(self, token, source, destination):
        return self._confirm_transfer(token, False, (source, destination))

    @Slot(result=bool)
    def pasteEntry(self):
        if not self._transfer_ready() or self._cut_mode:
            return False
        return self._begin_transfer(False)

    def _begin_transfer(self, move, *, recovery_plan=None):
        self._clear_transfer_approval()
        self._invalidate_auto_refresh()
        plan = self._copy_source if recovery_plan is None else recovery_plan
        if recovery_plan is not None:
            # Batch completion needs the exact plan to identify untouched items.
            self._copy_source = plan if plan.kind == 'batch' else None
            self._cut_mode = False
        item = plan.items[0]
        self._copy_cancel = Event()
        self._copy_progress = None if move else CopyProgress(plan.total)
        self._last_progress = -1 if plan.kind == 'folder' else 0
        self._action = 'move-file' if move else 'copy-' + plan.kind
        destination_id = self._tab.snapshot['directoryIdentity']
        if move:
            self._future = self._submit_foreground(move_file, item.path, item.entry, plan.parent_id,
                                             self.currentPath, destination_id, self._copy_cancel)
        elif plan.kind == 'folder':
            self._future = self._submit_foreground(copy_folder, item.path, item.entry, self.currentPath,
                                             destination_id, self._copy_cancel, self._copy_progress.report)
        elif plan.kind == 'batch':
            batch = tuple(BatchItem(entry.path, entry.expected) for entry in plan.items)
            self._future = self._submit_foreground(copy_batch, batch, self.currentPath, destination_id,
                                             self._copy_cancel, self._copy_progress.report,
                                             source_directory=plan.parent_id)
        else:
            self._future = self._submit_foreground(copy_file, item.path, item.expected, self.currentPath,
                                             destination_id, self._copy_cancel, self._copy_progress.update,
                                             source_directory=plan.parent_id)
        self._set_copy_message('파일을 이동하는 중…' if move else
                               '폴더를 복사하는 중…' if plan.kind == 'folder' else
                               '%s개 파일을 복사하는 중…' % len(plan.items) if plan.kind == 'batch' else
                               '파일을 복사하는 중…')
        self.busyChanged.emit()
        if self._copy_progress is not None:
            self._poll.start()
        self._completion.watch(self._future)
        return True

    @Slot()
    def cancelCopy(self):
        if self.copying and not self.copyCancelPending:
            self._copy_cancel.set()
            self._set_copy_message('이동 취소를 요청했습니다…' if self.moving else '복사 취소를 요청했습니다…')

    def _finish_copy(self, future):
        move = self._action == 'move-file'
        folder = self._action == 'copy-folder'
        cancelled = self._copy_cancel.is_set()
        self._copy_cancel.clear()
        self._copy_progress = None
        try:
            clean = future.result()
        except WorkerStartError:
            self._set_copy_message('파일 작업을 시작하지 못했습니다. 다시 시도하세요.')
        except CopyCancelled:
            self._set_copy_message('이동을 취소했습니다.' if move else '복사를 취소했습니다. 원본은 그대로입니다.')
        except FileExistsError:
            self._set_copy_message('같은 이름이 이미 있습니다. 덮어쓰지 않았습니다.')
        except (OSError, ValueError, RuntimeError) as error:
            if move and isinstance(error, CrossDeviceMove) and not cancelled:
                self._queue_copy_recovery('move', self._copy_source)
            self._set_copy_message(_transfer_problem(
                error, '작업 상태를 확인하지 못했습니다. 파일 상태, 권한 및 저장소를 확인하세요.', move=move))
        else:
            if move:
                self._copy_source = None
                self._cut_mode = False
                self._set_copy_message('파일을 이동했습니다.' if clean else
                                       '파일을 이동했지만 저장 동기화 확인이 필요합니다.')
            else:
                self._last_progress = 100
                self._set_copy_message(('폴더를 복사했습니다.' if clean else
                                        '폴더를 복사했지만 저장 동기화 또는 임시 데이터 정리를 확인하세요.') if folder else
                                       ('파일을 복사했습니다.' if clean else
                                        '파일을 복사했지만 저장 동기화 또는 임시 데이터 정리 확인이 필요합니다.'))
        self._refresh_after_operation()

    def _finish_batch_copy(self, future):
        self._copy_cancel.clear()
        self._copy_progress = None
        # Never repeat a partly completed plan implicitly.
        plan = self._copy_source
        self._copy_source = None
        self._cut_mode = False
        try:
            result = future.result()
            labels = {'complete': '복사 완료', 'cancelled': '복사 취소',
                      'collision': '이름 충돌로 중단 (덮어쓰지 않음)',
                      'check-required': '파일 상태 확인 필요',
                      'cleanup-warning': '저장 동기화 또는 임시 데이터 정리 확인 필요'}
            label = labels.get(result.status, '일괄 복사 상태 확인 필요')
            if result.status == 'check-required' and result.error_number in _TRANSFER_STORAGE_ERRORS:
                label = _TRANSFER_STORAGE_ERRORS[result.error_number] + ' ' + label
            message = '%s · 완료 %s개 · 미시도 %s개' % (
                label, len(result.completed), len(result.unattempted))
            if result.stopped is not None:
                message += ' · 중단 항목 1개'
            if result.status == 'complete':
                self._last_progress = 100
            remaining = remaining_batch_plan(plan, result)
            if remaining is not None:
                self._queue_copy_recovery('batch', remaining)
        except WorkerStartError:
            message = '일괄 복사를 시작하지 못했습니다. 다시 선택하고 시도하세요.'
        except (OSError, ValueError, RuntimeError) as error:
            message = _transfer_problem(error, '일괄 복사 상태를 확인하지 못했습니다. 대상 폴더를 다시 확인하세요.')
        self._set_copy_message(message)
        self._refresh_after_operation()

    @Slot(str)
    def activateEntry(self, path):
        # Only a currently visible directory can trigger entry navigation.
        if not self.busy and any(row['path'] == path and row['kind'] == 'directory'
                                 for row in self._rows):
            self._start(path)

    @Slot(result=bool)
    def copySelectedPaths(self):
        if not self._selection_idle() or self._copy_selection is None:
            return False
        try:
            text = selection_path_text(self._tab.snapshot, self._rows, self._copy_selection.paths)
        except ValueError:
            return False
        QGuiApplication.clipboard().setText(text)
        return True

    @Slot(str, result=bool)
    def copyEntryPath(self, path):
        if self.busy or not path:
            return False
        if path != self.currentPath and not any(row['path'] == path for row in self._rows):
            return False
        QGuiApplication.clipboard().setText(path)
        return True

    @Property(int, notify=thumbnailsChanged)
    def thumbnailEpoch(self):
        return self._thumbnail_epoch

    def _thumbnail_changed(self):
        self._thumbnail_epoch = (self._thumbnail_epoch + 1) % 2147483647
        self.thumbnailsChanged.emit()

    @Slot(str, result=str)
    def thumbnailSource(self, path):
        return self._thumbnail_window.source(path)

    @Slot()
    def suspendThumbnails(self):
        self._thumbnail_paused = True
        had_visible = bool(self._thumbnail_window.visible)
        self._thumbnail_window.reset()
        if had_visible:
            self._thumbnail_changed()

    def _thumbnail_snapshot_changed(self):
        if not self._preserve_refresh_thumbnails:
            self.suspendThumbnails()
            return
        # The viewport may move when rows are inserted. Retain only already
        # visible, still-current identities; wait for the next viewport range
        # before starting another job.
        self._thumbnail_paused = True
        if self._thumbnail_window.retain_current(self._tab.snapshot.get('identities', {})):
            self._thumbnail_changed()

    def _thumbnail_busy_changed(self):
        if self.busy:
            self.suspendThumbnails()

    @Slot()
    def pauseThumbnailRequests(self):
        # Keep displayed cells during a flick, but stop starting new jobs.
        self._thumbnail_paused = True

    @Slot(int, int, bool)
    def setThumbnailRange(self, first, last, allow_work):
        # QML supplies viewport indices, not arbitrary file paths. Bound the
        # requested slice even if called outside the normal viewport logic.
        if (self._closed or self.busy or not self.gridMode or self.previewBusy
                or self._preview_request or first < 0 or last <= first):
            self.suspendThumbnails()
            return
        self._thumbnail_paused = not allow_work
        identities = self._tab.snapshot.get('identities', {})
        keys = [(row['path'], identities[row['path']])
                for row in self._rows[first:min(last, first + MAX_VISIBLE)]
                if row['kind'] == 'file' and row['previewKind'] in ('image', 'blend')
                and row['path'] in identities]
        if self._thumbnail_window.set_visible(keys):
            self._thumbnail_changed()
        self._pump_thumbnail()

    def _pump_thumbnail(self):
        if (self._closed or self.busy or self.previewBusy or self._preview_request
                or not self.gridMode or self._thumbnail_paused or self._thumbnail_future is not None):
            return
        self._thumbnail_pool, self._thumbnail_job, self._thumbnail_future = submit_thumbnail(
            self._thumbnail_window, self._thumbnail_pool, self._thumbnail_cache.load, load_thumbnail)
        if self._thumbnail_future is None:
            return
        owner_ref = ref(self)

        def ready(_future):
            # Do not retain the window in a worker callback or touch its
            # models. A close/destruction may race with the completion.
            owner = owner_ref()
            if owner is not None and not owner._closed:
                try:
                    owner._thumbnail_ready.emit()
                except RuntimeError:
                    # The underlying QObject was deleted during shutdown.
                    pass

        self._thumbnail_future.add_done_callback(ready)

    @Slot()
    def _finish_thumbnail(self):
        if self._closed or self._thumbnail_future is None or not self._thumbnail_future.done():
            return
        future, self._thumbnail_future = self._thumbnail_future, None
        job, self._thumbnail_job = self._thumbnail_job, None
        try:
            source = future.result().get('source', '')
        except (OSError, ValueError, RuntimeError):
            source = ''
        if self._thumbnail_window.finish(job, source, verify=verify_path_identity):
            self._thumbnail_changed()
        self._pump_thumbnail()

    @Property('QVariantMap', notify=previewChanged)
    def preview(self):
        return self._preview

    @Property(bool, notify=previewChanged)
    def previewBusy(self):
        return self._preview_future is not None

    def _cancel_properties_on_snapshot(self):
        if self._preview_properties and self._preview_request is not None:
            self.cancelPreview()

    @Slot(str, result=bool)
    def requestProperties(self, path):
        if not self._selection_idle() or self.copySelectionMode:
            return False
        if path != self.currentPath and not any(
                row['path'] == path and row['kind'] in ('file', 'directory') for row in self._rows):
            return False
        expected = self._tab.snapshot.get('propertyIdentities', {}).get(path)
        if expected is None:
            return False
        self._invalidate_auto_refresh()
        self.suspendThumbnails()
        self._preview_properties = True
        self._preview_request = (path, expected)
        self._preview_cancel = Event()
        self._preview = {'kind': 'loading', 'name': Path(path).name or path}
        self._preview_future = self._submit_preview(inspect_entry, path, expected, self._preview_cancel)
        self.previewChanged.emit()
        self._preview_completion.watch(self._preview_future)
        return True

    @Slot(str, result=bool)
    def requestPreview(self, path):
        if (self.copySelectionMode or self._closed or self.busy or self.previewBusy or self._compat_target
                or (self._preview_properties and self._preview_request is not None)):
            return False
        row = next((row for row in self._rows
                    if row['path'] == path and row['kind'] == 'file' and row['previewKind']), None)
        expected = self._tab.snapshot.get('identities', {}).get(path)
        if row is None or expected is None:
            return False
        self._invalidate_auto_refresh()
        self.suspendThumbnails()
        self._preview_request = (path, expected)
        self._preview_properties = False
        self._preview_fast = None
        self._preview = {'kind': 'loading', 'name': row['name']}
        self._preview_cancel = Event()
        owner_ref, request = ref(self), self._preview_request

        def publish(result):
            owner = owner_ref()
            if owner is not None and not owner._closed:
                try:
                    owner._preview_progress_ready.emit(request, result)
                except RuntimeError:
                    pass  # QObject was deleted while the worker unwound.

        self._preview_future = self._submit_preview(
            preview_with_alternatives, self._preview_cache.load, path, expected, load_preview,
            publish=publish,
            cancelled=self._preview_cancel.is_set)
        self.previewChanged.emit()
        self._preview_completion.watch(self._preview_future)
        return True

    @Slot(str, result='QVariantMap')
    def previewUnavailable(self, path):
        """Error result for a listed file whose format has no preview.

        Same shape as a failed preview (kind/name/code/message/openWith), with
        installed alternatives from desktop entries. Nothing is launched; the
        first call scans the applications folders, later calls use a cache.
        """
        row = next((row for row in self._rows
                    if row['path'] == path and row['kind'] == 'file' and not row['previewKind']), None)
        if self._closed or row is None:
            return {}
        return preview_failure(row['name'], PreviewError('unsupported', 'unsupported preview'),
                               open_with=open_with_candidates(path))

    @Slot(object, object)
    def _apply_preview_progress(self, request, result):
        if (self._closed or request is not self._preview_request or self._preview_properties
                or self._preview_future is None or self._preview_channel is not None
                or self._preview_cancel is None or self._preview_cancel.is_set()):
            return
        try:
            displayed = preview_for_display(*request, result)
        except (OSError, ValueError, RuntimeError):
            return
        self._preview_fast = displayed
        self._preview = dict(displayed, refining=True)
        self.previewChanged.emit()

    @Slot(str, result=bool)
    def requestPreviewQuality(self, mode):
        if (mode not in ('fast', 'refined') or self._closed or self.busy or self.previewBusy
                or self._preview_request is None or not self._preview.get('refinedSource')):
            return False
        try:
            with verified_file(*self._preview_request):
                pass
        except (OSError, ValueError, RuntimeError):
            self._preview = {'kind': 'error', 'name': self._preview.get('name', ''),
                             'message': '파일이 변경됐거나 읽을 수 없습니다. 새로고침 후 다시 확인하세요.'}
            self.previewChanged.emit()
            return False
        self._preview['qualityMode'] = mode
        self._preview['channelMode'] = 'rgba'
        self._preview.pop('channelSource', None)
        self._preview.pop('channelError', None)
        self.previewChanged.emit()
        return True

    @Slot(str, result=bool)
    def requestPreviewChannel(self, mode):
        if (self._closed or self.busy or self.previewBusy or self._preview_request is None
                or self._preview.get('kind') != 'image' or self._preview.get('blendVersion')
                or mode not in ('rgba', 'r', 'g', 'b', 'a')):
            return False
        self._preview_channel = mode
        self._preview_cancel = Event()
        source = (self._preview.get('refinedSource', self._preview['source'])
                  if self._preview.get('qualityMode') != 'fast' else self._preview['source'])
        self._preview_future = self._submit_preview(
            self._preview_cache.load_channel, *self._preview_request, source,
            mode, load_preview_channel, cancelled=self._preview_cancel.is_set)
        self.previewChanged.emit()
        self._preview_completion.watch(self._preview_future)
        return True

    def _finish_preview_channel(self, future, mode):
        path, expected = self._preview_request
        name = self._preview['name']
        try:
            # The model receives the result later than the worker's last check.
            verify_path_identity(path, expected)
            source = future.result()
        except (OSError, PreviewPathChanged):
            self._preview = {'kind': 'error', 'name': name,
                             'message': '파일이 변경됐거나 읽을 수 없습니다. 새로고침 후 다시 확인하세요.'}
        except (ValueError, RuntimeError):
            self._preview['channelError'] = '채널을 표시할 수 없습니다.'
        else:
            self._preview['channelMode'] = mode
            self._preview['channelSource'] = source
            self._preview.pop('channelError', None)

    def _finish_preview(self):
        if self._preview_future is None or not self._preview_future.done():
            return
        future, self._preview_future = self._preview_future, None
        self._preview_cancel = None
        mode, self._preview_channel = self._preview_channel, None
        if self._preview_request is not None and not self._closed:
            if mode is not None:
                self._finish_preview_channel(future, mode)
                self.previewChanged.emit()
                return
            path, expected = self._preview_request
            name = self._preview['name']
            try:
                result = future.result()
                if self._preview_properties:
                    current = property_identity(os.lstat(path))
                    if current != expected:
                        if (result['kind'] != 'directory' or current[:2] != expected[:2]
                                or stat.S_IFMT(current[2]) != stat.S_IFMT(expected[2])):
                            raise ValueError('entry changed before delivery')
                        result = dict(result, changed=True, partial=True)
                    self._preview = dict(result, name=name)
                else:
                    displayed = preview_for_display(path, expected, result)
                    if self._preview_fast is not None:
                        self._preview = dict(self._preview_fast,
                                             imageInfo=displayed.get('imageInfo', {}))
                        if displayed['source'] != self._preview['source']:
                            self._preview['refinedSource'] = displayed['source']
                    else:
                        self._preview = displayed
            except WorkerStartError:
                self._preview = {'kind': 'error', 'name': name,
                                 'message': '미리보기 작업을 시작하지 못했습니다. 다시 시도하세요.'}
            except (OSError, ValueError, RuntimeError, OverflowError) as error:
                # Refinement may fail after a valid fast image. Retain it only
                # while the originally requested file is still readable/current.
                usable_fast = self._preview_fast is not None and not self._preview_properties
                if usable_fast:
                    try:
                        with verified_file(path, expected):
                            pass
                    except (OSError, ValueError, RuntimeError):
                        usable_fast = False
                if usable_fast:
                    self._preview = dict(self._preview_fast, refinementFailed=True)
                elif self._preview_properties:
                    self._preview = {'kind': 'error', 'name': name,
                                     'message': ('BLEND 썸네일이 없거나 파일이 변경되었거나 압축/크기 제한 또는 읽기 오류로 미리 볼 수 없습니다.'
                                                 if Path(name).suffix.casefold() == '.blend' else
                                                 '파일이 변경됐거나 형식·크기 제한 또는 읽기 오류로 미리 볼 수 없습니다.')}
                else:
                    # Distinct code and message, plus installed alternatives
                    # recorded by the worker. Nothing is launched from here.
                    self._preview = preview_failure(name, error)
        self.previewChanged.emit()

    @Slot()
    def stopPreviewWork(self):
        self._preview_request = None
        self._preview_fast = None
        if self._preview_cancel is not None:
            self._preview_cancel.set()

    @Slot()
    def cancelPreview(self):
        # Keep the painted contents through modal exit, but retire worker delivery
        # as soon as dismissal starts.
        self.stopPreviewWork()
        if self._preview:
            self._preview = {}
            self.previewChanged.emit()
        # Keep the in-flight future until it finishes; no unbounded queue.

    @Slot()
    def closeBrowser(self):
        if not self._closed:
            self._closed = True
            self.cancelOpenWith()
            # Reap only our transient helper on teardown, not the chosen application.
            for call in self.findChildren(OpenWithCall):
                if call.state() != OpenWithCall.ProcessState.NotRunning:
                    call.kill()
                    call.waitForFinished(100)
            self._open_with_call = None
            self._completion.close()
            self._preview_completion.close()
            self._auto_completion.close()
            self._poll.stop()
            self._compat_poll.stop()
            if self._compat_process is not None:
                self._compat_process.poll()
            self.cancelCompat()
            self._refresh_delay.stop()
            self._refresh.reset('')
            self._close_write_watch()
            watched = self._watcher.directories()
            if watched:
                self._watcher.removePaths(watched)
            self.suspendThumbnails()
            self.cancelPreview()
            self._preview_cache.close()
            self._thumbnail_cache.close()
            self._copy_cancel.set()
            self._trash_batch_cancel.set()
            self._pool.shutdown(wait=False, cancel_futures=True)
            self._refresh_pool.shutdown(wait=False, cancel_futures=True)
            self._preview_pool.shutdown(wait=False, cancel_futures=True)
            self._thumbnail_pool.shutdown(wait=False, cancel_futures=True)

    def wait_for_scan(self):
        self.closeBrowser()
        self._pool.shutdown(wait=True)
        self._refresh_pool.shutdown(wait=True)
        self._preview_pool.shutdown(wait=True)
        self._thumbnail_pool.shutdown(wait=True)


def _unchanged_after_split_move(staged, moved, destination, refreshed):
    """Keep only disjoint files witnessed again, never a write approval."""
    # Neither a folder's descendants nor an off-pane source can be verified
    # from the two scans. An alias of the moved inode is also related, even
    # on a collision where both old paths may still be visible.
    if (staged is None or staged.kind not in ('file', 'batch')
            or any(snapshot is None for snapshot in refreshed)):
        return False
    target = os.path.join(destination, os.path.basename(moved.path))
    for snapshot in refreshed:
        if snapshot['directoryIdentity'] == staged.parent_id:
            return all(item.path not in (moved.path, target)
                       and item.entry[:2] != moved.entry[:2]
                       and snapshot['mutationIdentities'].get(item.path) == item.entry
                       and snapshot['identities'].get(item.path) == item.expected
                       for item in staged.items)
    return False
