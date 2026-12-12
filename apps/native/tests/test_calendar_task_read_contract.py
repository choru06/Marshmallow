"""Malformed stored scalars must fail as recoverable errors before UI publication."""
from pathlib import Path
import sqlite3
import tempfile
import unittest

from apps.native.calendar_core import CalendarStore
from apps.native.task_store import TaskStore


DAY = '2026-12-10'
EVENT = ('a' * 32, 1, DAY, 'match', 1, '', '', 'body', DAY, 'none', '')
TASK = ('b' * 32, 1, 'match', 'project', DAY, 'body', '- [ ] mesh', 0)


class PlanningReadContractTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.calendar = CalendarStore(self.root / 'calendar' / 'events.sqlite')
        self.tasks = TaskStore(self.root / 'tasks' / 'tasks.sqlite')
        self.addCleanup(self.calendar.close)
        self.addCleanup(self.tasks.close)
        self.calendar.db.execute('INSERT INTO events VALUES (?,?,?,?,?,?,?,?,?,?,?)', EVENT)
        self.tasks.db.execute('INSERT INTO tasks VALUES (?,?,?,?,?,?,?,?)', TASK)

    def corrupt(self, store, table, field, value, original, operation):
        # SQLite's declared affinity does not reject BLOBs in TEXT columns;
        # an externally edited database can also violate CHECK constraints.
        store.db.execute('PRAGMA ignore_check_constraints=ON')
        try:
            store.db.execute(f'UPDATE {table} SET {field}=?', (value,))
        finally:
            store.db.execute('PRAGMA ignore_check_constraints=OFF')
        before = tuple(store.db.execute(f'SELECT * FROM {table}').fetchone())
        try:
            with self.assertRaises(ValueError):
                operation()
            self.assertEqual(tuple(store.db.execute(f'SELECT * FROM {table}').fetchone()), before)
            self.assertFalse(store.db.in_transaction)
        finally:
            store.db.execute(f'UPDATE {table} SET {field}=?', (original,))

    def test_calendar_search_and_view_reject_invalid_observed_types(self):
        cases = [('title', b'match', 'match'), ('details', b'body', 'body'),
                 ('start', b'09:00', ''), ('revision', 1.5, 1),
                 ('revision', 2**53, 1), ('allDay', 2, 1),
                 ('id', 'invalid', EVENT[0]), ('repeat', 'unknown', 'none')]
        for field, value, original in cases:
            for operation in (lambda: self.calendar.search('match'),
                              lambda: self.calendar.view(DAY, False),
                              lambda: self.calendar.view(DAY, True)):
                with self.subTest(field=field, value=value, operation=operation.__code__.co_firstlineno):
                    self.corrupt(self.calendar, 'events', field, value, original, operation)
        self.assertEqual(len(self.calendar.search('match')), 1)
        self.assertEqual(len(self.calendar.view(DAY, False)['events']), 1)

    def test_task_view_rejects_invalid_metadata_and_selected_payload(self):
        cases = [('title', b'match', 'match'), ('project', b'project', 'project'),
                 ('planned', b'2026-12-10', DAY), ('planned', 'bad', DAY),
                 ('details', b'body', 'body'), ('checklist', b'- [ ] mesh', '- [ ] mesh'),
                 ('revision', 1.5, 1), ('revision', 2**53, 1),
                 ('done', 2, 0), ('id', 'invalid', TASK[0])]
        for field, value, original in cases:
            for query in ('', 'match'):
                with self.subTest(field=field, value=value, query=query):
                    self.corrupt(self.tasks, 'tasks', field, value, original,
                                 lambda: self.tasks.view(DAY, 'all', '', query))
        self.assertEqual(len(self.tasks.view(DAY, 'all')['rows']), 1)

    def test_task_hidden_payload_remains_lazy_but_metadata_is_checked(self):
        self.tasks.db.execute('UPDATE tasks SET done=1, details=?', (sqlite3.Binary(b'body'),))
        self.assertEqual(self.tasks.view(DAY, 'all')['counts']['done'], 1)
        with self.assertRaises(ValueError):
            self.tasks.view(DAY, 'done', '', 'match')
        self.corrupt(self.tasks, 'tasks', 'project', b'project', 'project',
                     lambda: self.tasks.view(DAY, 'all'))
        self.assertEqual(self.tasks.view(DAY, 'all')['rows'], [])

    def test_terminal_revision_and_valid_unicode_are_still_readable(self):
        for store, table in ((self.calendar, 'events'), (self.tasks, 'tasks')):
            store.db.execute(f'UPDATE {table} SET title=?,details=?,revision=?',
                             ('한 match', '카페 café 😀', 2**53 - 1))
        self.assertEqual(self.calendar.search('한')[0]['revision'], 2**53 - 1)
        self.assertEqual(self.calendar.view(DAY, True)['events'][0]['title'], '한 match')
        self.assertEqual(self.tasks.view(DAY, 'all', '', 'café')['rows'][0]['revision'], 2**53 - 1)


if __name__ == '__main__':
    unittest.main()
