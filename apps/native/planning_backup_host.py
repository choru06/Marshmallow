"""Shared asynchronous Qt adapter for explicit planning backup operations."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
import sqlite3
from threading import Event

from PySide6.QtCore import QObject, Property, Signal, Slot, QUrl

from .planning_backup import (STORES, PlanningCancelled, inspect_backup,
                              export_backup, restore_backup)
from .notes_store import NotesError
from .future_delivery import FutureDelivery


def _work(kind, store_path, action, path, expected, cancel):
    if cancel.is_set():
        raise PlanningCancelled('cancelled')
    if action == 'inspect':
        return inspect_backup(kind, path, cancel=cancel)
    with closing(STORES[kind](store_path)) as store:
        if action == 'export':
            return export_backup(kind, store, path, cancel=cancel)
        return restore_backup(kind, store, path, cancel=cancel, expected=expected)


class PlanningBackupHost(QObject):
    changed = Signal()
    restored = Signal()

    def __init__(self, kind, store_path, parent=None):
        super().__init__(parent)
        self._kind = kind
        self._path = Path(store_path) if store_path is not None else None
        self._pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix='planning-backup')
        self._future = None
        self._cancel = Event()
        self._job = None
        self._preview = None
        self._status = ''
        self._closed = False
        self._completion = FutureDelivery(self, self._finish)

    @Property(bool, notify=changed)
    def busy(self):
        return self._future is not None

    @Property(bool, notify=changed)
    def available(self):
        return self._path is not None and not self._closed

    @Property(str, notify=changed)
    def status(self):
        return self._status

    @Property('QVariantMap', notify=changed)
    def preview(self):
        if self._preview is None:
            return {}
        path, summary = self._preview
        return dict(name=path.name, count=summary['count'])

    def _local(self, url):
        if not url.isLocalFile() or url.host() or url.hasQuery() or url.hasFragment():
            raise ValueError('invalid-path')
        path = Path(url.toLocalFile())
        if not path.is_absolute() or path.suffix.lower() != '.jsonl':
            raise ValueError('invalid-path')
        return path

    def _start(self, action, path, expected=None):
        if self.busy or not self.available:
            return False
        self._preview = None
        self._cancel = Event()
        try:
            future = self._pool.submit(_work, self._kind, self._path, action,
                                       path, expected, self._cancel)
        except (OSError, RuntimeError):
            # submit may have queued a restore before its worker failed to
            # start. Retire that queue; never replay an unaccepted operation.
            self._cancel.set()
            self._pool.shutdown(wait=False, cancel_futures=True)
            self._pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix='planning-backup')
            self._status = '백업 작업을 시작하지 못했습니다. 다시 시도하세요.'
            self.changed.emit()
            return False
        self._job = (action, path)
        self._future = future
        self._status = {'inspect': '백업 파일을 검증하는 중입니다.',
                        'export': '백업을 저장하는 중입니다.',
                        'restore': '검증된 항목을 복원하는 중입니다.'}[action]
        self._completion.watch(future)
        self.changed.emit()
        return True

    def _select(self, action, url):
        if self.busy or not self.available:
            return False
        try:
            return self._start(action, self._local(url))
        except (OSError, ValueError):
            self._preview = None
            self._status = '로컬 JSONL 파일을 선택하세요.'
            self.changed.emit()
            return False

    @Slot(QUrl, result=bool)
    def inspectFile(self, url):
        return self._select('inspect', url)

    @Slot(QUrl, result=bool)
    def exportFile(self, url):
        return self._select('export', url)

    @Slot(result=bool)
    def restoreInspected(self):
        if self.busy or self._preview is None or not self.available:
            return False
        path, expected = self._preview
        return self._start('restore', path, expected)

    @Slot()
    def cancel(self):
        if self.busy and self._job is not None:
            self._cancel.set()
            self._status = '취소 요청 중입니다. 이미 완료된 작업은 유지됩니다.'
            self.changed.emit()

    @Slot()
    def reset(self):
        if not self.busy:
            self._preview = None
            self._status = ''
            self.changed.emit()

    def _finish(self):
        if not self.busy or self._job is None or not self._future.done():
            return
        future = self._future
        action, path = self._job
        self._job = None
        did_restore = False
        try:
            value = future.result()
            if action == 'inspect':
                # Inspection has no durable side effect. A cancellation before
                # the result is presented must never authorize a restore.
                if self._cancel.is_set():
                    raise PlanningCancelled('cancelled')
                self._preview = (path, value)
                self._status = f"{value['count']}개 항목의 형식과 체크섬을 확인했습니다."
            elif action == 'export':
                self._status = f'{value}개 항목을 새 백업에 저장했습니다.'
            else:
                conflicts = value['conflicts']
                self._status = (f"{value['added']}개 추가 · 동일 {value['skipped'] - conflicts}개 · "
                                f"내용/버전 충돌 {conflicts}개 (기존 항목 유지)")
                did_restore = True
        except PlanningCancelled:
            self._status = '작업을 취소했습니다. 기존 데이터는 유지됩니다.'
        except FileExistsError:
            self._status = '같은 이름의 파일이 있습니다. 기존 파일은 변경하지 않았습니다.'
        except NotesError as error:
            self._status = ('파일은 공개됐지만 저장 완료를 확인하지 못했습니다. 저장 위치를 확인하세요.'
                            if error.code == 'export-sync-failed' else '백업 또는 저장소를 확인하세요.')
        except (OSError, ValueError, sqlite3.Error, OverflowError):
            self._status = '백업이 변경됐거나 형식, 용량 또는 저장소에 문제가 있습니다. 다시 검사하세요.'
        # The durable restore must refresh the parent view before the idle
        # notification admits another operation. Synchronous observers can
        # close the adapter, but cannot claim its completed worker lane.
        if did_restore:
            self.restored.emit()
        if self._future is not future:
            return
        self._future = None
        self.changed.emit()

    def close(self):
        if self._closed:
            return
        self._closed = True
        self._completion.close()
        self._cancel.set()
        self._pool.shutdown(wait=True, cancel_futures=True)
        self._future = None
        self._job = None
        self._preview = None
        self.changed.emit()
