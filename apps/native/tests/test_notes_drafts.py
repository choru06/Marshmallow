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
