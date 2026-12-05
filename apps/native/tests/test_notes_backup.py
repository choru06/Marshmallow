import json
import os
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from apps.native.notes_store import NotesStore, NotesError
from apps.native.notes_backup import export_notes, import_notes


class NotesBackupTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.store = NotesStore(self.root / "notes.sqlite3")
        self.addCleanup(self.store.close)
        self.file = self.root / "backup.json"

    def test_roundtrip_metadata_and_idempotent_merge(self):
        first = self.store.save("", 0, "한글 Café", "본문\n😀")
        first = self.store.set_pinned(first["id"], 1, True)
        second = self.store.save("", 0, "휴지통", "secret")
        second = self.store.set_trashed(second["id"], 1, True)
        self.assertEqual(export_notes(self.store, self.file), 2)
        self.assertEqual(self.file.stat().st_mode & 0o777, 0o600)
        other = NotesStore(self.root / "other.sqlite3")
        self.addCleanup(other.close)
        self.assertEqual(import_notes(other, self.file), {"added": 2, "skipped": 0})
        self.assertEqual(other.get(first["id"]), first)
        self.assertEqual(other.get(second["id"]), second)
        newer = other.save(first["id"], first["revision"], "newer", "keep")
        self.assertEqual(import_notes(other, self.file), {"added": 0, "skipped": 2})
        self.assertEqual(other.get(first["id"]), newer)

    def test_export_never_overwrites_or_leaves_partial_files(self):
        self.store.save("", 0, "note", "body")
        self.file.write_bytes(b"keep")
        with self.assertRaises(FileExistsError):
            export_notes(self.store, self.file)
        self.assertEqual(self.file.read_bytes(), b"keep")
        link = self.root / "link.json"
        link.symlink_to(self.file)
        with self.assertRaises(FileExistsError):
            export_notes(self.store, link)
        self.file.unlink()
        with patch("apps.native.notes_backup.MAX_BACKUP_BYTES", 20):
            with self.assertRaisesRegex(NotesError, "backup-limit"):
                export_notes(self.store, self.file)
        self.assertFalse(self.file.exists())
        self.assertFalse(list(self.root.glob(".mallow-notes-*")))

    def test_invalid_backup_rejected_before_any_write(self):
        note = self.store.save("", 0, "note", "body")
        export_notes(self.store, self.file)
        original = json.loads(self.file.read_text())
        other = NotesStore(self.root / "other.sqlite3")
        self.addCleanup(other.close)
        for row in (note, dict(note, id="not-id"), dict(note, pinned=True), dict(note, updated=2**63),
                    dict(note, revision=0), dict(note, body="x" * 65537), dict(note, id="b"*32, body="\ud800")):
            self.file.write_text(json.dumps(dict(original, notes=[note, row])))
            with self.assertRaises(NotesError):
                import_notes(other, self.file)
            self.assertEqual(other.list(), [])
        for raw in ('{"format":"marshmallow-notes","version":1,"version":1,"notes":[]}',
                    '{"format":"marshmallow-notes","version":3,"notes":[]}', '[', 'NaN'):
            self.file.write_text(raw)
            with self.assertRaisesRegex(NotesError, "invalid-backup"):
                import_notes(other, self.file)
        self.assertEqual(other.list(), [])

    def test_import_capacity_and_transaction_rollback(self):
        first = self.store.save("", 0, "one", "")
        second = self.store.save("", 0, "two", "")
        export_notes(self.store, self.file)
        other = NotesStore(self.root / "other.sqlite3")
        self.addCleanup(other.close)
        existing = other.save("", 0, "existing", "keep")
        with patch("apps.native.notes_backup.MAX_NOTES", 2):
            with self.assertRaisesRegex(NotesError, "limit"):
                import_notes(other, self.file)
        self.assertEqual(other.list()[0]["id"], existing["id"])
        # Force the second insert to fail after the first has succeeded.
        last = max(first["id"], second["id"])
        other.db.execute(f"CREATE TRIGGER fail_second BEFORE INSERT ON notes WHEN NEW.id='{last}' "
                         "BEGIN SELECT RAISE(ABORT, 'test failure'); END")
        try:
            with self.assertRaises(sqlite3.Error):
                import_notes(other, self.file)
        finally:
            other.db.execute("DROP TRIGGER fail_second")
        self.assertEqual([n["id"] for n in other.list()], [existing["id"]])
        self.assertEqual(import_notes(other, self.file)["added"], 2)
        self.assertEqual(other.get(first["id"]), first)
        self.assertEqual(other.get(second["id"]), second)

    def test_import_rejects_special_files_and_size_limit(self):
        self.file.write_text("{}")
        link = self.root / "link.json"
        link.symlink_to(self.file)
        fifo = self.root / "fifo"
        os.mkfifo(fifo)
        with self.assertRaises(OSError):
            import_notes(self.store, link)
        with self.assertRaisesRegex(NotesError, "invalid-backup"):
            import_notes(self.store, fifo)
        with patch("apps.native.notes_backup.MAX_BACKUP_BYTES", 1):
            with self.assertRaisesRegex(NotesError, "backup-limit"):
                import_notes(self.store, self.file)
