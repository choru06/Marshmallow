"""Read-only process manager Qt host; scans on a worker, never on the GUI thread."""
from concurrent.futures import ThreadPoolExecutor

from PySide6.QtCore import Property, Signal, Slot, QTimer

from .host import AppHost
from .processes import sample_processes, select_processes, MAX_ROWS


class ProcessHost(AppHost):
    snapshotChanged = Signal()
    busyChanged = Signal()
    queryChanged = Signal()

    def __init__(self, *args, process_reader=None, **kwargs):
        super().__init__(*args, **kwargs)
        self._reader = sample_processes if process_reader is None else process_reader
        self._pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="mallow-process")
        self._future = None
        self._closed = False
        self._rows = []
        self._query = ""
        self._order = "memory"
        self._status = "아직 조회하지 않았습니다."
        self._failed = False
        self._poll = QTimer(self)
        self._poll.setInterval(50)
        self._poll.timeout.connect(self._finish_refresh)

    @Property("QVariantList", notify=snapshotChanged)
    def rows(self):
        return select_processes(self._rows, self._query, self._order)

    @Property(str, notify=snapshotChanged)
    def order(self):
        return self._order

    @Slot(str)
    def sortProcesses(self, order):
        if order in ("memory", "cpu") and order != self._order:
            self._order = order
            self.snapshotChanged.emit()

    @Property(str, notify=snapshotChanged)
    def status(self):
        return self._status

    @Property(bool, notify=snapshotChanged)
    def failed(self):
        return self._failed

    @Property(bool, notify=busyChanged)
    def busy(self):
        return self._future is not None

    @Slot(str)
    def searchProcesses(self, value):
        value = value[:128]
        if value == self._query:
            return
        self._query = value
        self.queryChanged.emit()
        self.snapshotChanged.emit()

    @Slot()
    def refreshProcesses(self):
        if self._closed or self._future is not None:
            return
        self._future = self._pool.submit(self._reader)
        self.busyChanged.emit()
        self._poll.start()

    def _finish_refresh(self):
        if self._future is None or not self._future.done():
            return
        self._poll.stop()
        try:
            result = self._future.result()
            self._rows = result["rows"]
            self._failed = False
            self._status = f"조회 {len(self._rows)}개 · 건너뜀 {result['skipped']}개"
            if result["limited"] or len(self._rows) > MAX_ROWS:
                self._status += " · 일부만 표시"
        except (OSError, ValueError, RuntimeError):
            self._rows = []
            self._failed = True
            self._status = "프로세스를 조회하지 못했습니다. 다시 시도하세요."
        finally:
            self._future = None
            self.busyChanged.emit()
            self.snapshotChanged.emit()

    @Slot()
    def closeMonitor(self):
        if self._closed:
            return
        self._closed = True
        self._poll.stop()
        self._pool.shutdown(wait=False, cancel_futures=True)
        self._future = None
        self.busyChanged.emit()
