import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from apps.native.calendar_core import CalendarStore, civil, view_days, step_date


class CalendarTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / 'private/events.sqlite3'
        self.store = CalendarStore(self.path)
        self.addCleanup(self.store.close)

    def add(self, day='2026-12-07', title='작업', all_day=True, start='', end=''):
        return self.store.save('', 0, day, title, all_day, start, end, '메모')

    def test_civil_leap_and_navigation(self):
        self.assertEqual(step_date('2024-01-31', 1, False), '2024-02-29')
        self.assertEqual(step_date('2025-01-31', 1, False), '2025-02-28')
        self.assertEqual(step_date('2026-12-31', 1, True), '2027-01-07')
        self.assertEqual(step_date('2100-12-31', 1, False), '2100-12-31')
        for value in ('2025-02-29', '2026-2-01', '1899-12-31', '20261207'):
            with self.assertRaises(ValueError):
                civil(value)

    def test_grid_and_agenda(self):
        self.add()
        self.add(title='회의', all_day=False, start='10:30', end='11:00')
        self.add(day='2026-12-08')
        self.add(day='2027-01-01')
        month = self.store.view('2026-12-07', False)
        self.assertEqual(len(month['days']), 42)
        self.assertEqual(month['days'][0]['iso'], '2026-11-30')
        self.assertEqual([r['title'] for r in month['events']], ['작업', '회의'])
        self.assertEqual(next(d['count'] for d in month['days'] if d['iso'] == '2026-12-08'), 1)
        week = self.store.view('2026-12-07', True)
        self.assertEqual(len(week['days']), 7)
        self.assertEqual(len(week['events']), 3)
        self.assertFalse(week['events'][1]['allDay'])

    def test_reopen_and_revision_conflict(self):
        event = self.add()
        other = CalendarStore(self.path)
        self.addCleanup(other.close)
        other.save(event, 1, '2026-12-08', '수정', True, '', '', '')
        with self.assertRaisesRegex(ValueError, 'conflict'):
            self.store.save(event, 1, '2026-12-07', '오래된 초안', True, '', '', '')
        with self.assertRaisesRegex(ValueError, 'conflict'):
            self.store.remove(event, 1)
        self.assertEqual(self.store.view('2026-12-08', False)['events'][0]['title'], '수정')
        self.store.remove(event, 2)
        self.assertEqual(other.view('2026-12-08', False)['events'], [])

    def test_validation_and_limit(self):
        for args in [('2026-12-07', '', True, '', ''), ('2026-12-07', 'x', False, '24:00', '24:01'),
                     ('2026-12-07', 'x', False, '09:00', '09:00'), ('2026-12-07', 'x'*121, True, '', '')]:
            with self.assertRaises(ValueError):
                self.add(*args)
        with patch('apps.native.calendar_core.MAX_EVENTS', 1):
            self.add()
            with self.assertRaisesRegex(ValueError, 'event-limit'):
                self.add()
        self.assertEqual(len(self.store.view('2026-12-07', False)['events']), 1)

    def test_unknown_schema_and_symlink_rejected(self):
        unknown = self.path.parent / 'unknown.sqlite3'
        db = sqlite3.connect(unknown)
        db.execute('CREATE TABLE unrelated(x)')
        db.close()
        unknown.chmod(0o600)
        with self.assertRaisesRegex(ValueError, 'unsupported-schema'):
            CalendarStore(unknown)
        link = self.path.parent / 'link.sqlite3'
        link.symlink_to(self.path)
        with self.assertRaises(ValueError):
            CalendarStore(link)
        self.assertEqual(self.store.view('2026-12-07', False)['events'], [])


class CalendarStoreOpenTests(unittest.TestCase):
    def test_current_schema_opens_under_reserved_writer_lock(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'private/store.sqlite3'
            first = CalendarStore(path)
            try:
                first.db.execute('BEGIN IMMEDIATE')
                other = CalendarStore(path)
                try:
                    self.assertFalse(other.db.in_transaction)
                finally:
                    other.close()
            finally:
                first.db.rollback()
                first.close()

    def test_nonreserved_sqlite_prefix_is_not_ignored(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'private/store.sqlite3'
            first = CalendarStore(path)
            try:
                first.db.execute('CREATE TABLE sqliteXunexpected(x)')
            finally:
                first.close()
            with self.assertRaisesRegex(ValueError, 'unsupported-schema'):
                CalendarStore(path)

    def test_migration_rechecks_after_another_connection_migrates(self):
        from contextlib import contextmanager
        from apps.native.calendar_core import SCHEMA
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'private/store.sqlite3'
            path.parent.mkdir(mode=0o700)
            db = sqlite3.connect(path)
            try:
                db.execute(SCHEMA)
                db.execute('PRAGMA user_version=1')
                db.execute("INSERT INTO events VALUES ('a',1,'2026-12-09','event',1,'','','')")
                db.commit()
            finally:
                db.close()
            path.chmod(0o600)

            class InterleavedStore(CalendarStore):
                @contextmanager
                def transaction(self, *, write=True):
                    with super().transaction(write=write):
                        yield
                    if not write:
                        other = CalendarStore(path)
                        other.close()

            store = InterleavedStore(path)
            try:
                self.assertEqual(store.db.execute('PRAGMA user_version').fetchone()[0], 2)
                self.assertEqual(tuple(store.db.execute(
                    'SELECT day,endDay,repeat FROM events').fetchone()),
                    ('2026-12-09','2026-12-09','none'))
            finally:
                store.close()
