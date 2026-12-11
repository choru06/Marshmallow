"""Cancellation at the worker / Qt delivery boundary."""
from concurrent.futures import Future
from pathlib import Path
from threading import Event, Thread
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from PySide6.QtCore import QCoreApplication, QUrl

from apps.native import planning_backup_host as host
from apps.native.planning_backup import PlanningCancelled


class PlanningBackupHostTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QCoreApplication.instance() or QCoreApplication([])

    def finished(self, action, result, cancelled):
        adapter = host.PlanningBackupHost('tasks', Path('/fixture/store.sqlite3'))
        self.addCleanup(adapter.close)
        adapter._future = Future()
        adapter._future.set_result(result)
        adapter._job = (action, Path('/fixture/backup.jsonl'))
        if cancelled:
            adapter.cancel()
        return adapter

    def test_cancelled_completed_inspection_cannot_authorize_restore(self):
        adapter = self.finished('inspect', {'count': 1, 'sha256': 'fixture'}, True)
        adapter._finish()
        self.assertFalse(adapter.busy)
        self.assertEqual(adapter.preview, {})
        self.assertFalse(adapter.restoreInspected())
        self.assertIn('취소', adapter.status)

    def test_normal_inspection_still_presents_preview(self):
        adapter = self.finished('inspect', {'count': 1, 'sha256': 'fixture'}, False)
        adapter._finish()
        self.assertEqual(adapter.preview, {'name': 'backup.jsonl', 'count': 1})

    def test_late_cancellation_does_not_hide_committed_side_effects(self):
        exported = self.finished('export', 1, True)
        exported._finish()
        self.assertIn('저장했습니다', exported.status)
        restored = self.finished('restore', {'added': 1, 'skipped': 0, 'conflicts': 0}, True)
        signals = []
        restored.restored.connect(lambda: signals.append(True))
        restored._finish()
        self.assertEqual(signals, [True])
        self.assertIn('1개 추가', restored.status)

    def test_restore_refresh_precedes_idle_and_next_job(self):
        adapter = self.finished('restore', {'added': 1, 'skipped': 0, 'conflicts': 0}, False)
        url = QUrl.fromLocalFile('/fixture/next.jsonl')
        events = []

        def restored():
            events.append(('restored', adapter.busy, adapter.inspectFile(url)))

        def changed():
            if not adapter.busy and adapter.available and not any(e[0] == 'idle' for e in events):
                events.append(('idle',))
                events.append(('next', adapter.inspectFile(url)))

        adapter.restored.connect(restored)
        adapter.changed.connect(changed)
        with patch.object(host, '_work', return_value={'count': 2, 'sha256': 'next'}):
            adapter._finish()
            self.assertEqual(events, [('restored', True, False), ('idle',), ('next', True)])
            self.assertTrue(adapter.busy)
            self.assertEqual(adapter._job, ('inspect', Path('/fixture/next.jsonl')))
            adapter._future.result(timeout=5)
            adapter._finish()
        self.assertEqual(adapter.preview, {'name': 'next.jsonl', 'count': 2})

    def test_close_from_restore_does_not_publish_a_late_idle_notification(self):
        adapter = self.finished('restore', {'added': 1, 'skipped': 0, 'conflicts': 0}, False)
        events = []
        adapter.changed.connect(lambda: events.append(('changed', adapter.available)))

        def restored():
            events.append(('restored', adapter.busy))
            adapter.close()

        adapter.restored.connect(restored)
        adapter._finish()
        self.assertEqual(events, [('restored', True), ('changed', False)])
        self.assertFalse(adapter.busy)
        self.assertFalse(adapter.available)

    def test_restore_observer_cannot_cancel_or_republish_committed_result(self):
        adapter = self.finished('restore', {'added': 1, 'skipped': 0, 'conflicts': 0}, False)
        observations = []

        def restored():
            observations.append(adapter.busy)
            adapter.cancel()
            adapter.reset()
            adapter._finish()

        adapter.restored.connect(restored)
        adapter._finish()
        self.assertEqual(observations, [True])
        self.assertFalse(adapter._cancel.is_set())
        self.assertIn('1개 추가', adapter.status)
        self.assertFalse(adapter.busy)

    def test_cancelled_worker_does_not_open_destination(self):
        cancel = Event()
        cancel.set()
        with patch.dict(host.STORES, {'tasks': lambda path: self.fail('opened store')}):
            with self.assertRaises(PlanningCancelled):
                host._work('tasks', Path('/fixture/store'), 'restore',
                           Path('/fixture/backup.jsonl'), None, cancel)

    def test_restore_reports_conflicts_separately(self):
        adapter = self.finished('restore', {'added': 1, 'skipped': 3, 'conflicts': 2}, False)
        adapter._finish()
        self.assertIn('1개 추가', adapter.status)
        self.assertIn('동일 1개', adapter.status)
        self.assertIn('충돌 2개 (기존 항목 유지)', adapter.status)

    def test_rejected_restore_cannot_run_after_next_inspection(self):
        adapter = host.PlanningBackupHost('tasks', Path('/fixture/store.sqlite3'))
        self.addCleanup(adapter.close)
        adapter._preview = (Path('/fixture/backup.jsonl'), {'count': 1, 'sha256': 'fixture'})
        with TemporaryDirectory() as directory:
            marker = Path(directory) / 'restored'

            def work(kind, store_path, action, path, expected, cancel):
                if action == 'restore':
                    marker.write_text('unexpected restore')
                    return {'added': 1, 'skipped': 0, 'conflicts': 0}
                return {'count': 2, 'sha256': 'next'}

            with patch.object(host, '_work', side_effect=work) as worker:
                with patch.object(Thread, 'start', side_effect=RuntimeError('no thread')):
                    self.assertFalse(adapter.restoreInspected())
                self.assertFalse(adapter.busy)
                self.assertIsNone(adapter._job)
                self.assertEqual(adapter.preview, {})
                self.assertIn('시작하지 못했습니다', adapter.status)
                self.assertFalse(adapter.restoreInspected())
                worker.assert_not_called()
                self.assertTrue(adapter.inspectFile(QUrl.fromLocalFile('/fixture/next.jsonl')))
                adapter._future.result(timeout=5)
                adapter._finish()
                self.assertEqual(adapter.preview, {'name': 'next.jsonl', 'count': 2})
                self.assertEqual(worker.call_count, 1)
                self.assertFalse(marker.exists())

    def test_export_startup_error_is_not_reported_as_invalid_path(self):
        adapter = host.PlanningBackupHost('tasks', Path('/fixture/store.sqlite3'))
        self.addCleanup(adapter.close)
        url = QUrl.fromLocalFile('/fixture/export.jsonl')
        with patch.object(host, '_work', return_value=3) as worker:
            with patch.object(Thread, 'start', side_effect=OSError('no thread')):
                for _ in range(4):
                    self.assertFalse(adapter.exportFile(url))
                    self.assertFalse(adapter.busy)
                    self.assertIsNone(adapter._job)
                    self.assertIn('시작하지 못했습니다', adapter.status)
            worker.assert_not_called()
            self.assertTrue(adapter.exportFile(url))
            adapter._future.result(timeout=5)
            adapter._finish()
            self.assertIn('3개 항목', adapter.status)
            worker.assert_called_once()

    def test_delivery_registered_before_busy_notification(self):
        adapter = host.PlanningBackupHost('tasks', Path('/fixture/store.sqlite3'))
        self.addCleanup(adapter.close)
        observations = []

        def close_on_busy():
            if adapter.busy:
                observations.append(adapter._completion._future is adapter._future)
                adapter.close()

        adapter.changed.connect(close_on_busy)
        with patch.object(host, '_work', return_value={'count': 1}):
            self.assertTrue(adapter.inspectFile(QUrl.fromLocalFile('/fixture/backup.jsonl')))
        self.assertEqual(observations, [True])
        self.assertFalse(adapter.busy)
        self.assertFalse(adapter.available)
        self.assertIsNone(adapter._completion._future)
