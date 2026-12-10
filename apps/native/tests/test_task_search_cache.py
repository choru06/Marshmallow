"""Bounded, exact body-normalization reuse must not change task snapshots."""
from pathlib import Path
from contextlib import closing
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from apps.native import task_store


class TaskSearchBodyReuseTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / 'private/tasks.sqlite3'
        self.store = task_store.TaskStore(self.path)
        self.addCleanup(self.store.close)

    def add(self, title, details, checklist='- [ ] UV'):
        return self.store.save('', 0, title, '', '', details, checklist)

    def view(self, query):
        return self.store.view('2026-12-09', 'all', '', query)

    def count(self, query):
        with patch.object(task_store, 'search_key', wraps=task_store.search_key) as normalize:
            result = self.view(query)
        return result, sum(len(call.args[0]) >= 256 for call in normalize.call_args_list)

    def test_repeated_unicode_body_and_checklist(self):
        body = ('Cafe\u0301 한 모델링 ' * 40)[:500]
        ids = [self.add(f'Task {i:03}', body, '- [x] UV' if i % 2 else '- [ ] UV')
               for i in range(50)]
        result, calls = self.count('café 한 uv')
        self.assertEqual(len(result['rows']), 50)
        self.assertEqual(sum(r['checked'] for r in result['rows']), 25)
        self.assertEqual(calls, 2)
        # The cache belongs to one observation, not an earlier revision.
        self.store.save(ids[0], 1, 'Task 000', '', '', 'replaced', '- [ ] UV')
        result, calls = self.count('café 한 uv')
        self.assertEqual(len(result['rows']), 49)
        self.assertEqual(calls, 2)

    def test_bound_and_exact_reuse(self):
        bodies = [('한글 ' * 100) + str(i) for i in range(17)]
        for i, body in enumerate(bodies):
            self.add(f'Task {i:03}', body)
        self.add('Task 018', bodies[0])
        result, calls = self.count('한글')
        self.assertEqual(len(result['rows']), 18)
        self.assertEqual(calls, 18)

    def test_distinct_checklists_do_not_alias(self):
        for i in range(8):
            self.add(f'Task {i:03}', '한글 ' * 100, '- [ ] UV' if i % 2 else '- [ ] mesh')
        self.assertEqual([r['title'] for r in self.view('한글 UV')['rows']],
                         [f'Task {i:03}' for i in range(1, 8, 2)])

    def test_metadata_match_skips_body_and_ascii_path(self):
        for i in range(4):
            self.add(f'Task {i:03}', '한글 ' * 100)
            self.add(f'Task ASCII {i:03}', 'ascii ' * 100)
        result, calls = self.count('task')
        self.assertEqual(len(result['rows']), 8)
        self.assertEqual(calls, 0)
        result, calls = self.count('ascii')
        self.assertEqual(len(result['rows']), 4)
        self.assertEqual(calls, 1)
        # An ASCII body should take the original cheap casefold path.
        result, calls = self.count('uv')
        self.assertEqual(len(result['rows']), 8)
        self.assertEqual(calls, 5)

    def test_normalizing_body_does_not_hold_read_lock(self):
        first = self.add('A', '한글 ' * 100)
        self.add('B', '한글 ' * 100)
        real_normalize = task_store.search_key
        changed = []
        with closing(sqlite3.connect(self.path, timeout=0.05, isolation_level=None)) as writer:
            def normalize(text):
                if len(text) >= 256 and text.startswith('한글') and not changed:
                    writer.execute("UPDATE tasks SET details='replaced' WHERE id=?", (first,))
                    changed.append(True)
                return real_normalize(text)
            with patch.object(task_store, 'search_key', side_effect=normalize):
                result = self.view('한글')
        self.assertEqual(changed, [True])
        self.assertEqual(len(result['rows']), 2)  # The original observation stays coherent.
        self.assertEqual(len(self.view('한글')['rows']), 1)
        self.assertFalse(self.store.db.in_transaction)
