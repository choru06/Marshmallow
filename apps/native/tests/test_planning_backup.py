import hashlib
import json
import os
from pathlib import Path
import tempfile
from threading import Event
import unittest
from unittest.mock import patch

from apps.native import planning_backup as backup
from apps.native.calendar_core import CalendarStore
from apps.native.task_store import TaskStore


class PlanningBackupTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.path = self.root/'backup.jsonl'

    def store(self, kind, name):
        factory = CalendarStore if kind == 'calendar' else TaskStore
        store = factory(self.root/name/'private/store.sqlite3')
        self.addCleanup(store.close)
        return store

    def records(self, kind, store):
        return [dict(r) for r in store.db.execute('SELECT * FROM ' + backup.TABLES[kind] + ' ORDER BY id')]

    def test_calendar_round_trip_preserves_series_and_revision(self):
        source = self.store('calendar', 'source')
        series = source.save('', 0, '2026-12-08', '작업😀', False, '09:00', '10:00',
                             '첫째 줄\n둘째 줄', '', 'weekly', '2027-01-05')
        source.save(series, 1, '2026-12-08', '수정', False, '09:00', '10:00',
                    '본문', '', 'weekly', '2027-01-05')
        source.save('', 0, '2026-12-30', '휴가', True, '', '', '', '2027-01-02')
        self.assertEqual(backup.export_backup('calendar', source, self.path), 2)
        self.assertEqual(self.path.stat().st_mode & 0o777, 0o600)
        self.assertEqual(backup.scan_backup('calendar', self.path), 2)
        target = self.store('calendar', 'target')
        self.assertEqual(backup.restore_backup('calendar', target, self.path), dict(added=2, skipped=0))
        self.assertEqual(self.records('calendar', target), self.records('calendar', source))
        self.assertEqual(target.view('2027-01-01', True), source.view('2027-01-01', True))
        target.save(series, 2, '2026-12-08', '최신 편집', False, '09:00', '11:00', '')
        before = self.records('calendar', target)
        self.assertEqual(backup.restore_backup('calendar', target, self.path), dict(added=0, skipped=2))
        self.assertEqual(self.records('calendar', target), before)

    def test_tasks_round_trip_completion_checklist_and_no_overwrite(self):
        source = self.store('tasks', 'source')
        task = source.save('', 0, '모델링', '캐릭터', '2026-12-09', '설명\n한글😀',
                           '- [ ] UV\n- [x] 메시')
        source.set_done(task, 1, True)
        source.quick_add('다음 작업')
        self.assertEqual(backup.export_backup('tasks', source, self.path), 2)
        raw = self.path.read_bytes()
        with self.assertRaises(FileExistsError):
            backup.export_backup('tasks', source, self.path)
        self.assertEqual(self.path.read_bytes(), raw)
        target = self.store('tasks', 'target')
        target.quick_add('기존 항목')
        self.assertEqual(backup.restore_backup('tasks', target, self.path), dict(added=2, skipped=0))
        restored = target.view('2026-12-08', 'done')['rows'][0]
        self.assertEqual((restored['id'], restored['revision'], restored['checked'], restored['total']),
                         (task, 2, 1, 2))
        self.assertEqual(backup.restore_backup('tasks', target, self.path), dict(added=0, skipped=2))

    def test_late_checksum_failure_rolls_back_even_after_insert(self):
        source = self.store('tasks', 'source')
        source.quick_add('A')
        source.quick_add('B')
        backup.export_backup('tasks', source, self.path)
        raw = self.path.read_bytes()
        lines = raw.splitlines(keepends=True)
        lines[-1] = lines[-1].replace(b'"count":2', b'"count":1')
        self.path.write_bytes(b''.join(lines))
        target = self.store('tasks', 'target')
        target.quick_add('keep')
        before = self.records('tasks', target)
        with self.assertRaisesRegex(ValueError, 'invalid-checksum'):
            backup.restore_backup('tasks', target, self.path)
        self.assertEqual(self.records('tasks', target), before)
        self.assertFalse(target.db.in_transaction)
        self.path.write_bytes(raw[:-1])
        with self.assertRaises(ValueError):
            backup.restore_backup('tasks', target, self.path)
        self.assertEqual(self.records('tasks', target), before)

    def rewrite(self, kind, rows):
        parts = [backup._encode(backup._header(kind))]
        parts.extend(backup._encode(row) if type(row) is dict else row for row in rows)
        digest = hashlib.sha256(b''.join(parts)).hexdigest()
        self.path.write_bytes(b''.join(parts) + backup._encode(dict(count=len(rows), sha256=digest)))

    def test_valid_checksum_does_not_bypass_record_validation(self):
        source = self.store('tasks', 'source')
        source.quick_add('A')
        row = self.records('tasks', source)[0]
        target = self.store('tasks', 'target')
        for invalid in (dict(row, done=True), dict(row, revision=0), dict(row, planned='2026-02-30'),
                        dict(row, checklist='bad'), dict(row, title='  '), dict(row, extra=1)):
            with self.subTest(invalid=invalid):
                self.rewrite('tasks', [row, invalid])
                with self.assertRaises(ValueError):
                    backup.restore_backup('tasks', target, self.path)
                self.assertEqual(self.records('tasks', target), [])
        self.rewrite('tasks', [row, row])
        with self.assertRaisesRegex(ValueError, 'duplicate'):
            backup.restore_backup('tasks', target, self.path)
        duplicate_key = backup._encode(row).replace(b'"revision":1', b'"revision":1,"revision":1')
        self.rewrite('tasks', [duplicate_key])
        with self.assertRaises(ValueError):
            backup.scan_backup('tasks', self.path)
        self.assertEqual(self.records('tasks', target), [])

    def test_wrong_kind_empty_backup_limits_and_special_files(self):
        source = self.store('calendar', 'source')
        self.assertEqual(backup.export_backup('calendar', source, self.path), 0)
        self.assertEqual(backup.scan_backup('calendar', self.path), 0)
        with self.assertRaisesRegex(ValueError, 'invalid-header'):
            backup.scan_backup('tasks', self.path)
        alias = self.root/'alias.jsonl'
        alias.symlink_to(self.path)
        with self.assertRaises(ValueError):
            backup.scan_backup('calendar', alias)
        fifo = self.root/'fifo.jsonl'
        os.mkfifo(fifo)
        with self.assertRaises(ValueError):
            backup.scan_backup('calendar', fifo)
        with patch('apps.native.planning_backup.MAX_BYTES', 10):
            with self.assertRaises(ValueError):
                backup.scan_backup('calendar', self.path)
        with patch('apps.native.planning_backup.MAX_LINE', 8):
            with self.assertRaises(ValueError):
                backup.scan_backup('calendar', self.path)

    def test_store_capacity_and_cancel_roll_back(self):
        source = self.store('tasks', 'source')
        source.quick_add('A')
        source.quick_add('B')
        backup.export_backup('tasks', source, self.path)
        target = self.store('tasks', 'target')
        target.quick_add('keep')
        before = self.records('tasks', target)
        with patch('apps.native.task_store.MAX_TASKS', 2):
            with self.assertRaisesRegex(ValueError, 'store-limit'):
                backup.restore_backup('tasks', target, self.path)
        self.assertEqual(self.records('tasks', target), before)
        cancel = Event()
        cancel.set()
        with self.assertRaises(backup.PlanningCancelled):
            backup.restore_backup('tasks', target, self.path, cancel=cancel)
        self.assertEqual(self.records('tasks', target), before)
        other = self.root/'cancelled.jsonl'
        with self.assertRaises(backup.PlanningCancelled):
            backup.export_backup('tasks', source, other, cancel=cancel)
        self.assertFalse(other.exists())

    def test_source_replacement_during_restore_rolls_back(self):
        source = self.store('tasks', 'source')
        source.quick_add('A')
        backup.export_backup('tasks', source, self.path)
        target = self.store('tasks', 'target')
        real = backup._validate
        moved = self.root/'old.jsonl'

        def change(kind, row):
            result = real(kind, row)
            self.path.rename(moved)
            self.path.write_bytes(b'keep')
            return result

        with patch('apps.native.planning_backup._validate', side_effect=change):
            with self.assertRaisesRegex(ValueError, 'source-changed'):
                backup.restore_backup('tasks', target, self.path)
        self.assertEqual(self.records('tasks', target), [])
        self.assertEqual(self.path.read_bytes(), b'keep')
        self.assertTrue(moved.is_file())


    def test_preview_binds_restore_to_exact_valid_contents(self):
        source = self.store('tasks', 'source')
        source.quick_add('first')
        backup.export_backup('tasks', source, self.path)
        preview = backup.inspect_backup('tasks', self.path)
        self.assertEqual(preview['count'], 1)
        self.path.unlink()
        other = self.store('tasks', 'other')
        other.quick_add('different valid backup')
        backup.export_backup('tasks', other, self.path)
        target = self.store('tasks', 'target')
        target.quick_add('keep')
        before = self.records('tasks', target)
        with self.assertRaisesRegex(ValueError, 'preview-changed'):
            backup.restore_backup('tasks', target, self.path, expected=preview)
        self.assertEqual(self.records('tasks', target), before)
        self.assertFalse(target.db.in_transaction)
        current = backup.inspect_backup('tasks', self.path)
        self.assertEqual(backup.restore_backup('tasks', target, self.path, expected=current),
                         dict(added=1, skipped=0))
