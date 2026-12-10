"""Exercise ProcessHost executor-start failures with actual queued Qt delivery."""
import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch

from PySide6.QtGui import QGuiApplication
from PySide6.QtTest import QTest

from apps.native.host import make_host, dispose_native_host


def snapshot(pid=42):
    row = dict(pid=pid, name="worker", parentPid=1, rssBytes=4096,
               cpuPercent=2.0, state="S", threads=1)
    return dict(rows=[row], identities={pid: dict(row, uid=1000, startTicks=5,
                                                device=1, inode=7)},
                skipped=0, limited=False, resources={"cpuPercent": 2.0})


class ProcessRefreshStartTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QGuiApplication.instance() or QGuiApplication([])

    def host(self, reader=None):
        host = make_host("processes", process_reader=reader)
        self.addCleanup(dispose_native_host, host)
        return host

    def settle(self, host):
        for _ in range(200):
            if not host.busy:
                break
            QTest.qWait(10)
        self.assertFalse(host.busy)

    def test_start_failure_revokes_old_generation_and_retry_is_clean(self):
        calls = []
        def reader():
            calls.append(True)
            return snapshot(42 if len(calls) == 1 else 43)
        host = self.host(reader)
        host.refreshProcesses()
        self.settle(host)
        old = host.rows[0]["selectionToken"]
        host.selectProcess(42, old)
        self.assertTrue(host.selection)
        host._pool.shutdown(wait=True, cancel_futures=True)
        host._pool = ThreadPoolExecutor(max_workers=1)
        published = []

        def observe():
            published.append((host.busy, host.failed, host.rows, host.selection, host.resources))
            host.refreshProcesses()
            self.assertFalse(host.prepareStop(42, old))

        host.resourcesChanged.connect(observe)
        with patch.object(threading.Thread, "start", side_effect=RuntimeError("thread start")):
            host.refreshProcesses()
        self.assertFalse(host.busy)
        self.assertTrue(host.failed)
        self.assertEqual(published, [(True, True, [], {}, {})])
        self.assertFalse(host.prepareStop(42, old))
        self.assertIsNone(host.resourceHistory[-1]["cpu"])
        self.assertEqual(len(calls), 1)
        host.refreshProcesses()
        self.settle(host)
        self.assertEqual(len(calls), 2)
        self.assertFalse(host.failed)
        self.assertEqual(host.rows[0]["pid"], 43)
        self.assertNotEqual(host.rows[0]["selectionToken"], old)

    def test_default_baselines_reset_on_submission_error(self):
        host = self.host()
        old = host._reader
        old._previous = object()
        host._io_sampler.previous = object()
        with patch.object(threading.Thread, "start", side_effect=OSError("thread start")):
            host.refreshProcesses()
        self.assertTrue(host.failed)
        self.assertFalse(host.busy)
        self.assertIsNot(host._reader, old)
        self.assertIsNone(host._reader._previous)
        self.assertIsNone(host._io_sampler.previous)

    def test_gpu_start_reports_failure(self):
        host = self.host(snapshot)
        host.refreshProcesses()
        self.settle(host)
        old = host.rows[0]["selectionToken"]
        host._pool.shutdown(wait=True, cancel_futures=True)
        host._pool = ThreadPoolExecutor(max_workers=1)
        with patch("apps.native.process_host.os.getuid", return_value=1000), \
             patch("apps.native.process_host.os.geteuid", return_value=1000), \
             patch.object(threading.Thread, "start", side_effect=RuntimeError("thread start")):
            self.assertFalse(host.refreshProcessGpu(42, old))
        self.assertTrue(host.failed)
        self.assertEqual(host.rows, [])

    def test_delivery_registered_before_busy_notification(self):
        host = self.host(snapshot)
        observed = []
        def observe():
            if host.busy:
                observed.append(host._completion._future is host._future)
        host.busyChanged.connect(observe)
        host.refreshProcesses()
        self.settle(host)
        self.assertEqual(observed, [True])


if __name__ == "__main__":
    unittest.main()
