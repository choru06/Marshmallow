"""Canonical no-op saves must not retire another window's approved revision."""
from contextlib import ExitStack
from pathlib import Path
import tempfile
import unittest

from apps.native.calendar_core import CalendarStore, MAX_REVISION
from apps.native.task_store import TaskStore


class PlanningNoOpSaveTests(unittest.TestCase):
    def check_store(self, store_type, table, initial, equivalent, variants):
        with tempfile.TemporaryDirectory() as tmp, ExitStack() as stack:
            path = Path(tmp) / 'private' / 'test.db'
            first = store_type(path)
            stack.callback(first.close)
            second = store_type(path)
            stack.callback(second.close)
            for variant in variants:
                with self.subTest(table=table, variant=variant):
                    key = first.save('', 0, *initial)
                    before = first.db.total_changes
                    self.assertEqual(first.save(key, 1, *equivalent), key)
                    self.assertEqual(first.db.total_changes, before)
                    self.assertEqual(first.db.execute(
                        f'SELECT revision FROM {table} WHERE id=?', (key,)).fetchone()[0], 1)
                    second.save(key, 1, *variant)
                    self.assertEqual(first.db.execute(
                        f'SELECT revision FROM {table} WHERE id=?', (key,)).fetchone()[0], 2)
                    # Even identical current content cannot authorize a stale revision.
                    for args in (initial, variant):
                        with self.assertRaisesRegex(ValueError, '^conflict$'):
                            first.save(key, 1, *args)
                    before = first.db.total_changes
                    first.save(key, 2, *variant)
                    self.assertEqual(first.db.total_changes, before)
                    with self.assertRaisesRegex(ValueError, '^conflict$'):
                        first.save('f' * 32, 1, *initial)
                    first.db.execute(f'UPDATE {table} SET revision=? WHERE id=?', (MAX_REVISION, key))
                    with self.assertRaisesRegex(ValueError, '^invalid-revision$'):
                        first.save(key, MAX_REVISION, *variant)
                    self.assertFalse(first.db.in_transaction)

    def test_tasks(self):
        initial = ('모델링', '프로젝트', '2026-12-09', '설명', '- [ ] UV')
        equivalent = (' 모델링 ', ' 프로젝트 ', '2026-12-09', '설명', '- [ ] UV  \n\n')
        variants = [('수정', *initial[1:]), (initial[0], '새 프로젝트', *initial[2:]),
                    (*initial[:2], '2026-12-10', *initial[3:]),
                    (*initial[:3], '새 메모', initial[4]), (*initial[:4], '- [x] UV')]
        self.check_store(TaskStore, 'tasks', initial, equivalent, variants)

    def test_events(self):
        initial = ('2026-12-09', '일정', True, '', '', '설명', '2026-12-09', 'none', '')
        equivalent = ('2026-12-09', ' 일정 ', True, '08:00', '09:00', '설명', '', 'none', '2027-01-01')
        variants = [('2026-12-10', *initial[1:6], '2026-12-10', *initial[7:]),
                    (initial[0], '새 제목', *initial[2:]),
                    (*initial[:2], False, '09:00', '10:00', *initial[5:]),
                    (*initial[:5], '새 메모', *initial[6:]),
                    (*initial[:6], '2026-12-10', 'none', ''),
                    (*initial[:7], 'weekly', '2027-01-01'),
                    (*initial[:7], 'monthly', '2027-01-01')]
        self.check_store(CalendarStore, 'events', initial, equivalent, variants)

    def test_maximum_unicode_content_does_not_exceed_sqlite_row_limit(self):
        task = ('😀' * 160, '😀' * 80, '2026-12-09', '😀' * 2000,
                '\n'.join('- [ ] ' + '😀' * 120 for _ in range(32)))
        event = ('2026-12-09', '😀' * 120, False, '09:00', '10:00', '😀' * 2000,
                 '2026-12-09', 'weekly', '2027-01-01')
        for store_type, args in ((TaskStore, task), (CalendarStore, event)):
            with self.subTest(store=store_type), tempfile.TemporaryDirectory() as tmp:
                store = store_type(Path(tmp) / 'private' / 'test.db')
                try:
                    key = store.save('', 0, *args)
                    before = store.db.total_changes
                    self.assertEqual(store.save(key, 1, *args), key)
                    self.assertEqual(store.db.total_changes, before)
                finally:
                    store.close()
