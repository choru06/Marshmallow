"""Regression tests using actual Qt queued delivery (no timer events needed)."""
import os
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
import threading
import unittest
from concurrent.futures import Future, ThreadPoolExecutor

from PySide6.QtCore import QCoreApplication, QEvent, QObject
from PySide6.QtGui import QGuiApplication

from apps.native.future_delivery import FutureDelivery


class Owner(QObject):
    def __init__(self):
        super().__init__()
        self.calls = []
        self.delivery = FutureDelivery(self, self.finish)

    def finish(self):
        self.calls.append(threading.get_ident())


class TestFutureDelivery(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QGuiApplication.instance() or QGuiApplication([])

    def setUp(self):
        self.owner = Owner()
        self.thread = threading.get_ident()

    def tearDown(self):
        self.owner.delivery.close()
        self.drain()

    def drain(self):
        QCoreApplication.sendPostedEvents(self.owner.delivery, QEvent.Type.MetaCall.value)

    def test_already_complete_is_never_inline(self):
        future = Future()
        future.set_result("ready")
        self.owner.delivery.watch(future)
        self.assertEqual(self.owner.calls, [])
        self.drain()
        self.drain()
        self.assertEqual(self.owner.calls, [self.thread])

    def test_pending_future_finishes_on_owner_thread(self):
        future = Future()
        self.owner.delivery.watch(future)
        with ThreadPoolExecutor(max_workers=1) as pool:
            pool.submit(future.set_result, "ready").result(timeout=5)
        self.assertEqual(self.owner.calls, [])
        self.drain()
        self.assertEqual(self.owner.calls, [self.thread])

    def test_replaced_future_does_not_finish_new_job(self):
        first, second = Future(), Future()
        self.owner.delivery.watch(first)
        first.set_result(None)
        self.owner.delivery.watch(second)
        self.drain()
        self.assertEqual(self.owner.calls, [])
        second.set_result(None)
        self.drain()
        self.assertEqual(self.owner.calls, [self.thread])

    def test_failure_and_cancellation_are_delivered(self):
        failed = Future()
        self.owner.delivery.watch(failed)
        failed.set_exception(ValueError("invalid data"))
        self.drain()
        cancelled = Future()
        self.owner.delivery.watch(cancelled)
        cancelled.cancel()
        self.drain()
        self.assertEqual(self.owner.calls, [self.thread, self.thread])

    def test_close_discards_queued_and_late_completions(self):
        first, second = Future(), Future()
        self.owner.delivery.watch(first)
        first.set_result(None)
        self.owner.delivery.watch(second)
        self.owner.delivery.close()
        with ThreadPoolExecutor(max_workers=1) as pool:
            pool.submit(second.set_result, None).result(timeout=5)
        self.drain()
        self.assertEqual(self.owner.calls, [])

    def test_files_foreground_scan_publishes_without_timer(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from unittest.mock import patch
        from apps.native.files import scan_directory
        from apps.native.host import make_host, dispose_native_host

        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / 'document.txt').touch()
            host = make_host('files', files_home=root,
                             favorites_path=root / '.private/favorites.json')
            try:
                future = Future()
                future.set_result(scan_directory(tmp))
                with patch.object(host._pool, 'submit', return_value=future):
                    host._start(tmp)
                self.assertTrue(host.busy)
                self.assertFalse(host._poll.isActive())
                QCoreApplication.sendPostedEvents(host._completion, QEvent.Type.MetaCall.value)
                self.assertFalse(host.busy)
                self.assertEqual(host.currentPath, tmp)
                self.assertEqual([row['path'] for row in host.rows],
                                 [str(root / 'document.txt')])
            finally:
                dispose_native_host(host)

    def test_planning_backup_inspection_delivered_without_timer(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from unittest.mock import patch
        from PySide6.QtCore import QUrl
        from apps.native.planning_backup_host import PlanningBackupHost

        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            host = PlanningBackupHost('calendar', root / 'store.sqlite3')
            try:
                future = Future()
                future.set_result({'count': 3})
                with patch.object(host._pool, 'submit', return_value=future):
                    self.assertTrue(host.inspectFile(QUrl.fromLocalFile(str(root / 'backup.jsonl'))))
                self.assertTrue(host.busy)
                QCoreApplication.sendPostedEvents(host._completion, QEvent.Type.MetaCall.value)
                self.assertFalse(host.busy)
                self.assertEqual(host.preview, {'name': 'backup.jsonl', 'count': 3})
            finally:
                host.close()

    def test_compat_rejected_mutation_cannot_run_after_retry(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from unittest.mock import patch
        from apps.native.host import make_host, dispose_native_host

        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            host = make_host("compat", compat_store=object())
            try:
                rejected, accepted = root / "rejected", root / "accepted"
                def work(path):
                    path.touch()
                    return {"apps": [], "invalid_count": 0}
                for error in (RuntimeError("thread"), OSError("thread")):
                    with patch.object(threading.Thread, "start", side_effect=error):
                        self.assertFalse(host._submit("refresh", work, rejected))
                    self.assertFalse(host.busy)
                    self.assertIn("다시 시도", host.status)
                self.assertTrue(host._submit("refresh", work, accepted))
                host._future.result(timeout=5)
                host._finish()
                self.assertTrue(accepted.exists())
                self.assertFalse(rejected.exists())
                self.assertFalse(host.busy)
            finally:
                dispose_native_host(host)

    def test_compat_plan_identity_is_published_before_close_observer(self):
        from unittest.mock import patch
        from apps.native.host import make_host, dispose_native_host

        host = make_host("compat", compat_store=object())
        try:
            host._apps = [{"id": "fixture-app"}]
            seen = []
            def changed():
                seen.append((host._plan_id, host._completion._future is host._future, host.busy))
                host.closeCenter()
            host.changed.connect(changed)
            with patch("apps.native.compat_host.prepare_app", return_value=object()):
                self.assertTrue(host.prepareLaunch("fixture-app"))
            self.assertEqual(seen, [("fixture-app", True, True)])
            self.assertEqual(host._plan_id, "")
            self.assertFalse(host.prepareLaunch("fixture-app"))
        finally:
            dispose_native_host(host)

    def test_compat_failed_intent_notification_cannot_clear_new_retry(self):
        from unittest.mock import patch
        from apps.native.host import make_host, dispose_native_host

        host = make_host("compat", compat_store=object())
        try:
            original = threading.Thread.start
            seen = []
            def changed():
                if "다시 시도" in host.status:
                    seen.append(host._waydroid_wanted)
                    with patch.object(threading.Thread, "start", original):
                        self.assertTrue(host.checkWaydroid())
                elif host.busy:
                    seen.append(host._waydroid_wanted)
            host.changed.connect(changed)
            with patch("apps.compat.package_readiness.readiness", return_value={"fixture": True}):
                with patch.object(threading.Thread, "start", side_effect=RuntimeError("thread")):
                    self.assertFalse(host.checkWaydroid())
                self.assertEqual(seen, [False, True])
                self.assertTrue(host._waydroid_wanted)
                host._future.result(timeout=5)
                host._finish()
                self.assertEqual(host.waydroidReadiness, {"fixture": True})
                self.assertFalse(host._waydroid_wanted)
        finally:
            dispose_native_host(host)

    def test_compat_rejected_plan_has_no_identity_and_can_retry(self):
        from unittest.mock import patch
        from apps.native.host import make_host, dispose_native_host

        host = make_host("compat", compat_store=object())
        try:
            host._apps = [{"id": "fixture-app"}]
            with patch("apps.native.compat_host.prepare_app", return_value=object()):
                with patch.object(threading.Thread, "start", side_effect=RuntimeError("thread")):
                    self.assertFalse(host.prepareLaunch("fixture-app"))
                self.assertEqual(host._plan_id, "")
                self.assertFalse(host.busy)
                self.assertTrue(host.prepareLaunch("fixture-app"))
                host._future.result(timeout=5)
                self.assertEqual(host._plan_id, "fixture-app")
        finally:
            dispose_native_host(host)
