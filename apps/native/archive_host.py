"""Explicit local archive jobs; never overwrite an existing target."""
from concurrent.futures import ThreadPoolExecutor
import errno
from pathlib import Path
from threading import Event, Lock
import zipfile
from PySide6.QtCore import Property, Signal, Slot, QTimer, QUrl
from .host import AppHost
from .future_delivery import FutureDelivery
from .archive_catalog import capture, inspect_zip, verify_zip, output_name
from .archive_errors import ARCHIVE_MESSAGES, LEFT_BY_JOB, archive_failure, unsupported_format, with_open_with
from .archive_fs import CopyCancelled
from .archive_zip import create_zip, extract_zip


_STORAGE_ERRORS = {
    errno.ENOSPC: '저장 공간이 부족합니다.',
    errno.EDQUOT: '저장 할당량을 초과했습니다.',
    errno.EFBIG: '파일 크기 제한을 초과했습니다.',
    errno.EROFS: '읽기 전용 저장소입니다.',
    errno.ENODEV: '저장 장치를 사용할 수 없습니다.',
    errno.ENXIO: '저장 장치를 사용할 수 없습니다.',
    errno.EIO: '저장소 입출력 오류가 발생했습니다.',
    errno.EACCES: '파일 접근 권한이 부족합니다.',
    errno.EPERM: '작업 권한이 부족합니다.',
}


def _storage_detail(kind, job, error):
    """A more specific sentence than the shared code's text, or ''."""
    if isinstance(error, FileExistsError):
        reason = '' if kind == 'operation' else '원본 파일을 확인하세요.'
    else:
        reason = _STORAGE_ERRORS.get(error.errno, '') if isinstance(error, OSError) else ''
    if not reason:
        return ''
    if kind == 'inspect':
        return f'ZIP 목록 검사 실패 · {reason}'
    if kind == 'verify':
        return f'ZIP 무결성 검사 실패 · {reason}'
    left = LEFT_BY_JOB.get(job, '결과를 확인하세요.')
    return f'{reason} {left} 자동 재시도하지 마세요.'


def local(url):
    if not url.isLocalFile() or url.host() or url.hasQuery() or url.hasFragment():
        raise ValueError('local path required')
    return url.toLocalFile()


class ArchiveHost(AppHost):
    archiveChanged = Signal()
    archiveCatalogChanged = Signal()

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._mode = 'create'
        self._source = ''
        self._expected = None
        self._destination = ''
        self._destination_id = None
        self._catalog = {}
        self._verified = False
        self._status = ''
        self._failure = None
        self._output = ''
        self._pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix='mallow-archive')
        self._future = None
        self._kind = ''
        self._closed = False
        self._cancel = Event()
        self._lock = Lock()
        self._progress = (0, 0)
        self._poll = QTimer(self)
        self._poll.setInterval(80)
        self._poll.timeout.connect(self._progress_tick)
        self._completion = FutureDelivery(self, self._finish)

    @Property(str, notify=archiveChanged)
    def archiveMode(self):
        return self._mode

    @Property(str, notify=archiveChanged)
    def archiveSource(self):
        return self._source

    @Property(str, notify=archiveChanged)
    def archiveDestination(self):
        return self._destination

    @Property('QVariantMap', notify=archiveCatalogChanged)
    def archiveCatalog(self):
        return self._catalog

    @Property(str, notify=archiveChanged)
    def archiveErrorCode(self):
        """Stable failure code of the last job or selection; empty otherwise."""
        return self._failure['code'] if self._failure else ''

    @Property(str, notify=archiveChanged)
    def archiveLeftover(self):
        """A path a failed job left behind (staging folder), or empty."""
        return self._failure['leftover'] if self._failure else ''

    @Property('QVariantMap', notify=archiveChanged)
    def archiveOpenWith(self):
        """Installed apps for the source's MIME type; nothing is launched here."""
        return self._failure['openWith'] if self._failure else {'mime': '', 'apps': []}

    @Property(bool, notify=archiveChanged)
    def archiveVerified(self):
        return self._verified

    @Slot(result=bool)
    def verifyArchive(self):
        if self._closed or self.archiveBusy or self._mode != 'extract' or self._expected is None:
            return False
        source, expected = self._source, self._expected
        self._verified = False
        return self._start('verify', with_open_with(
            lambda: verify_zip(source, expected, self._cancel, self._report), source))

    @Property(str, notify=archiveChanged)
    def archiveStatus(self):
        return self._status

    @Property(bool, notify=archiveChanged)
    def archiveBusy(self):
        return self._future is not None

    @Property(bool, notify=archiveChanged)
    def archiveReady(self):
        return (not self._closed and self._expected is not None
                and self._destination_id is not None and not self.archiveBusy)

    @Property(float, notify=archiveChanged)
    def archiveProgress(self):
        with self._lock:
            done, total = self._progress
        return min(0.99, done / total) if total else 0

    @Property(bool, notify=archiveChanged)
    def archiveDeterminate(self):
        with self._lock:
            return self._progress[1] > 0

    def _message(self, value, *, catalog_changed=False, failure=None):
        # Commit state before either synchronous observer can start a new job.
        self._status = value
        self._failure = failure
        if catalog_changed:
            self.archiveCatalogChanged.emit()
        if not self._closed:
            self.archiveChanged.emit()

    def _reset_source(self):
        had_catalog = bool(self._catalog)
        self._source = ''
        self._expected = None
        self._catalog = {}
        self._verified = False
        return had_catalog

    @Slot(str)
    def setArchiveMode(self, mode):
        if self._closed or self.archiveBusy or mode not in ('create', 'extract') or mode == self._mode:
            return
        self._mode = mode
        self._message('', catalog_changed=self._reset_source())

    @Slot(QUrl, result=bool)
    def chooseArchiveSource(self, url):
        if self._closed or self.archiveBusy:
            return False
        catalog_changed = self._reset_source()
        try:
            source = local(url)
            expected = capture(source, False if self._mode == 'extract' else None)
        except (OSError, ValueError):
            self._message('지원하는 로컬 파일 또는 폴더를 선택하세요.', catalog_changed=catalog_changed)
            return False
        if self._mode == 'extract' and Path(source).suffix.lower() != '.zip':
            # A readable non-ZIP file: say so and list installed alternatives.
            failure = unsupported_format(source)
            self._message(failure['message'], catalog_changed=catalog_changed, failure=failure)
            return False
        self._source = source
        if self._mode == 'create':
            self._expected = expected
            self._message('', catalog_changed=catalog_changed)
            return True
        return self._start('inspect', with_open_with(
            lambda: (expected, inspect_zip(source, expected, self._cancel)), source),
            catalog_changed=catalog_changed)

    @Slot(QUrl, result=bool)
    def chooseArchiveDestination(self, url):
        if self._closed or self.archiveBusy:
            return False
        self._destination = ''
        self._destination_id = None
        try:
            path = local(url)
            expected = capture(path, True)
        except (OSError, ValueError):
            self._message('일반 로컬 대상 폴더를 선택하세요.')
            return False
        self._destination, self._destination_id = path, expected
        self._message('')
        return True

    def _report(self, done, total):
        with self._lock:
            self._progress = (done, total)

    def _start(self, kind, work, *, catalog_changed=False):
        if self._closed or self.archiveBusy:
            return False
        self._cancel.clear()
        self._report(0, 0)
        try:
            future = self._pool.submit(work)
        except (OSError, RuntimeError):
            # A rejected submission can already be queued. Never let a later
            # request execute an archive creation/extraction the user saw fail.
            self._cancel.set()
            self._pool.shutdown(wait=False, cancel_futures=True)
            self._pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix='mallow-archive')
            self._message('압축 작업을 시작하지 못했습니다. 다시 시도하세요.', catalog_changed=catalog_changed)
            return False
        self._kind, self._future = kind, future
        self._poll.start()
        self._completion.watch(future)
        self._message('ZIP 목록 검사 중…' if kind == 'inspect' else 'ZIP 데이터 및 CRC 검사 중…' if kind == 'verify' else '작업 중… 완성된 결과만 공개합니다.',
                      catalog_changed=catalog_changed)
        return True

    @Slot(str, bool, result=bool)
    def runArchive(self, name, stored):
        if not self.archiveReady:
            return False
        create = self._mode == 'create'
        try:
            name = output_name(name, create)
        except (ValueError, UnicodeError):
            self._message('출력 이름을 확인하세요. 생성 파일은 .zip으로 끝나야 합니다.')
            return False
        source, expected = self._source, self._expected
        destination, dest_id = self._destination, self._destination_id
        args = (source, expected, destination, dest_id, name, self._cancel, self._report)
        self._output = str(Path(destination) / name)
        if create:
            return self._start('operation', lambda: create_zip(
                *args, compression=zipfile.ZIP_STORED if stored else zipfile.ZIP_DEFLATED))
        return self._start('operation', with_open_with(lambda: extract_zip(*args), source))

    @Slot()
    def cancelArchive(self):
        if self.archiveBusy:
            self._cancel.set()
            self._message('중단 요청… 이미 공개된 결과는 유지됩니다.')

    def _progress_tick(self):
        if self._future is not None and not self._future.done():
            self.archiveChanged.emit()

    def _finish(self):
        if self._closed or self._future is None or not self._future.done():
            return
        self._poll.stop()
        future, self._future = self._future, None
        kind, self._kind = self._kind, ''
        try:
            value = future.result()
            # Read-only results must not authorize extraction or claim a
            # verified CRC after cancellation; committed writes still count.
            if kind in ('inspect', 'verify') and self._cancel.is_set():
                raise CopyCancelled('cancelled')
            if kind == 'inspect':
                self._expected, self._catalog = value
                self._message('목록 검사 완료 · 실제 데이터 무결성은 해제할 때 확인합니다.', catalog_changed=True)
            elif kind == 'verify':
                self._verified = True
                self._message(f'{value}개 항목 검사 완료 · 파일을 추출하지 않았습니다.')
            elif value:
                self._message('작업 완료')
            else:
                # Published but unconfirmed: the complete output stays in place.
                self._message(ARCHIVE_MESSAGES['unverified'], failure={
                    'code': 'unverified', 'message': ARCHIVE_MESSAGES['unverified'],
                    'leftover': self._output, 'openWith': {'mime': '', 'apps': []}})
        except Exception as error:
            # Cancellation and an existing target keep their historical text.
            job = 'read' if kind in ('inspect', 'verify') else 'extract' if self._mode == 'extract' else ''
            failure = archive_failure(error, job=job)
            if not failure['leftover']:
                failure['message'] = _storage_detail(kind, job, error) or failure['message']
            self._message(failure['message'], failure=failure)

    def close_archive(self):
        if self._closed:
            return
        self._closed = True
        self._completion.close()
        self._poll.stop()
        self._cancel.set()
        self._pool.shutdown(wait=True, cancel_futures=True)
        self._future = None
        self._kind = ''
