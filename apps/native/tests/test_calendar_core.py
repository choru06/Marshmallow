import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from apps.native.calendar_core import CalendarStore, civil, view_days, step_date, shift_day, step_month, event_content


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

    def test_month_navigation_retains_preferred_day(self):
        for year, february in ((2024, '29'), (2025, '28')):
            day = f'{year}-01-31'
            feb = step_month(day, 1, 31)
            self.assertEqual(feb, f'{year}-02-{february}')
            self.assertEqual(step_month(feb, 1, 31), f'{year}-03-31')
            self.assertEqual(step_month(feb, -1, 31), day)
            self.assertEqual(step_month(feb, 1, int(february)), f'{year}-03-{february}')
        self.assertEqual(step_month('1900-01-31', -1, 31), '1900-01-31')
        self.assertEqual(step_month('2100-12-01', 1, 1), '2100-12-01')
        for args in (('2024-02-29', 0, 31), ('2024-02-29', 1, 0),
                     ('2024-02-29', 1, 32), ('2024-02-29', 1, True),
                     ('2024-02-30', 1, 31)):
            with self.assertRaises(ValueError):
                step_month(*args)

    def test_preferred_month_day_and_civil_keyboard_navigation(self):
        for year, february in ((2024, 29), (2025, 28), (2100, 28)):
            january = f'{year}-01-31'
            feb = step_date(january, 1, False, 31)
            self.assertEqual(feb, f'{year}-02-{february}')
            self.assertEqual(step_date(feb, 1, False, 31), f'{year}-03-31')
            self.assertEqual(step_date(feb, -1, False, 31), january)
        self.assertEqual(step_date('1900-01-01', -1, False, 31), '1900-01-01')
        self.assertEqual(step_date('2100-12-30', 1, False, 30), '2100-12-31')
        self.assertEqual(shift_day('2024-02-28', 1), '2024-02-29')
        self.assertEqual(shift_day('2024-02-29', 1), '2024-03-01')
        self.assertEqual(shift_day('2024-03-01', -7), '2024-02-23')
        self.assertEqual(shift_day('1900-01-01', -7), '1900-01-01')
        self.assertEqual(shift_day('2100-12-31', 7), '2100-12-31')
        for value in (True, 0, 32, '31'):
            with self.assertRaises(ValueError):
                step_date('2024-01-31', 1, False, value)
        for amount in (True, 0, 2, -8):
            with self.assertRaises(ValueError):
                shift_day('2024-01-31', amount)

    def test_event_draft_validation_matches_save_without_writes(self):
        from itertools import product
        days = ('2024-02-29', '2025-02-29', '2100-12-31')
        for day, all_day, start, end, end_day, repeat, until in product(
                days, (True, False), ('09:00', '25:00'), ('10:00', '08:00'),
                ('', '2024-03-01'), ('none', 'weekly'), ('', '2024-03-02')):
            args = (day, '작업', all_day, start, end, '설명', end_day, repeat, until)
            before = self.store.db.total_changes
            try:
                expected = event_content(*args)
            except ValueError as error:
                self.assertEqual(self.store.db.total_changes, before)
                with self.assertRaises(ValueError) as saved:
                    self.store.save('', 0, *args)
                self.assertEqual(str(error), str(saved.exception))
            else:
                self.assertEqual(self.store.db.total_changes, before)
                event = self.store.save('', 0, *args)
                row = self.store.db.execute('SELECT day,title,allDay,start,end,details,endDay,repeat,repeatUntil FROM events WHERE id=?', (event,)).fetchone()
                self.assertEqual(tuple(row), expected)
                self.store.remove(event, 1)
        self.assertEqual(self.store.db.execute('SELECT count(*) FROM events').fetchone()[0], 0)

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

    def test_terminal_revision_remains_removable_without_allowing_mutation(self):
        from apps.native.calendar_core import MAX_REVISION
        event = self.add()
        self.store.db.execute('UPDATE events SET revision=? WHERE id=?', (MAX_REVISION-1, event))
        self.store.save(event, MAX_REVISION-1, '2026-12-07', 'new', True, '', '', '')
        self.assertEqual(self.store.view('2026-12-07', False)['events'][0]['revision'], MAX_REVISION)
        with self.assertRaisesRegex(ValueError, 'invalid-revision'):
            self.store.save(event, MAX_REVISION, '2026-12-07', 'other', True, '', '', '')
        with self.assertRaisesRegex(ValueError, 'conflict'):
            self.store.remove(event, MAX_REVISION-1)
        for invalid in (MAX_REVISION+1, True, 0):
            with self.assertRaisesRegex(ValueError, 'invalid-revision'):
                self.store.remove(event, invalid)
        self.store.remove(event, MAX_REVISION)
        self.assertEqual(self.store.view('2026-12-07', False)['events'], [])

    def test_row_byte_limit_preserves_maximal_unicode_and_rejects_corruption(self):
        from apps.native.calendar_core import MAX_EVENT_ROW_BYTES
        event = self.store.save('', 0, '2026-12-07', '😀' * 120, False,
                                '09:00', '10:00', '😀' * 2000,
                                '2026-12-07', 'monthly', '2027-12-07')
        self.assertEqual(self.store.db.getlimit(sqlite3.SQLITE_LIMIT_LENGTH), MAX_EVENT_ROW_BYTES)
        self.assertEqual(self.store.view('2026-12-07', False)['events'][0]['details'], '😀' * 2000)
        self.assertEqual(len(self.store.search('😀')), 1)
        with sqlite3.connect(self.path) as external:
            external.execute('PRAGMA ignore_check_constraints=ON')
            external.execute('UPDATE events SET details=CAST(zeroblob(?) AS TEXT) WHERE id=?',
                             (8 * 1024 * 1024, event))
        with self.assertRaises(sqlite3.DataError):
            self.store.view('2026-12-07', False)
        with self.assertRaises(sqlite3.DataError):
            self.store.search('😀')
        with sqlite3.connect(self.path) as external:
            self.assertEqual(external.execute('SELECT length(CAST(details AS BLOB)) FROM events').fetchone()[0],
                             8 * 1024 * 1024)
            external.execute("UPDATE events SET details='repaired'")
        self.assertEqual(self.store.view('2026-12-07', False)['events'][0]['details'], 'repaired')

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
