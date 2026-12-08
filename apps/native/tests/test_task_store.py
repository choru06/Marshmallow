import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from apps.native.task_store import TaskStore, checklist_items


class TasksTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / 'private/tasks.sqlite3'
        self.store = TaskStore(self.path)
        self.addCleanup(self.store.close)

    def add(self, title='작업', project='', planned='', checklist=''):
        return self.store.save('', 0, title, project, planned, '메모', checklist)

    def view(self, mode, project='', query=''):
        return self.store.view('2026-12-07', mode, project, query)

    def test_views_and_overdue(self):
        self.add('받은 편지함')
        self.add('오늘', '캐릭터', '2026-12-07')
        self.add('지연', '', '2026-12-06')
        self.add('예정', '캐릭터', '2026-12-08')
        self.assertEqual(self.view('all')['counts'], dict(inbox=1, today=2, upcoming=1, projects=2, done=0, all=4))
        self.assertEqual([r['title'] for r in self.view('today')['rows']], ['지연', '오늘'])
        self.assertEqual(len(self.view('projects', '캐릭터')['rows']), 2)
        self.assertEqual(len(self.view('projects', '다른')['rows']), 0)

    def test_checklist_and_search(self):
        self.add('모델링', '캐릭터', checklist='- [ ] UV\n- [x] 메시')
        row = self.view('all', query='캐릭터 uv')['rows'][0]
        self.assertEqual((row['checked'], row['total']), (1, 2))
        self.assertEqual(checklist_items(row['checklist'])[1]['title'], '메시')

    def test_completion_conflict_and_reopen(self):
        task = self.add()
        other = TaskStore(self.path)
        self.addCleanup(other.close)
        other.set_done(task, 1, True)
        with self.assertRaisesRegex(ValueError, 'conflict'):
            self.store.save(task, 1, '변경', '', '', '', '')
        self.assertEqual(self.view('done')['rows'][0]['revision'], 2)
        self.store.set_done(task, 2, False)
        self.assertEqual(self.view('inbox')['rows'][0]['revision'], 3)
        with self.assertRaisesRegex(ValueError, 'conflict'):
            other.remove(task, 2)
        self.store.remove(task, 3)
        self.assertFalse(self.view('all')['rows'])

    def test_validation_and_limit(self):
        for args in [(' ',), ('x', '', '2026-02-30'), ('x', '', '', 'bad'), ('x', '', '', '- [ ] x\n'*33)]:
            with self.assertRaises(ValueError):
                self.add(*args)
        with patch('apps.native.task_store.MAX_TASKS', 1):
            self.add()
            with self.assertRaisesRegex(ValueError, 'task-limit'):
                self.add()
        self.assertEqual(len(self.view('all')['rows']), 1)

    def test_unsafe_storage(self):
        link = self.path.parent / 'link.sqlite3'
        link.symlink_to(self.path)
        with self.assertRaises(ValueError):
            TaskStore(link)


class TaskStoreOpenTests(unittest.TestCase):
    def test_current_schema_opens_under_reserved_writer_lock(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'private/store.sqlite3'
            first = TaskStore(path)
            try:
                first.db.execute('BEGIN IMMEDIATE')
                other = TaskStore(path)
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
            first = TaskStore(path)
            try:
                first.db.execute('CREATE TABLE sqliteXunexpected(x)')
            finally:
                first.close()
            with self.assertRaisesRegex(ValueError, 'unsupported-schema'):
                TaskStore(path)


class DailyWorkflowTests(unittest.TestCase):
    def test_batch_schedule_and_checklist_revision(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = TaskStore(Path(tmp) / 'private/tasks.sqlite3')
            try:
                a = store.quick_add('A', '작업')
                b = store.save('', 0, 'B', '', '', '', '- [ ] 하나\n- [x] 둘')
                self.assertEqual(store.reschedule([(a, 1), (b, 1)], '2026-12-09'), 2)
                with self.assertRaisesRegex(ValueError, 'conflict'):
                    store.reschedule([(a, 2), (b, 1)], '2026-12-10')
                rows = store.view('2026-12-08', 'upcoming')['rows']
                self.assertEqual([r['planned'] for r in rows], ['2026-12-09'] * 2)
                store.toggle_item(b, 2, 0)
                row = next(r for r in store.view('2026-12-08', 'all')['rows'] if r['id'] == b)
                self.assertEqual(row['checked'], 2)
                self.assertEqual(row['revision'], 3)
                with self.assertRaisesRegex(ValueError, 'conflict'):
                    store.toggle_item(b, 2, 0)
                with self.assertRaises(ValueError):
                    store.reschedule([(a, 2), (a, 2)], '')
                self.assertEqual(store.view('2026-12-08', 'upcoming')['counts']['upcoming'], 2)
            finally:
                store.close()
