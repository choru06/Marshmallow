"""Synchronous observer reentry at the disk worker publication boundary."""
from concurrent.futures import Future, ThreadPoolExecutor
import importlib.util
from pathlib import Path
import sys
from threading import Thread
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch


class DirectSignal:
    def __init__(self):
        self.listeners = []

    def connect(self, listener):
        self.listeners.append(listener)

    def emit(self):
        for listener in list(self.listeners):
            listener()


class Timer:
    def __init__(self, parent):
        self.timeout = DirectSignal()
        self.active = False

    def setInterval(self, interval):
        pass

    def start(self):
        self.active = True

    def stop(self):
        self.active = False


class Delivery:
    def __init__(self, parent, finish):
        self.watched = None
        self.closed = False

    def watch(self, future):
        self.watched = future

    def close(self):
        self.closed = True
        self.watched = None


def result(path, entries=3):
    return dict(path=path, counters={'entries': entries}, children=[], files=[],
                logicalChildren=[], logicalFiles=[])


class DiskHostTransactionTests(unittest.TestCase):
    def setUp(self):
        core = SimpleNamespace(Property=lambda *a, **kw: property,
                               Signal=DirectSignal, Slot=lambda *a, **kw: lambda fn: fn,
                               QTimer=Timer, QUrl=object)
        gui = SimpleNamespace(QGuiApplication=object)
        spec = importlib.util.spec_from_file_location('apps.native._disk_host_test',
                    Path(__file__).resolve().parents[1] / 'disk_host.py')
        module = importlib.util.module_from_spec(spec)
        with patch.dict(sys.modules, {'PySide6': SimpleNamespace(QtCore=core, QtGui=gui),
                                     'PySide6.QtCore': core, 'PySide6.QtGui': gui,
                                     'apps.native.host': SimpleNamespace(AppHost=object),
                                     'apps.native.future_delivery': SimpleNamespace(FutureDelivery=Delivery),
                                     'apps.native.disk_scan': SimpleNamespace(scan=lambda *a, **kw: None)}):
            spec.loader.exec_module(module)
        self.module = module
        self.pool = Mock()
        self.pool.submit.side_effect = lambda *a, **kw: Future()
        with patch.object(module, 'ThreadPoolExecutor', return_value=self.pool):
            self.host = module.DiskHost()
        self.addCleanup(self.host.close_disk)

    def complete(self, path, entries=3):
        self.host._future.set_result(result(path, entries))
        self.host._finish()

    def test_result_notifications_hold_ownership_until_final_state(self):
        self.assertTrue(self.host._start('/first'))
        observed = []
        attempts = []
        def location():
            observed.append((self.host.diskBusy, self.host.diskStatus,
                             self.host.diskResult['path']))
            attempts.append(self.host._start('/too-early'))
        def changed():
            attempts.append(self.host._start('/still-too-early'))
        def state():
            if not self.host.diskBusy and self.host.diskResult.get('path') == '/first':
                attempts.append(self.host._start('/second'))
        self.host.diskLocationChanged.connect(location)
        self.host.diskChanged.connect(changed)
        self.host.diskStateChanged.connect(state)
        self.complete('/first')
        self.assertEqual(observed, [(True, '', '/first')])
        self.assertEqual(attempts, [False, False, True])
        self.assertEqual(self.host.diskStatus, '분석 중: /second')
        self.assertTrue(self.host.diskBusy)
        self.assertTrue(self.host._poll.active)
        self.assertIs(self.host._completion.watched, self.host._future)
        self.assertEqual(self.pool.submit.call_count, 2)

    def test_close_from_start_notification_cannot_restart_timer_or_worker(self):
        self.host.diskStateChanged.connect(self.host.close_disk)
        self.assertFalse(self.host._start('/first'))
        self.assertFalse(self.host._poll.active)
        self.assertFalse(self.host.diskBusy)
        self.assertIsNone(self.host._completion.watched)
        self.assertFalse(self.host.refreshDisk())
        self.host.close_disk()
        self.pool.shutdown.assert_called_once_with(wait=True, cancel_futures=True)
        self.assertEqual(self.pool.submit.call_count, 1)

    def test_submit_failure_preserves_previous_result_and_is_recoverable(self):
        self.assertTrue(self.host._start('/first'))
        self.complete('/first', entries=17)
        previous = self.host.diskResult
        self.pool.submit.side_effect = RuntimeError('executor unavailable')
        replacement = Mock()
        replacement.submit.side_effect = lambda *a, **kw: Future()
        with patch.object(self.module, 'ThreadPoolExecutor', return_value=replacement):
            self.assertFalse(self.host._start('/failed'))
        self.pool.shutdown.assert_called_once_with(wait=False, cancel_futures=True)
        self.assertIs(self.host._pool, replacement)
        self.assertFalse(self.host.diskBusy)
        self.assertFalse(self.host._poll.active)
        self.assertIs(self.host.diskResult, previous)
        self.assertEqual(self.host.diskEntries, 17)
        self.assertEqual(self.host._target, '/first')
        self.assertTrue(self.host.refreshDisk())
        self.assertEqual(self.host.diskStatus, '분석 중: /first')

    def test_thread_start_failure_cannot_leave_a_scan_for_the_next_request(self):
        # CPython queues work before attempting to start its first thread.
        # A real pool retains that work even if Thread.start raises.
        self.host._pool = ThreadPoolExecutor(max_workers=1)
        scanned = []

        def scan(path, cancelled, progress):
            scanned.append(path)
            progress(99 if path == '/rejected' else 3)
            return result(path)

        with patch.object(self.module, 'scan', side_effect=scan):
            with patch.object(Thread, 'start', side_effect=RuntimeError("can't start new thread")):
                self.assertFalse(self.host._start('/rejected'))
            self.assertFalse(self.host.diskBusy)
            self.assertFalse(self.host._poll.active)
            self.assertTrue(self.host._start('/accepted'))
            self.host._future.result(timeout=3)
            self.host._finish()
        self.assertEqual(scanned, ['/accepted'])
        self.assertEqual(self.host.diskResult['path'], '/accepted')
        self.assertEqual(self.host.diskEntries, 3)

    def test_repeated_start_failures_retire_every_rejected_queue(self):
        self.host._pool = ThreadPoolExecutor(max_workers=1)
        retired = []
        scanned = []

        def scan(path, cancelled, progress):
            scanned.append(path)
            return result(path)

        with patch.object(self.module, 'scan', side_effect=scan):
            with patch.object(Thread, 'start', side_effect=RuntimeError("can't start new thread")):
                for i in range(128):
                    retired.append(self.host._pool)
                    self.assertFalse(self.host._start(f'/rejected-{i}'))
            # CPython retains a queued work item when starting a worker fails.
            # A retired pool may keep a shutdown sentinel, but not work items.
            self.assertEqual(len({id(pool) for pool in retired}), 128)
            self.assertTrue(all(pool._shutdown for pool in retired))
            self.assertTrue(all(pool._work_queue.qsize() <= 1 for pool in retired))
            self.assertNotIn(self.host._pool, retired)
            self.assertEqual(scanned, [])
            self.assertTrue(self.host._start('/accepted'))
            self.host._future.result(timeout=3)
            self.host._finish()
        self.assertEqual(scanned, ['/accepted'])
        self.assertEqual(self.host.diskResult['path'], '/accepted')

    def test_oserror_start_failure_releases_queue_before_reentrant_retry(self):
        self.host._pool = ThreadPoolExecutor(max_workers=1)
        old = self.host._pool
        started = []
        attempts = []
        real_start = Thread.start

        def start(thread):
            if not started:
                started.append(False)
                raise OSError('resource unavailable')
            started.append(True)
            return real_start(thread)

        def retry():
            if not self.host.diskBusy and '분석을 시작하지 못했습니다' in self.host.diskStatus:
                attempts.append((old._shutdown, self.host._pool is not old,
                                 self.host._start('/retry')))

        self.host.diskStateChanged.connect(retry)
        with patch.object(Thread, 'start', autospec=True, side_effect=start), \
                patch.object(self.module, 'scan', side_effect=lambda path, *a, **kw: result(path)) as scan:
            self.assertFalse(self.host._start('/rejected'))
            self.assertEqual(attempts, [(True, True, True)])
            self.assertTrue(self.host.diskBusy)
            self.host._future.result(timeout=3)
            self.host._finish()
        self.assertEqual([call.args[0] for call in scan.call_args_list], ['/retry'])
        self.assertEqual(self.host.diskResult['path'], '/retry')

    def test_worker_failure_releases_ownership_before_retry_notification(self):
        self.assertTrue(self.host._start('/first'))
        self.complete('/first')
        previous = self.host.diskResult
        self.assertTrue(self.host._start('/missing'))
        failures = []
        def retry():
            if not self.host.diskBusy and '폴더를 분석하지 못했습니다' in self.host.diskStatus:
                failures.append((self.host.diskResult is previous, self.host.refreshDisk()))
        self.host.diskStateChanged.connect(retry)
        self.host._future.set_exception(OSError('missing'))
        self.host._finish()
        self.assertEqual(failures, [(True, True)])
        self.assertTrue(self.host.diskBusy)
        self.assertEqual(self.host.diskStatus, '분석 중: /first')
        self.assertIs(self.host._completion.watched, self.host._future)

    def test_close_during_publication_suppresses_later_notifications(self):
        self.assertTrue(self.host._start('/first'))
        changed = []
        states = []
        self.host.diskLocationChanged.connect(self.host.close_disk)
        self.host.diskChanged.connect(lambda: changed.append(True))
        self.host.diskStateChanged.connect(lambda: states.append(True))
        self.complete('/first')
        self.assertEqual(changed, [])
        self.assertEqual(states, [])
        self.assertFalse(self.host.diskBusy)
        self.assertFalse(self.host._poll.active)

    def test_rank_approval_is_scoped_to_published_generation(self):
        def publish(raw):
            self.assertTrue(self.host._start('/root'))
            rows = [dict(path=raw, name=raw.rsplit('/', 1)[-1], directory=False),
                    dict(path='/root/sub', name='sub', directory=True)]
            scan = result('/root')
            scan.update(children=rows, logicalChildren=rows, files=rows[:1], logicalFiles=rows[:1])
            self.host._future.set_result(scan)
            self.host._finish()

        clipboard = Mock()
        globals_ = self.host.copyDiskPath.__func__.__globals__
        with patch.dict(globals_, {'QGuiApplication': SimpleNamespace(clipboard=lambda: clipboard)}):
            publish('/root/a\tb')
            first = self.host.diskResult['generation']
            self.assertTrue(self.host.copyDiskPath(0, False, True, first))
            clipboard.setText.assert_called_once_with('/root/a\tb')
            display_path = self.host.diskResult['files'][0]['path']
            clipboard.reset_mock()
            publish('/root/a\ufffdb')
            second = self.host.diskResult['generation']
            self.assertEqual(second, first + 1)
            self.assertEqual(self.host.diskResult['files'][0]['path'], display_path)
            self.assertFalse(self.host.copyDiskPath(0, False, True, first))
            clipboard.setText.assert_not_called()
            self.assertFalse(self.host.drillDiskRank(1, False, first))
            self.assertFalse(self.host.diskBusy)
            self.assertTrue(self.host._start('/root'))
            self.host._future.set_exception(OSError('fixture scan failure'))
            self.host._finish()
            self.assertEqual(self.host.diskResult['generation'], second)
            self.assertTrue(self.host.copyDiskPath(0, False, True, second))
            clipboard.setText.assert_called_once_with('/root/a\ufffdb')
            clipboard.setText.side_effect = lambda _value: publish('/root/next')
            self.assertTrue(self.host.copyDiskPath(0, False, True, second))
            self.assertEqual(self.host.diskResult['generation'], second + 1)
            self.assertEqual(self.host.diskStatus, '')
            self.assertTrue(self.host.drillDiskRank(1, False, second + 1))
            self.assertEqual(self.host._target, '/root/sub')

    def test_completed_future_cannot_be_cancelled_during_publication(self):
        self.assertTrue(self.host._start('/first'))
        self.host.diskChanged.connect(self.host.cancelDisk)
        self.complete('/first')
        self.assertFalse(self.host._cancel.is_set())
        self.assertEqual(self.host.diskStatus, '')
        self.assertFalse(self.host.diskBusy)


if __name__ == '__main__':
    unittest.main()
