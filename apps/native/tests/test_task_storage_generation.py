"""Planning stores must not keep using an observed retired database."""
import tempfile
import unittest
from pathlib import Path
from contextlib import closing
from unittest.mock import patch

from apps.native.task_store import TaskStore
from apps.native.calendar_core import CalendarStore
from apps.native import planning_backup


class PlanningStorageTests(unittest.TestCase):
    def exercise(self, kind, case):
        cls = TaskStore if kind == 'tasks' else CalendarStore
        def save(store, title):
            if kind == 'tasks':
                return store.quick_add(title)
            return store.save('', 0, '2026-12-09', title, True, '', '', '')
        def titles(store):
            if kind == 'tasks':
                return [r['title'] for r in store.view('2026-12-09', 'all')['rows']]
            return [r['title'] for r in store.view('2026-12-09', False)['events']]
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            path = root/'private'/'db.sqlite3'
            with closing(cls(path)) as store:
                save(store, 'old')
                if case == 'rollback':
                    with self.assertRaisesRegex(ValueError, 'unsafe-storage'):
                        with store.transaction():
                            store.db.execute('UPDATE '+planning_backup.TABLES[kind]+' SET title=?', ('bad',))
                            path.chmod(0o644)
                    self.assertFalse(store.db.in_transaction)
                    path.chmod(0o600)
                    with closing(cls(path)) as fresh:
                        self.assertEqual(titles(fresh), ['old'])
                    return
                if case == 'permissions':
                    path.chmod(0o644)
                    with self.assertRaisesRegex(ValueError, 'unsafe-storage'):
                        titles(store)
                    path.chmod(0o600)
                    with self.assertRaisesRegex(ValueError, 'unsafe-storage'):
                        titles(store)
                    return
                if case == 'parent':
                    path.parent.rename(root/'retired')
                else:
                    retired = path.with_name('retired')
                    path.rename(retired)
                with closing(cls(path)) as fresh:
                    save(fresh, 'new')
                    with self.assertRaisesRegex(ValueError, 'unsafe-storage'):
                        titles(store)
                    with self.assertRaisesRegex(ValueError, 'unsafe-storage'):
                        save(store, 'unexpected')
                    if kind == 'calendar':
                        with self.assertRaisesRegex(ValueError, 'unsafe-storage'):
                            store.search('old')
                    with self.assertRaisesRegex(ValueError, 'unsafe-storage'):
                        planning_backup.export_backup(kind, store, root/'out.jsonl')
                    self.assertFalse((root/'out.jsonl').exists())
                    self.assertEqual(titles(fresh), ['new'])
                if case == 'file':
                    path.unlink()
                    retired.rename(path)
                    with self.assertRaisesRegex(ValueError, 'unsafe-storage'):
                        titles(store)
                    with closing(cls(path)) as fresh:
                        self.assertEqual(titles(fresh), ['old'])

    def test_file_replacement_and_permanent_retirement(self):
        for kind in ('tasks','calendar'):
            with self.subTest(kind=kind):
                self.exercise(kind,'file')

    def test_parent_replacement(self):
        for kind in ('tasks','calendar'):
            with self.subTest(kind=kind):
                self.exercise(kind,'parent')

    def test_permissions(self):
        for kind in ('tasks','calendar'):
            with self.subTest(kind=kind):
                self.exercise(kind,'permissions')

    def test_transaction_rollback(self):
        for kind in ('tasks','calendar'):
            with self.subTest(kind=kind):
                self.exercise(kind,'rollback')

    def test_export_rechecks_storage_after_fsync(self):
        import os
        import stat
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            path = root/'private'/'db.sqlite3'
            with closing(TaskStore(path)) as store:
                store.quick_add('approved')
                sync = os.fsync
                def retire(fd):
                    sync(fd)
                    if stat.S_ISREG(os.fstat(fd).st_mode):
                        path.chmod(0o644)
                with patch.object(os,'fsync',side_effect=retire):
                    with self.assertRaisesRegex(ValueError,'unsafe-storage'):
                        planning_backup.export_backup('tasks', store, root/'out.jsonl')
                self.assertFalse((root/'out.jsonl').exists())
