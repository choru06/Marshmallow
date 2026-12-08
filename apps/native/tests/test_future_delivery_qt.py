"""Regression tests using actual Qt queued delivery (no timer events needed)."""
import threading
import unittest
from concurrent.futures import Future, ThreadPoolExecutor

from PySide6.QtCore import QCoreApplication, QEvent, QObject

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
        cls.app = QCoreApplication.instance() or QCoreApplication([])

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
