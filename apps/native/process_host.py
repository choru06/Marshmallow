"""Process manager Qt host; scans on a worker, explicit one-shot stop requests."""
import os
import time
from concurrent.futures import Future, ThreadPoolExecutor

from PySide6.QtCore import Property, Signal, Slot, QTimer

from .host import AppHost
from .processes import select_processes, MAX_ROWS
from .process_stop import StopRequest, supported, eligible, LEASE_SECONDS
from .process_resources import ProcessResourceSampler, append_history
from .process_tree import tree_rows, identity_key, current_collapses
from .process_drm import sample_client_gpu
from .process_nvidia import sample_nvidia_process
from .process_gpu_refresh import refresh_with_gpu_detail


class ProcessHost(AppHost):
    snapshotChanged = Signal()
    selectionChanged = Signal()
    busyChanged = Signal()
    queryChanged = Signal()
    stopChanged = Signal()
    resourcesChanged = Signal()

    def __init__(self, *args, process_reader=None, **kwargs):
        super().__init__(*args, **kwargs)
        self._uses_default_reader = process_reader is None
        self._reader = ProcessResourceSampler() if self._uses_default_reader else process_reader
        self._pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="mallow-process")
        self._future = None
        self._preview_future = None
        self._initial_sample = self._uses_default_reader
        self._closed = False
        self._rows = []
        self._resources = {}
        self._resource_history = []
        self._identities = {}
        self._generation = 0
        self._view_cache = None
        self._selection = {}
        self._selection_identity = None
        self._stop = None
        self._stop_pid = None
        self._target = ""
        self._stop_message = ""
        self._stop_timer = QTimer(self)
        self._stop_timer.setSingleShot(True)
        self._stop_timer.setInterval(LEASE_SECONDS * 1000)
        self._stop_timer.timeout.connect(self.cancelStop)
        self._query = ""
        self._order = "memory"
        self._tree_mode = False
        self._collapsed = set()
        self._status = "아직 조회하지 않았습니다."
        self._failed = False
        self._poll = QTimer(self)
        self._poll.setInterval(50)
        self._poll.timeout.connect(self._finish_refresh)

    @Property("QVariantMap", notify=resourcesChanged)
    def resources(self):
        return self._resources

    @Property("QVariantList", notify=resourcesChanged)
    def resourceHistory(self):
        return self._resource_history

    @Property(bool, notify=snapshotChanged)
    def treeMode(self):
        return self._tree_mode

    @Slot(bool)
    def setTreeMode(self, enabled):
        if enabled != self._tree_mode and not self._closed and self._stop is None:
            self._tree_mode = enabled
            self._view_cache = None
            self._clear_selection()
            self._generation += 1
            self.snapshotChanged.emit()

    def _view_rows(self):
        # A generation owns one bounded view. Never cache decorated rows:
        # tokens and action eligibility must be checked on each access.
        if self._view_cache is not None and self._view_cache[0] == self._generation:
            return self._view_cache[1]
        if self._tree_mode:
            rows = tree_rows(self._rows, self._identities, self._query, self._order,
                             collapsed={key[0] for key in self._collapsed})
        else:
            rows = select_processes(self._rows, self._query, self._order)
        self._view_cache = (self._generation, rows)
        return rows

    @Slot(int, str)
    def toggleBranch(self, pid, token):
        if (self._closed or self.busy or self._stop is not None or not self._tree_mode
                or self._query.strip() or token != str(self._generation)):
            return
        if not any(row["pid"] == pid and row["treeChildren"] > 0 for row in self._view_rows()):
            return
        key = identity_key(self._identities.get(pid))
        if key is None:
            return
        if key in self._collapsed:
            self._collapsed.remove(key)
        else:
            self._collapsed.add(key)
        self._view_cache = None
        self._clear_selection()
        self._generation += 1
        self.snapshotChanged.emit()

    @Slot()
    def expandAllBranches(self):
        if self._closed or self._stop is not None or not self._collapsed:
            return
        self._collapsed.clear()
        self._view_cache = None
        self._clear_selection()
        self._generation += 1
        self.snapshotChanged.emit()

    def _decorate_row(self, row, uid, can_stop, ancestors):
        identity = self._identities.get(row["pid"])
        actionable = not row.get("contextOnly", False) and row["pid"] in self._identities
        return dict(row, selectionToken=str(self._generation),
                    gpuDetailAllowed=uid > 0 and actionable and identity["uid"] == uid,
                    stopAllowed=actionable and can_stop and eligible(identity, uid, ancestors))

    @Property("QVariantList", notify=snapshotChanged)
    def rows(self):
        rows = self._view_rows()
        uid = os.getuid() if os.getuid() == os.geteuid() else -1
        can_stop, ancestors = supported(), {os.getpid()}
        return [self._decorate_row(row, uid, can_stop, ancestors) for row in rows]

    @Property("QVariantMap", notify=selectionChanged)
    def selection(self):
        return self._selection

    def _clear_selection(self):
        if self._selection:
            self._selection = {}
            self._selection_identity = None
            self.selectionChanged.emit()

    def _visible_selection(self, pid):
        row = next((row for row in self._view_rows()
                    if row["pid"] == pid and not row.get("contextOnly", False)), None)
        if row is None:
            return {}
        uid = os.getuid() if os.getuid() == os.geteuid() else -1
        return self._decorate_row(row, uid, supported(), {os.getpid()})

    @Slot(int, str)
    def selectProcess(self, pid, token):
        if self._closed or self._stop is not None or token != str(self._generation):
            return
        row = self._visible_selection(pid)
        if not row:
            self._clear_selection()
            return
        self._selection = row
        self._selection_identity = identity_key(self._identities.get(pid))
        self.selectionChanged.emit()

    def _renew_selection(self):
        if not self._selection:
            return
        pid = self._selection["pid"]
        # PID alone is never continuity evidence. Keep the full identity in
        # Python; the view only receives the current snapshot's action token.
        if (self._selection_identity is None
                or identity_key(self._identities.get(pid)) != self._selection_identity):
            self._clear_selection()
            return
        row = self._visible_selection(pid)
        if not row:
            self._clear_selection()
            return
        self._selection = row
        self.selectionChanged.emit()

    @Property(bool, notify=stopChanged)
    def stopPending(self):
        return self._stop is not None

    @Property(str, notify=stopChanged)
    def stopTarget(self):
        return self._target

    @Property(str, notify=stopChanged)
    def stopMessage(self):
        return self._stop_message

    @Slot(int, str, result=bool)
    def prepareStop(self, pid, token):
        if self._closed or self.busy or self._stop is not None:
            return False
        if token != str(self._generation) or not any(
                row["pid"] == pid and not row.get("contextOnly", False) for row in self._view_rows()):
            return False
        identity = self._identities.get(pid)
        if identity is None:
            return False
        try:
            self._stop = StopRequest.prepare(identity)
        except (OSError, ValueError):
            self._stop_message = "종료할 수 없거나 대상이 변경됐습니다. 새로 고침하세요."
            self.stopChanged.emit()
            return False
        self._stop_pid = pid
        self._target = f"{identity['name']} (PID {pid})"
        self._stop_message = ""
        self._stop_timer.start()
        self.stopChanged.emit()
        return True

    @Slot()
    def cancelStop(self):
        if self._stop is None:
            return
        request, self._stop = self._stop, None
        request.cancel()
        self._stop_pid = None
        self._stop_timer.stop()
        self._target = ""
        self._stop_message = "종료 요청을 취소했습니다."
        self.stopChanged.emit()

    @Slot()
    def confirmStop(self):
        if self._closed or self._stop is None:
            return
        request, self._stop = self._stop, None
        self._stop_timer.stop()
        result = request.confirm()
        self._identities.pop(self._stop_pid, None)
        self._view_cache = None
        self._stop_pid = None
        self._clear_selection()
        self._generation += 1
        self._target = ""
        self._stop_message = {
            "sent": "종료 신호를 전달했습니다. 실제 종료 여부는 새로 고침하여 확인하세요.",
            "exited": "대상이 이미 종료됐습니다.",
            "changed": "대상이 변경되어 종료하지 않았습니다.",
            "expired": "확인 시간이 만료됐습니다.",
            "failed": "종료 신호를 전달하지 못했습니다.",
        }[result]
        self.snapshotChanged.emit()
        self.stopChanged.emit()

    @Property(str, notify=snapshotChanged)
    def order(self):
        return self._order

    @Slot(str)
    def sortProcesses(self, order):
        if (not self._closed and self._stop is None
                and order in ("memory", "cpu", "name", "pid") and order != self._order):
            self._order = order
            self._generation += 1
            self._renew_selection()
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
        self._view_cache = None
        self._clear_selection()
        self._generation += 1
        self.queryChanged.emit()
        self.snapshotChanged.emit()

    @Slot()
    def refreshProcesses(self):
        if self._closed or self._future is not None or self._stop is not None:
            return
        if self._initial_sample:
            self._initial_sample = False
            # Worker publishes through a one-shot Future, never a Qt object.
            preview = Future()
            self._preview_future = preview
            self._start_refresh(lambda: self._reader(preview=preview.set_result))
        else:
            self._start_refresh(self._reader)

    @Slot(int, str, result=bool)
    def refreshProcessGpu(self, pid, token):
        return self._refresh_process_gpu(pid, token, nvidia=False)

    @Slot(int, str, result=bool)
    def refreshProcessNvidia(self, pid, token):
        if not any(row.get("vendor") == "0x10de" for row in self._resources.get("gpu", {}).get("devices", [])):
            return False
        return self._refresh_process_gpu(pid, token, nvidia=True)

    def _refresh_process_gpu(self, pid, token, *, nvidia):
        if self._closed or self.busy or self._stop is not None or token != str(self._generation):
            return False
        if not any(row["pid"] == pid and not row.get("contextOnly", False) for row in self._view_rows()):
            return False
        identity = self._identities.get(pid)
        if identity is None or os.getuid() == 0 or identity["uid"] != os.getuid() or os.getuid() != os.geteuid():
            return False
        target = dict(identity)
        def read_detail(target):
            detail = sample_client_gpu(target)
            if nvidia:
                detail["nvidia"] = sample_nvidia_process(target)
            return detail
        self._start_refresh(lambda: refresh_with_gpu_detail(self._reader, target, read_detail))
        return True

    @Slot()
    def refreshNvidia(self):
        if self._closed or self.busy or self._stop is not None:
            return
        if not any(row.get("vendor") == "0x10de" for row in self._resources.get("gpu", {}).get("devices", [])):
            return
        self._start_refresh((lambda: self._reader(nvidia=True))
                            if self._uses_default_reader else self._reader)

    @Slot()
    def refreshIntel(self):
        if self._closed or self.busy or self._stop is not None:
            return
        if not any(row.get("vendor") == "0x8086" for row in self._resources.get("gpu", {}).get("devices", [])):
            return
        self._start_refresh((lambda: self._reader(intel=True))
                            if self._uses_default_reader else self._reader)

    def _start_refresh(self, reader):
        self._future = self._pool.submit(reader)
        self.busyChanged.emit()
        self._poll.start()

    def _publish_initial_preview(self, result):
        self._rows = result["rows"]
        self._identities = result["identities"]
        self._collapsed = current_collapses(self._collapsed, self._identities)
        self._view_cache = None
        self._generation += 1
        self._renew_selection()
        # Busy stays true until the full observation. Stop/GPU requests still
        # require a completed sample and fresh identity/selection token.
        self.snapshotChanged.emit()

    def _finish_refresh(self):
        if self._future is None:
            return
        if not self._future.done():
            preview = self._preview_future
            if preview is not None and preview.done():
                self._preview_future = None
                self._publish_initial_preview(preview.result())
            return
        # Prefer a completed observation over an unconsumed preview.
        self._preview_future = None
        self._poll.stop()
        try:
            result = self._future.result()
            self._rows = result["rows"]
            self._view_cache = None
            self._resources = result.get("resources", {})
            self._resource_history = append_history(self._resource_history, self._resources,
                                                    result.get("resourceStamp", time.monotonic()))
            self.resourcesChanged.emit()
            self._identities = result.get("identities", {})
            self._collapsed = current_collapses(self._collapsed, self._identities)
            self._failed = False
            self._status = f"조회 {len(self._rows)}개 · 건너뜀 {result['skipped']}개"
            if result["limited"] or len(self._rows) > MAX_ROWS:
                self._status += " · 일부만 표시"
        except (OSError, ValueError, RuntimeError):
            self._rows = []
            self._view_cache = None
            self._resources = {}
            self._resource_history = append_history(self._resource_history, {}, time.monotonic())
            self.resourcesChanged.emit()
            self._identities = {}
            self._collapsed.clear()
            self._failed = True
            self._status = "프로세스를 조회하지 못했습니다. 다시 시도하세요."
        finally:
            self._future = None
            self._generation += 1
            self._renew_selection()
            self.busyChanged.emit()
            self.snapshotChanged.emit()

    @Slot()
    def closeMonitor(self):
        if self._closed:
            return
        self._closed = True
        self._clear_selection()
        self.cancelStop()
        self._poll.stop()
        self._pool.shutdown(wait=False, cancel_futures=True)
        self._preview_future = None
        self._future = None
        self.busyChanged.emit()

    def wait_for_monitor(self):
        """After the event loop exits, retain the bundle guard until workers stop."""
        self.closeMonitor()
        self._pool.shutdown(wait=True, cancel_futures=True)
