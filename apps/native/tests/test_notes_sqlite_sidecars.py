"""Real SQLite FIFO, private auxiliary files and hot-journal recovery."""
import os
import stat
import sys
import sqlite3
import subprocess
import tempfile
import unittest
from pathlib import Path
from contextlib import closing

from apps.native.notes_store import NotesStore, PrivateStorageIdentity
from apps.native.notes_drafts import DraftStore
from apps.native.task_store import TaskStore


STORES = {'notes': NotesStore, 'draft': DraftStore, 'tasks': TaskStore}
WRITE = {
    'notes': lambda store: store.save('', 0, 'original', 'keep'),
    'draft': lambda store: store.checkpoint('original', 'keep'),
    'tasks': lambda store: store.quick_add('original'),
}
CHILD = '''import os, sys
from pathlib import Path
from contextlib import closing
from apps.native.notes_store import NotesStore
from apps.native.notes_drafts import DraftStore
from apps.native.task_store import TaskStore
kind, stage, value = sys.argv[1:]
path = Path(value)
store_class = {'notes': NotesStore, 'draft': DraftStore, 'tasks': TaskStore}[kind]
try:
    with closing(store_class(path)) as store:
        if stage == 'write':
            if kind == 'draft':
                store.claim()
            os.mkfifo(str(path)+'-journal', 0o600)
            if kind == 'notes':
                store.save('', 0, 'new', 'unexpected')
            elif kind == 'draft':
                store.checkpoint('new', 'unexpected')
            else:
                store.quick_add('new')
except ValueError as error:
    if str(error) != 'unsafe-storage':
        raise
    print('unsafe-storage')
else:
    print('accepted')
'''


class SidecarTests(unittest.TestCase):
    def exercise_fifo(self, kind, stage):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'store.sqlite3'
            with closing(STORES[kind](path)) as store:
                WRITE[kind](store)
            journal = Path(str(path) + '-journal')
            if stage == 'open':
                os.mkfifo(journal, 0o600)
            try:
                # A regression must fail rather than hang the test runner.
                result = subprocess.run([sys.executable, '-B', '-c', CHILD, kind, stage, str(path)],
                                        capture_output=True, text=True, timeout=5)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(result.stdout.strip(), 'unsafe-storage')
                self.assertTrue(stat.S_ISFIFO(journal.lstat().st_mode))
            finally:
                if journal.exists():
                    journal.unlink()
            with closing(sqlite3.connect(path)) as db:
                table = {'notes': 'notes', 'draft': 'draft', 'tasks': 'tasks'}[kind]
                self.assertEqual(db.execute('SELECT title FROM ' + table).fetchall(), [('original',)])

    def test_notes_open_fifo(self):
        self.exercise_fifo('notes', 'open')

    def test_draft_open_fifo(self):
        self.exercise_fifo('draft', 'open')

    def test_tasks_open_fifo(self):
        self.exercise_fifo('tasks', 'open')

    def test_notes_write_fifo(self):
        self.exercise_fifo('notes', 'write')

    def test_draft_write_fifo(self):
        self.exercise_fifo('draft', 'write')

    def test_tasks_write_fifo(self):
        self.exercise_fifo('tasks', 'write')

    def test_shared_identity_rejects_unsafe_sidecar_types(self):
        for suffix in ('-journal', '-wal', '-shm'):
            for kind in ('symlink', 'hardlink', 'directory', 'public'):
                with self.subTest(suffix=suffix, kind=kind), tempfile.TemporaryDirectory() as tmp:
                    path = Path(tmp) / 'store.sqlite3'
                    storage = PrivateStorageIdentity(path)
                    target = Path(tmp) / 'important'
                    target.write_bytes(b'keep')
                    target.chmod(0o600)
                    side = Path(str(path) + suffix)
                    if kind == 'symlink':
                        side.symlink_to(target)
                    elif kind == 'hardlink':
                        os.link(target, side)
                    elif kind == 'directory':
                        side.mkdir(mode=0o700)
                    else:
                        side.write_bytes(b'keep')
                        side.chmod(0o644)
                    with self.assertRaisesRegex(ValueError, 'unsafe-storage'):
                        storage.check()
                    self.assertEqual(target.read_bytes(), b'keep')
                    self.assertTrue(side.exists())
                    if kind == 'directory':
                        side.rmdir()
                    else:
                        side.unlink()
                    # An observed unsafe store is not silently reactivated.
                    with self.assertRaisesRegex(ValueError, 'unsafe-storage'):
                        storage.check()

    def test_normal_journal_and_wal_concurrency(self):
        for mode in ('delete', 'wal'):
            with self.subTest(mode=mode), tempfile.TemporaryDirectory() as tmp:
                path = Path(tmp) / 'store.sqlite3'
                with closing(NotesStore(path)) as store:
                    store.save('', 0, 'original', 'keep')
                with closing(sqlite3.connect(path, isolation_level=None)) as writer:
                    self.assertEqual(writer.execute('PRAGMA journal_mode=' + mode).fetchone()[0], mode)
                    writer.execute('BEGIN IMMEDIATE')
                    writer.execute("UPDATE notes SET body='pending'")
                    with closing(NotesStore(path)) as reader:
                        self.assertEqual(reader.db.execute('SELECT body FROM notes').fetchone()[0], 'keep')
                        writer.execute('COMMIT')
                        self.assertEqual(reader.db.execute('SELECT body FROM notes').fetchone()[0], 'pending')

    def test_real_hot_journal_recovery_preserved(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'store.sqlite3'
            with closing(NotesStore(path)) as store:
                for i in range(20):
                    store.save('', 0, str(i), 'x' * 60000)
            code = '''import os, sqlite3, sys
db = sqlite3.connect(sys.argv[1], isolation_level=None)
db.execute('PRAGMA cache_size=5')
db.execute('PRAGMA synchronous=FULL')
db.execute('BEGIN IMMEDIATE')
db.execute("UPDATE notes SET body=replace(body,'x','y')")
os._exit(0)
'''
            subprocess.run([sys.executable, '-B', '-c', code, str(path)], check=True, timeout=10)
            journal = Path(str(path) + '-journal')
            self.assertTrue(journal.is_file())
            self.assertNotEqual(journal.read_bytes()[:8], bytes(8))
            with closing(NotesStore(path)) as store:
                self.assertEqual(store.db.execute(
                    "SELECT count(*) FROM notes WHERE substr(body,1,1)='x'").fetchone()[0], 20)
                self.assertEqual(store.db.execute('PRAGMA integrity_check').fetchone()[0], 'ok')


if __name__ == '__main__':
    unittest.main()
