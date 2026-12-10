"""A successful SQLite COMMIT is not confirmation of a retired pathname."""
import json
import sqlite3
import tempfile
import unittest
from pathlib import Path

from apps.native.notes_store import NotesStore, NotesError
from apps.native.notes_backup import import_notes


class CommitProxy:
    def __init__(self, db, callback):
        self.db = db
        self.callback = callback
        self.rollbacks = 0

    def __getattr__(self, name):
        return getattr(self.db, name)

    def execute(self, sql, *args):
        if sql == 'ROLLBACK':
            self.rollbacks += 1
        if sql == 'COMMIT':
            return self.callback(self.db)
        return self.db.execute(sql, *args)


class NotesCommitTests(unittest.TestCase):
    def test_committed_write_in_retired_store_is_not_success(self):
        for action in ('insert', 'save', 'trash', 'pin', 'tags', 'restore'):
            with self.subTest(action=action), tempfile.TemporaryDirectory() as tmp:
                path = Path(tmp) / 'private/notes.sqlite3'
                store = NotesStore(path)
                try:
                    old = store.save('', 0, 'before', 'body')
                    retired = path.with_name('retired.sqlite3')
                    backup = Path(tmp) / 'restore.json'
                    backup.write_text(json.dumps(dict(format='marshmallow-notes',
                        version=2, notes=[dict(old, id='a'*32)])), encoding='utf-8')

                    def replace_after_commit(db):
                        result = db.execute('COMMIT')
                        path.rename(retired)
                        path.write_bytes(b'replacement')
                        path.chmod(0o600)
                        return result

                    proxy = store.db = CommitProxy(store.db, replace_after_commit)
                    actions = {
                        'insert': lambda: store.save('', 0, 'new', 'body'),
                        'save': lambda: store.save(old['id'], 1, 'updated', 'body'),
                        'trash': lambda: store.set_trashed(old['id'], 1, True),
                        'pin': lambda: store.set_pinned(old['id'], 1, True),
                        'tags': lambda: store.set_tags(old['id'], 1, 'tag'),
                        'restore': lambda: import_notes(store, backup),
                    }
                    with self.assertRaisesRegex(NotesError, 'write-uncertain'):
                        actions[action]()
                    self.assertFalse(proxy.in_transaction)
                    self.assertEqual(proxy.rollbacks, 0)
                    self.assertEqual(path.read_bytes(), b'replacement')
                    self.assertTrue(store._invalid)
                    path.unlink()
                    retired.rename(path)
                    with self.assertRaisesRegex(NotesError, 'unsafe-storage'):
                        store.save('', 0, 'late', '')
                finally:
                    store.close()

    def test_commit_error_after_auto_rollback_is_preserved(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = NotesStore(Path(tmp) / 'private/notes.sqlite3')
            try:
                error = sqlite3.OperationalError('original disk error')

                def auto_rollback(db):
                    db.execute('ROLLBACK')
                    raise error

                proxy = store.db = CommitProxy(store.db, auto_rollback)
                with self.assertRaises(sqlite3.OperationalError) as caught:
                    store.save('', 0, 'new', 'body')
                self.assertIs(caught.exception, error)
                self.assertEqual(proxy.rollbacks, 0)
                self.assertEqual(proxy.db.execute('SELECT count(*) FROM notes').fetchone()[0], 0)
            finally:
                store.close()

    def test_successful_commit_preserves_snapshot(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = NotesStore(Path(tmp) / 'private/notes.sqlite3')
            try:
                row = store.save('', 0, 'new', 'body')
                self.assertEqual(store.get(row['id']), row)
                self.assertFalse(store.db.in_transaction)
            finally:
                store.close()
