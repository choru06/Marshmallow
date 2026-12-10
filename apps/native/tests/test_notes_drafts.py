import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from contextlib import closing

from apps.native.notes_store import NotesError, NotesStore, MAX_BODY
from apps.native.notes_drafts import DraftStore, SCHEMA


class NotesDraftTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / "draft.sqlite3"

    def test_abrupt_exit_recovers_only_committed_draft(self):
        code = """from apps.native.notes_drafts import DraftStore
import os, sys
store = DraftStore(sys.argv[1])
store.checkpoint('한글', '😀 draft')
os._exit(0)
"""
        subprocess.run([sys.executable, "-B", "-c", code, str(self.path)], check=True)
        with closing(DraftStore(self.path)) as store:
            self.assertTrue(store.pending)
            with self.assertRaisesRegex(NotesError, "draft-pending"):
                store.checkpoint("new", "must not overwrite")
            with self.assertRaisesRegex(NotesError, "draft-pending"):
                store.clear()
            self.assertEqual(store.claim(), {"title": "한글", "body": "😀 draft"})
            self.assertFalse(store.pending)
            # Claiming does not erase the recovery copy.
        with closing(DraftStore(self.path)) as store:
            self.assertTrue(store.pending)
            store.discard_pending()
        with closing(DraftStore(self.path)) as store:
            self.assertFalse(store.pending)
            self.assertIsNone(store.snapshot)

    def test_concurrent_window_cannot_overwrite(self):
        with closing(DraftStore(self.path)) as first:
            first.checkpoint("first", "private")
            with self.assertRaisesRegex(NotesError, "draft-in-use"):
                DraftStore(self.path)
            self.assertEqual(first.snapshot, {"title": "first", "body": "private"})
        with closing(DraftStore(self.path)) as second:
            self.assertEqual(second.claim()["body"], "private")

    def test_checkpoint_replaces_and_invalid_edit_keeps_previous(self):
        with closing(DraftStore(self.path)) as store:
            store.checkpoint("one", "first")
            store.checkpoint("two", "second")
            for title, body in [("x" * 121, ""), ("", "x" * (MAX_BODY + 1)), ("", "\0")]:
                with self.assertRaisesRegex(NotesError, "invalid-content"):
                    store.checkpoint(title, body)
                self.assertEqual(store.snapshot, {"title": "two", "body": "second"})
            store.clear()
            store.clear()
            self.assertIsNone(store.snapshot)
            # An intentionally emptied existing note is still recoverable.
            store.checkpoint("", "")
        with closing(DraftStore(self.path)) as store:
            self.assertTrue(store.pending)
            self.assertEqual(store.claim(), {"title": "", "body": ""})

    def test_recovery_is_separate_from_saved_notes(self):
        with closing(NotesStore(self.path.with_name("notes.sqlite3"))) as notes:
            saved = notes.save("", 0, "original", "saved body")
            with closing(DraftStore(self.path)) as draft:
                draft.checkpoint("original", "draft body")
                self.assertEqual(notes.get(saved["id"]), saved)
                self.assertEqual(len(notes.list()), 1)
            with closing(DraftStore(self.path)) as draft:
                recovered = draft.claim()
                copy = notes.save("", 0, recovered["title"], recovered["body"])
                draft.clear()
                self.assertNotEqual(copy["id"], saved["id"])
                self.assertEqual(notes.get(saved["id"]), saved)
                self.assertEqual(len(notes.list()), 2)
        with closing(DraftStore(self.path)) as draft:
            self.assertFalse(draft.pending)

    def test_unsafe_paths_and_unexpected_schema_are_not_changed(self):
        self.path.touch(mode=0o600)
        with sqlite3.connect(self.path) as db:
            db.execute(SCHEMA)
            db.execute("PRAGMA user_version=1")
            db.execute("INSERT INTO draft VALUES (1,'keep','private')")
            db.execute("CREATE TRIGGER unexpected AFTER INSERT ON draft BEGIN DELETE FROM draft; END")
        with self.assertRaisesRegex(NotesError, "unsupported-schema"):
            DraftStore(self.path)
        with sqlite3.connect(self.path) as db:
            self.assertEqual(db.execute("SELECT body FROM draft").fetchone()[0], "private")
        link = self.path.with_name("link.sqlite3")
        link.symlink_to(self.path)
        with self.assertRaisesRegex(NotesError, "unsafe-storage"):
            DraftStore(link)
        with closing(DraftStore(self.path.with_name("safe.sqlite3"))) as store:
            self.assertEqual(store.path.stat().st_mode & 0o777, 0o600)
            self.assertEqual(store.lock_path.stat().st_mode & 0o777, 0o600)

    def test_failed_write_keeps_previous_checkpoint(self):
        with closing(DraftStore(self.path)) as store:
            store.checkpoint("first", "keep")
            store.db.execute("CREATE TRIGGER fail_update BEFORE UPDATE ON draft BEGIN SELECT RAISE(ABORT, 'failure'); END")
            with self.assertRaises(sqlite3.Error):
                store.checkpoint("second", "lost")
            self.assertEqual(store.snapshot, {"title": "first", "body": "keep"})
            store.db.execute("DROP TRIGGER fail_update")
        with closing(DraftStore(self.path)) as store:
            self.assertEqual(store.claim()["body"], "keep")

    def test_recovery_rejects_hidden_or_multiple_slots_without_mutation(self):
        for slots in ((2,), (1, 2)):
            with self.subTest(slots=slots):
                path = self.path.with_name(f"slots-{len(slots)}.sqlite3")
                with closing(sqlite3.connect(path)) as db:
                    db.execute("PRAGMA ignore_check_constraints=ON")
                    db.execute(SCHEMA)
                    db.execute("PRAGMA user_version=1")
                    db.executemany("INSERT INTO draft VALUES (?, 'keep', 'private')", [(n,) for n in slots])
                    db.commit()
                path.chmod(0o600)
                before = path.read_bytes()
                with self.assertRaisesRegex(NotesError, "invalid-content"), closing(DraftStore(path)):
                    pass
                self.assertEqual(path.read_bytes(), before)
                # A rejected open releases the lock; retry reports corruption, not contention.
                with self.assertRaisesRegex(NotesError, "invalid-content"), closing(DraftStore(path)):
                    pass

    def test_recovery_bounds_sqlite_row_before_python_materialization(self):
        from apps.native.notes_store import MAX_TITLE
        title, body = '😀' * MAX_TITLE, '😀' * MAX_BODY
        with closing(DraftStore(self.path)) as store:
            self.assertEqual(store.db.getlimit(sqlite3.SQLITE_LIMIT_LENGTH), 4 * (MAX_TITLE + MAX_BODY) + 1024)
            store.checkpoint(title, body)
        with closing(DraftStore(self.path)) as store:
            self.assertEqual(store.claim(), {"title": title, "body": body})
        with closing(sqlite3.connect(self.path)) as db:
            db.execute("UPDATE draft SET body=CAST(zeroblob(?) AS TEXT)", (8 * 1024 * 1024,))
            db.commit()
        before = self.path.stat().st_size
        with self.assertRaisesRegex(NotesError, "invalid-content") as caught:
            DraftStore(self.path)
        self.assertIsInstance(caught.exception.__cause__, sqlite3.DataError)
        self.assertEqual(self.path.stat().st_size, before)
        with closing(sqlite3.connect(self.path)) as db:
            self.assertEqual(db.execute("SELECT length(CAST(body AS BLOB)) FROM draft").fetchone()[0], 8 * 1024 * 1024)
            db.execute("UPDATE draft SET body='repaired'")
            db.commit()
        with closing(DraftStore(self.path)) as store:
            self.assertEqual(store.claim()["body"], "repaired")

    def test_recovery_rejects_unexpected_sqlite_prefix_table(self):
        with closing(DraftStore(self.path)) as store:
            store.checkpoint("keep", "private")
        with closing(sqlite3.connect(self.path)) as db:
            db.execute("CREATE TABLE sqliteX (value TEXT)")
            db.execute("INSERT INTO sqliteX VALUES ('untouched')")
            db.commit()
        before = self.path.read_bytes()
        with self.assertRaisesRegex(NotesError, "unsupported-schema"), closing(DraftStore(self.path)):
            pass
        self.assertEqual(self.path.read_bytes(), before)


class DraftIdentityTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.folder = self.root / 'notes'
        self.folder.mkdir(mode=0o700)
        self.path = self.folder / 'draft.sqlite3'

    def replacement(self, path):
        path.rename(self.root / (path.name + '.old'))
        path.touch(mode=0o600)

    def test_replaced_lock_invalidates_old_window_even_on_noop(self):
        with closing(DraftStore(self.path)) as first:
            first.checkpoint('keep', 'original')
            self.replacement(first.lock_path)
            # The current window still owns the same database even though
            # the legacy lock name now points to a different inode.
            with self.assertRaisesRegex(NotesError, 'draft-in-use'), closing(DraftStore(self.path)):
                pass
            with self.assertRaisesRegex(NotesError, 'unsafe-storage'):
                first.checkpoint('keep', 'original')
            with self.assertRaisesRegex(NotesError, 'unsafe-storage'):
                first.checkpoint('stale', 'lost')
        with closing(DraftStore(self.path)) as store:
            self.assertEqual(store.claim()['body'], 'original')
            store.checkpoint('new', 'second')
        with closing(DraftStore(self.path)) as store:
            self.assertEqual(store.claim()['body'], 'second')

    def test_directory_replacement_prevents_checkpoint_to_retired_store(self):
        with closing(DraftStore(self.path)) as first:
            first.checkpoint('keep', 'original')
            retired = self.root / 'retired'
            self.folder.rename(retired)
            self.folder.mkdir(mode=0o700)
            with closing(DraftStore(self.path)) as second:
                second.checkpoint('new', 'second')
                with self.assertRaisesRegex(NotesError, 'unsafe-storage'):
                    first.checkpoint('stale', 'lost')
                self.assertEqual(second.snapshot['body'], 'second')
        with closing(DraftStore(retired / self.path.name)) as old:
            self.assertEqual(old.claim()['body'], 'original')

    def test_replaced_database_does_not_claim_stale_recovery(self):
        with closing(DraftStore(self.path)) as store:
            store.checkpoint('keep', 'original')
        with closing(DraftStore(self.path)) as store:
            self.replacement(self.path)
            with self.assertRaisesRegex(NotesError, 'unsafe-storage'):
                store.claim()
            self.assertTrue(store.pending)
        self.assertEqual(self.path.stat().st_size, 0)
        with closing(sqlite3.connect(self.root / (self.path.name + '.old'))) as old:
            self.assertEqual(old.execute('SELECT body FROM draft').fetchone()[0], 'original')

    def test_clear_and_discard_do_not_acknowledge_replaced_lock(self):
        for pending in (False, True):
            with self.subTest(pending=pending), tempfile.TemporaryDirectory(dir=self.root) as tmp:
                path = Path(tmp) / 'draft.sqlite3'
                with closing(DraftStore(path)) as store:
                    store.checkpoint('keep', 'original')
                with closing(DraftStore(path)) as store:
                    if not pending:
                        store.claim()
                    store.lock_path.rename(Path(tmp) / 'old.lock')
                    store.lock_path.touch(mode=0o600)
                    with self.assertRaisesRegex(NotesError, 'unsafe-storage'):
                        (store.discard_pending if pending else store.clear)()
                    self.assertEqual(store.pending, pending)
                with closing(DraftStore(path)) as store:
                    self.assertEqual(store.claim()['body'], 'original')

    def test_postcommit_replacement_is_failure_and_cannot_be_retried(self):
        from unittest.mock import Mock
        with closing(DraftStore(self.path)) as store:
            store.checkpoint('keep', 'original')
            connection = store.db
            def execute(*args, **kwargs):
                result = connection.execute(*args, **kwargs)
                self.replacement(store.lock_path)
                return result
            store.db = Mock(wraps=connection)
            store.db.execute.side_effect = execute
            with self.assertRaisesRegex(NotesError, 'unsafe-storage'):
                store.checkpoint('new', 'committed')
            store.lock_path.unlink()
            (self.root / (store.lock_path.name + '.old')).rename(store.lock_path)
            with self.assertRaisesRegex(NotesError, 'unsafe-storage'):
                store.checkpoint('new', 'retry')
            store.db.execute.assert_called_once()
        with closing(DraftStore(self.path)) as store:
            self.assertEqual(store.claim()['body'], 'committed')

    def test_lock_replaced_while_acquiring_fails_before_database_open(self):
        from unittest.mock import patch
        from apps.native import notes_drafts as drafts
        lock = self.path.with_suffix('.sqlite3.lock')
        flock = drafts.fcntl.flock
        def change(fd, operation):
            flock(fd, operation)
            self.replacement(lock)
        before = len(os.listdir('/proc/self/fd'))
        with patch.object(drafts.fcntl, 'flock', side_effect=change), \
                patch.object(drafts.sqlite3, 'connect', wraps=sqlite3.connect) as connect:
            with self.assertRaisesRegex(NotesError, 'unsafe-storage'):
                with closing(DraftStore(self.path)):
                    pass
            connect.assert_not_called()
        self.assertFalse(self.path.exists())
        self.assertEqual(len(os.listdir('/proc/self/fd')), before)

    def test_database_replaced_at_connect_is_not_initialized(self):
        from unittest.mock import patch
        connect = sqlite3.connect
        def change(path, **kwargs):
            self.replacement(path)
            return connect(path, **kwargs)
        before = len(os.listdir('/proc/self/fd'))
        with patch.object(sqlite3, 'connect', side_effect=change):
            with self.assertRaisesRegex(NotesError, 'unsafe-storage'):
                with closing(DraftStore(self.path)):
                    pass
        self.assertEqual(self.path.stat().st_size, 0)
        self.assertEqual(len(os.listdir('/proc/self/fd')), before)

    def test_lock_special_file_replacement_is_rejected_before_read_open(self):
        from unittest.mock import patch
        from apps.native import notes_drafts as drafts
        lock = self.path.with_suffix('.sqlite3.lock')
        private = drafts.private_path
        def change(path):
            result = private(path)
            if path == lock:
                result.unlink()
                os.mkfifo(result, 0o600)
            return result
        before = len(os.listdir('/proc/self/fd'))
        with patch.object(drafts, 'private_path', side_effect=change), \
                patch.object(drafts.os, 'open', wraps=os.open) as opened:
            with self.assertRaisesRegex(NotesError, 'unsafe-storage'):
                with closing(DraftStore(self.path)):
                    pass
            self.assertFalse(any(call.args[1] & os.O_RDWR for call in opened.call_args_list))
        self.assertEqual(len(os.listdir('/proc/self/fd')), before)
        self.assertFalse(self.path.exists())


    def test_removed_lock_cannot_admit_a_discard_in_another_process(self):
        with closing(DraftStore(self.path)) as first:
            first.checkpoint('keep', 'original')
            first.lock_path.unlink()
            code = """from apps.native.notes_drafts import DraftStore
from apps.native.notes_store import NotesError
import sys
try:
    store = DraftStore(sys.argv[1])
except NotesError as exc:
    print(exc.code)
else:
    store.discard_pending()
    store.close()
    print('discarded')
"""
            result = subprocess.run([sys.executable, '-B', '-c', code, str(self.path)],
                                    capture_output=True, text=True, check=True, timeout=5)
            self.assertEqual(result.stdout.strip(), 'draft-in-use')
        with closing(DraftStore(self.path)) as second:
            self.assertEqual(second.claim()['body'], 'original')

    def test_database_lock_is_specific_to_each_draft(self):
        with (closing(DraftStore(self.path)) as first,
              closing(DraftStore(self.path.with_name('second.sqlite3'))) as second):
            first.checkpoint('one', 'a')
            second.checkpoint('two', 'b')
            self.assertEqual(first.snapshot['body'], 'a')
            self.assertEqual(second.snapshot['body'], 'b')

    def test_database_replaced_while_acquiring_inode_lock(self):
        from unittest.mock import patch
        from apps.native import notes_drafts as drafts
        flock = drafts.fcntl.flock
        calls = []

        def change(fd, operation):
            flock(fd, operation)
            calls.append(fd)
            if len(calls) == 2:
                self.replacement(self.path)

        before = len(os.listdir('/proc/self/fd'))
        with patch.object(drafts.fcntl, 'flock', side_effect=change), \
                patch.object(drafts.sqlite3, 'connect', wraps=sqlite3.connect) as connect:
            with self.assertRaisesRegex(NotesError, 'unsafe-storage'), closing(DraftStore(self.path)):
                pass
            connect.assert_not_called()
        self.assertEqual(self.path.stat().st_size, 0)
        self.assertEqual(len(os.listdir('/proc/self/fd')), before)

    def test_inode_lock_contention_releases_descriptors_without_connecting(self):
        from unittest.mock import patch
        from apps.native import notes_drafts as drafts
        with closing(DraftStore(self.path)) as first:
            first.lock_path.unlink()
            before = len(os.listdir('/proc/self/fd'))
            with patch.object(drafts.sqlite3, 'connect', wraps=sqlite3.connect) as connect:
                with self.assertRaisesRegex(NotesError, 'draft-in-use'), closing(DraftStore(self.path)):
                    pass
                connect.assert_not_called()
            self.assertEqual(len(os.listdir('/proc/self/fd')), before)
