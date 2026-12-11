"""Real SQLite commit boundary: never acknowledge writes to a retired store."""
from contextlib import closing
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from apps.native import notes_backup
from apps.native.notes_store import NotesError, NotesStore


class CommitBoundaryTests(unittest.TestCase):
    def test_mutations_recheck_storage_after_real_commit(self):
        for operation in ('insert', 'save', 'trash', 'pin', 'tags', 'import'):
            with self.subTest(operation=operation), tempfile.TemporaryDirectory() as tmp:
                path = Path(tmp) / 'notes.sqlite3'
                displaced = path.with_name('displaced.sqlite3')
                with closing(NotesStore(path)) as store:
                    note = store.save('', 0, 'title', 'original')
                    note_id, revision = note['id'], note['revision']
                    original = store.db
                    commits, rollbacks = [], []

                    class Connection:
                        def __getattr__(self, name):
                            return getattr(original, name)

                        def execute(self, sql, *args):
                            result = original.execute(sql, *args)
                            if sql == 'COMMIT':
                                commits.append(True)
                                path.rename(displaced)
                                path.write_bytes(b'replacement')
                                path.chmod(0o600)
                            elif sql == 'ROLLBACK':
                                rollbacks.append(True)
                            return result

                    store.db = Connection()
                    imported = dict(note, id='f' * 32, body='imported')
                    actions = {
                        'insert': lambda: store.save('', 0, 'new', 'inserted'),
                        'save': lambda: store.save(note_id, revision, 'title', 'edited'),
                        'trash': lambda: store.set_trashed(note_id, revision, True),
                        'pin': lambda: store.set_pinned(note_id, revision, True),
                        'tags': lambda: store.set_tags(note_id, revision, 'tag'),
                        'import': lambda: notes_backup.import_notes(store, path.with_suffix('.json')),
                    }
                    with patch.object(notes_backup, '_read', return_value=[imported]):
                        with self.assertRaisesRegex(NotesError, 'write-uncertain'):
                            actions[operation]()
                    self.assertEqual(commits, [True])
                    self.assertEqual(rollbacks, [])
                    self.assertFalse(original.in_transaction)
                    self.assertEqual(path.read_bytes(), b'replacement')
                    # The old database remains recoverable; never delete or
                    # roll back a commit that already succeeded.
                    with closing(sqlite3.connect(displaced)) as db:
                        self.assertEqual(db.execute('PRAGMA integrity_check').fetchone(), ('ok',))
                        rows = db.execute('SELECT body,trashed,pinned,tags FROM notes ORDER BY body').fetchall()
                    expected = {
                        'insert': [('inserted', 0, 0, ''), ('original', 0, 0, '')],
                        'save': [('edited', 0, 0, '')],
                        'trash': [('original', 1, 0, '')],
                        'pin': [('original', 0, 1, '')],
                        'tags': [('original', 0, 0, 'tag')],
                        'import': [('imported', 0, 0, ''), ('original', 0, 0, '')],
                    }
                    self.assertEqual(rows, expected[operation])
                    path.unlink()
                    displaced.rename(path)
                    with self.assertRaisesRegex(NotesError, 'unsafe-storage'):
                        store.get(note_id)

    def test_sqlite_implicit_rollback_preserves_original_error(self):
        with tempfile.TemporaryDirectory() as tmp, closing(NotesStore(Path(tmp) / 'notes.sqlite3')) as store:
            store.db.execute("CREATE TRIGGER fixture BEFORE INSERT ON notes "
                             "BEGIN SELECT RAISE(ROLLBACK, 'fixture failure'); END")
            with self.assertRaisesRegex(sqlite3.IntegrityError, 'fixture failure'):
                store.save('', 0, 'title', 'body')
            self.assertFalse(store.db.in_transaction)
            store.db.execute('DROP TRIGGER fixture')
            note = store.save('', 0, 'title', 'retry')
            self.assertEqual(store.get(note['id']), note)


if __name__ == '__main__':
    unittest.main()
