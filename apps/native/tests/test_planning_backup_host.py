"""Cancellation at the worker / Qt delivery boundary."""
from concurrent.futures import Future
from pathlib import Path
from threading import Event
import unittest
from unittest.mock import patch

from PySide6.QtCore import QCoreApplication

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
