from contextlib import closing
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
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
        self.assertEqual(backup.restore_backup('calendar', target, self.path), dict(added=2, skipped=0, conflicts=0))
        self.assertEqual(self.records('calendar', target), self.records('calendar', source))
        self.assertEqual(target.view('2027-01-01', True), source.view('2027-01-01', True))
        target.save(series, 2, '2026-12-08', '최신 편집', False, '09:00', '11:00', '')
        before = self.records('calendar', target)
        self.assertEqual(backup.restore_backup('calendar', target, self.path), dict(added=0, skipped=2, conflicts=1))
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
        self.assertEqual(backup.restore_backup('tasks', target, self.path), dict(added=2, skipped=0, conflicts=0))
        restored = target.view('2026-12-08', 'done')['rows'][0]
        self.assertEqual((restored['id'], restored['revision'], restored['checked'], restored['total']),
                         (task, 2, 1, 2))
        self.assertEqual(backup.restore_backup('tasks', target, self.path), dict(added=0, skipped=2, conflicts=0))

    def test_late_checksum_failure_leaves_destination_unchanged(self):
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

    def test_restore_validation_does_not_reserve_writer_and_merge_sees_new_rows(self):
        for kind in ('calendar', 'tasks'):
            with self.subTest(kind=kind):
                source = self.store(kind, kind + '-source')
                target = self.store(kind, kind + '-target')
                path = self.root / (kind + '.jsonl')
                if kind == 'calendar':
                    source.save('', 0, '2026-12-08', 'event', True, '', '', '')
                else:
                    source.quick_add('task')
                backup.export_backup(kind, source, path)
                other = backup.STORES[kind](self.root / (kind + '-target') / 'private/store.sqlite3')
                self.addCleanup(other.close)
                original = backup._validate
                def interleave(which, row):
                    values = original(which, row)
                    # Another connection can commit the same ID during
                    # validation; the subsequent merge must keep that row.
                    self.assertFalse(target.db.in_transaction)
                    with other.transaction():
                        sql = 'INSERT INTO ' + backup.TABLES[kind] + ' VALUES (' + ','.join('?' for _ in values) + ')'
                        other.db.execute(sql, values)
                    return values
                with patch.object(backup, '_validate', side_effect=interleave):
                    result = backup.restore_backup(kind, target, path)
                self.assertEqual(result, dict(added=0, skipped=1, conflicts=0))
                self.assertEqual(self.records(kind, target), self.records(kind, source))

    def test_preview_mismatch_does_not_start_write_transaction(self):
        source = self.store('tasks', 'source')
        source.quick_add('A')
        backup.export_backup('tasks', source, self.path)
        target = self.store('tasks', 'target')
        with patch.object(target, 'transaction', side_effect=AssertionError('unexpected write transaction')):
            with self.assertRaisesRegex(ValueError, 'preview-changed'):
                backup.restore_backup('tasks', target, self.path, expected={})
        self.assertEqual(self.records('tasks', target), [])

    def test_cancel_during_executemany_rolls_back_and_stops_next_insert(self):
        for kind in ('calendar', 'tasks'):
            with self.subTest(kind=kind):
                source = self.store(kind, kind + '-source')
                target = self.store(kind, kind + '-target')
                path = self.root / (kind + '.jsonl')
                for title in ('first', 'second', 'third'):
                    if kind == 'calendar':
                        source.save('', 0, '2026-12-08', title, True, '', '', '')
                    else:
                        source.quick_add(title)
                backup.export_backup(kind, source, path)
                before = self.records(kind, target)
                cancel = Event()
                inserts = []

                def trace(sql):
                    if sql.startswith('INSERT'):
                        inserts.append(sql)
                        cancel.set()

                target.db.set_trace_callback(trace)
                try:
                    with self.assertRaises(backup.PlanningCancelled):
                        backup.restore_backup(kind, target, path, cancel=cancel)
                finally:
                    target.db.set_trace_callback(None)
                self.assertEqual(len(inserts), 1)
                self.assertEqual(self.records(kind, target), before)
                self.assertFalse(target.db.in_transaction)
                self.assertEqual(backup.restore_backup(kind, target, path), dict(added=3, skipped=0, conflicts=0))
                self.assertEqual(self.records(kind, target), self.records(kind, source))

    def test_source_changed_during_insert_still_rolls_back(self):
        source = self.store('tasks', 'source')
        source.quick_add('A')
        backup.export_backup('tasks', source, self.path)
        target = self.store('tasks', 'target')
        def mutate(sql):
            if sql.startswith('INSERT'):
                self.path.write_bytes(b'changed')
        target.db.set_trace_callback(mutate)
        try:
            with self.assertRaisesRegex(ValueError, 'source-changed'):
                backup.restore_backup('tasks', target, self.path)
        finally:
            target.db.set_trace_callback(None)
        self.assertEqual(self.records('tasks', target), [])
        self.assertFalse(target.db.in_transaction)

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
                         dict(added=1, skipped=0, conflicts=0))

    def test_migrated_calendar_v1_rows_can_be_backed_up(self):
        from apps.native import calendar_core

        path = self.root / 'legacy' / 'private' / 'events.sqlite3'
        path.parent.mkdir(parents=True, mode=0o700)
        with sqlite3.connect(path) as db:
            db.execute(calendar_core.SCHEMA)
            db.execute('PRAGMA user_version=1')
            db.execute('INSERT INTO events VALUES (?, ?, ?, ?, ?, ?, ?, ?)',
                       ('b' * 32, 4, '2026-12-08', '기존 일정', 1, '', '', '한글'))
        path.chmod(0o600)
        migrated = CalendarStore(path)
        self.addCleanup(migrated.close)
        self.assertEqual(backup.export_backup('calendar', migrated, self.path), 1)
        target = self.store('calendar', 'target')
        self.assertEqual(backup.restore_backup('calendar', target, self.path),
                         dict(added=1, skipped=0, conflicts=0))
        self.assertEqual(self.records('calendar', target), self.records('calendar', migrated))
        row = self.records('calendar', target)[0]
        self.assertEqual((row['revision'], row['endDay'], row['repeat']),
                         (4, '2026-12-08', 'none'))

    def test_cancel_after_file_sync_leaves_no_backup(self):
        source = self.store('tasks', 'source')
        source.quick_add('A')
        cancel = Event()
        fsync = os.fsync

        def sync_and_cancel(fd):
            fsync(fd)
            cancel.set()

        with patch('apps.native.notes_files.os.fsync', side_effect=sync_and_cancel):
            with self.assertRaises(backup.PlanningCancelled):
                backup.export_backup('tasks', source, self.path, cancel=cancel)
        self.assertFalse(self.path.exists())
        self.assertFalse(list(self.root.glob('.mallow-notes-*')))

    @unittest.skipIf(os.getuid() == 0, 'planning CLI writes require a desktop user')
    def test_cli_export_inspect_and_explicit_merge_for_both_apps(self):
        for kind in ('calendar', 'tasks'):
            with self.subTest(kind=kind):
                output = self.root / (kind + '.jsonl')
                source_data = self.root / 'source-data'
                target_data = self.root / 'target-data'
                with patch.dict(os.environ, {'XDG_DATA_HOME': str(source_data)}):
                    factory = backup.STORES[kind]
                    with closing(factory(backup.DATA_PATHS[kind]())) as source:
                        if kind == 'calendar':
                            source.save('', 0, '2026-12-08', '일정', True, '', '', '')
                        else:
                            source.quick_add('작업')
                        rows = self.records(kind, source)

                def cli(action, *flags, data=target_data):
                    return subprocess.run(
                        [sys.executable, '-B', '-m', 'apps.native.planning_backup', action,
                         kind, str(output), *flags],
                        env={**os.environ, 'XDG_DATA_HOME': str(data)}, capture_output=True,
                        text=True, timeout=10)

                result = cli('export', data=source_data)
                self.assertEqual(result.returncode, 0, result.stderr)
                result = cli('inspect')
                self.assertEqual(result.returncode, 0, result.stderr)
                inspected = json.loads(result.stdout)
                self.assertEqual((inspected['app'], inspected['count']), (kind, 1))
                self.assertEqual(inspected['sha256'],
                                 hashlib.sha256(b''.join(output.read_bytes().splitlines(keepends=True)[:-1])).hexdigest())
                self.assertNotEqual(cli('restore').returncode, 0)
                self.assertFalse((target_data / 'marshmallow' / kind).exists())
                result = cli('restore', '--merge')
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(json.loads(result.stdout), dict(app=kind, added=1, skipped=0, conflicts=0))
                with patch.dict(os.environ, {'XDG_DATA_HOME': str(target_data)}):
                    with closing(factory(backup.DATA_PATHS[kind]())) as target:
                        self.assertEqual(self.records(kind, target), rows)

    def test_restore_distinguishes_same_revision_content_and_revision_conflicts(self):
        for kind in ('calendar', 'tasks'):
            with self.subTest(kind=kind):
                source = self.store(kind, kind + '-collision-source')
                target = self.store(kind, kind + '-collision-target')
                path = self.root / (kind + '-collision.jsonl')
                for title in ('same', 'revision', 'content', 'new'):
                    if kind == 'calendar':
                        source.save('', 0, '2026-12-08', title, True, '', '', '')
                    else:
                        source.quick_add(title)
                backup.export_backup(kind, source, path)
                rows = self.records(kind, source)
                for row in rows:
                    if row['title'] == 'new':
                        continue
                    current = dict(row)
                    if row['title'] == 'revision':
                        current['revision'] += 1
                    if row['title'] == 'content':
                        current['title'] = 'local edit'
                    fields = backup.FIELDS[kind]
                    target.db.execute('INSERT INTO ' + backup.TABLES[kind]
                                      + ' (' + ','.join(fields) + ') VALUES ('
                                      + ','.join('?' for _ in fields) + ')',
                                      tuple(current[field] for field in fields))
                before = {r['id']: r for r in self.records(kind, target)}
                self.assertEqual(backup.restore_backup(kind, target, path),
                                 dict(added=1, skipped=3, conflicts=2))
                after = {r['id']: r for r in self.records(kind, target)}
                self.assertTrue(all(after[key] == row for key, row in before.items()))
                self.assertEqual(len(after), 4)
                self.assertEqual(backup.restore_backup(kind, target, path),
                                 dict(added=0, skipped=4, conflicts=2))
