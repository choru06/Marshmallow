from contextlib import contextmanager
import json
import os
import sqlite3
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from apps.native.notes_store import NotesStore, NotesError
from apps.native.notes_backup import export_notes, import_notes
from apps.native.notes_files import read_regular_file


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
        self.assertEqual(import_notes(other, self.file), {"added": 2, "skipped": 0, "conflicts": 0})
        self.assertEqual(other.get(first["id"]), first)
        self.assertEqual(other.get(second["id"]), second)
        self.assertEqual(import_notes(other, self.file), {"added": 0, "skipped": 2, "conflicts": 0})
        newer = other.save(first["id"], first["revision"], "newer", "keep")
        self.assertEqual(import_notes(other, self.file), {"added": 0, "skipped": 2, "conflicts": 1})
        self.assertEqual(other.get(first["id"]), newer)

    def test_same_revision_different_body_is_reported_without_overwrite(self):
        note = self.store.save("", 0, "note", "local")
        export_notes(self.store, self.file)
        backup = json.loads(self.file.read_text())
        backup["notes"][0]["body"] = "remote"
        self.file.write_text(json.dumps(backup))
        self.assertEqual(import_notes(self.store, self.file),
                         {"added": 0, "skipped": 1, "conflicts": 1})
        self.assertEqual(self.store.get(note["id"]), note)

    def test_export_does_not_publish_retired_store_after_sync(self):
        from apps.native.notes_documents import export_document
        from contextlib import closing
        import stat
        for kind in ("backup", "document"):
            with self.subTest(kind=kind), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                path = root / "notes.sqlite3"
                out = root / ("backup.json" if kind == "backup" else "note.txt")
                with closing(NotesStore(path)) as store:
                    note = store.save("", 0, "old", "private")
                    sync = os.fsync

                    def replace(fd):
                        sync(fd)
                        if stat.S_ISREG(os.fstat(fd).st_mode):
                            path.rename(root / "retired.sqlite3")

                    with patch("os.fsync", side_effect=replace):
                        with self.assertRaisesRegex(NotesError, "unsafe-storage"):
                            if kind == "backup":
                                export_notes(store, out)
                            else:
                                export_document(store, out, note["id"], 1)
                    self.assertFalse(out.exists())
                    self.assertFalse(list(root.glob(".mallow-notes-*")))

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


class NotesImportSnapshotTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.store = NotesStore(self.root / "notes.sqlite3")
        self.addCleanup(self.store.close)
        self.existing = self.store.save("", 0, "existing", "keep")

    def changing_read(self, path, replacement, split, *, restore_mtime=False):
        # Real unbuffered file descriptor, with a separate writer between two
        # reads. Inject the interleaving deterministically instead of racing a
        # thread and relying on the filesystem or scheduler being slow enough.
        from contextlib import contextmanager
        from unittest.mock import Mock

        fdopen = os.fdopen

        @contextmanager
        def open_source(fd, mode, **kwargs):
            with fdopen(fd, mode, buffering=0, **kwargs) as source:
                def read(size):
                    first = source.read(size if split is None else split)
                    before = path.stat()
                    if restore_mtime:
                        # Cross the Linux filesystem timestamp tick so the
                        # ctime-only regression does not depend on scheduling.
                        import time
                        time.sleep(.02)
                    path.write_bytes(replacement)
                    if restore_mtime:
                        os.utime(path, ns=(before.st_atime_ns, before.st_mtime_ns))
                        self.assertEqual(path.stat().st_mtime_ns, before.st_mtime_ns)
                    return first if split is None else first + source.read(size - len(first))
                wrapper = Mock(wraps=source)
                wrapper.read.side_effect = read
                yield wrapper

        return patch("apps.native.notes_files.os.fdopen", side_effect=open_source)

    def assert_store_unchanged(self):
        self.assertEqual([row["id"] for row in self.store.list()], [self.existing["id"]])
        self.assertEqual(self.store.get(self.existing["id"]), self.existing)
        self.assertFalse(self.store.db.in_transaction)

    def test_backup_rejects_valid_but_mixed_revision_before_insert(self):
        path = self.root / "backup.json"
        other = NotesStore(self.root / "source.sqlite3")
        self.addCleanup(other.close)
        note = other.save("", 0, "new", "AAAA")
        export_notes(other, path)
        original = path.read_bytes()
        replacement = original.replace(b'"body":"AAAA"', b'"body":"BBBB"')
        split = original.index(b"AAAA") + 2
        self.assertEqual(json.loads(original[:split] + replacement[split:])["notes"][0]["body"], "AABB")
        with self.changing_read(path, replacement, split, restore_mtime=True):
            with self.assertRaisesRegex(NotesError, "import-file-changed"):
                import_notes(self.store, path)
        self.assert_store_unchanged()
        self.assertEqual(import_notes(self.store, path), {"added": 1, "skipped": 0, "conflicts": 0})
        self.assertEqual(self.store.get(note["id"])["body"], "BBBB")

    def test_document_rejects_valid_but_mixed_text_before_save(self):
        from apps.native.notes_documents import import_document

        path = self.root / "memo.md"
        path.write_bytes(b"old content")
        os.utime(path, (1, 1))
        before = path.stat()
        with self.changing_read(path, b"new content", 2):
            with self.assertRaisesRegex(NotesError, "import-file-changed"):
                import_document(self.store, path)
        after = path.stat()
        self.assertTrue(os.path.samestat(before, after))
        self.assertEqual(after.st_size, before.st_size)
        self.assertNotEqual(after.st_mtime_ns, before.st_mtime_ns)
        self.assert_store_unchanged()
        self.assertEqual(import_document(self.store, path)["body"], "new content")

    def test_truncated_document_is_not_imported_as_partial_text(self):
        from apps.native.notes_documents import import_document

        path = self.root / "memo.txt"
        path.write_bytes(b"complete text")
        with self.changing_read(path, b"", 3):
            with self.assertRaisesRegex(NotesError, "import-file-changed"):
                import_document(self.store, path)
        self.assert_store_unchanged()

    def test_growing_file_still_reports_the_existing_size_limit(self):
        from apps.native.notes_files import read_regular_file

        path = self.root / "file.txt"
        # Cover both a read that crosses the limit and a file that grows
        # just after the last read, before the post-read descriptor check.
        for split in (2, None):
            with self.subTest(split=split):
                path.write_bytes(b"abcd")
                with self.changing_read(path, b"abcdefgh", split):
                    with self.assertRaisesRegex(NotesError, "document-limit"):
                        read_regular_file(path, 4, "invalid-document", "document-limit")


class NotesFileReadAllocationTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "backup.json"
        self.limit = 32 * 1024 * 1024

    def read(self, limit=None):
        return read_regular_file(self.path, self.limit if limit is None else limit,
                                 "invalid-backup", "backup-limit")

    def test_stable_files_request_only_observed_size_plus_one(self):
        fdopen = os.fdopen
        requests = []

        @contextmanager
        def observe(fd, mode, **kwargs):
            with fdopen(fd, mode, **kwargs) as source:
                with patch.object(source, "read", wraps=source.read) as read:
                    yield source
                    requests.extend(call.args[0] for call in read.call_args_list)

        for size in (0, 1, 1024, 65536, self.limit):
            with self.subTest(size=size):
                data = b"a" * size
                self.path.write_bytes(data)
                requests.clear()
                with patch("apps.native.notes_files.os.fdopen", side_effect=observe):
                    self.assertEqual(self.read(), data)
                self.assertEqual(requests, [size + 1])

    def test_underreported_size_is_a_hint_not_a_truncation_limit(self):
        # Some regular files (e.g. procfs) advertise zero size but return data.
        # Simulate that metadata using a real readable file and descriptor.
        actual_fstat = os.fstat
        actual_lstat = os.lstat

        def underreported(info):
            return SimpleNamespace(st_mode=info.st_mode, st_dev=info.st_dev,
                                   st_ino=info.st_ino, st_size=0,
                                   st_mtime_ns=info.st_mtime_ns, st_ctime_ns=info.st_ctime_ns)

        self.path.write_bytes(b"abcdef")
        with patch("apps.native.notes_files.os.fstat", side_effect=lambda fd: underreported(actual_fstat(fd))), \
                patch("apps.native.notes_files.os.lstat", side_effect=lambda path: underreported(actual_lstat(path))):
            self.assertEqual(self.read(6), b"abcdef")
            with self.assertRaisesRegex(NotesError, "backup-limit"):
                self.read(5)

    def test_growth_and_same_size_mutation_are_still_rejected(self):
        fdopen = os.fdopen
        for replacement, limit, expected in ((b"abcdefghi", 8, "backup-limit"),
                                             (b"abcdef", 8, "import-file-changed"),
                                             (b"WXYZ", 8, "import-file-changed"),
                                             (b"", 8, "import-file-changed")):
            with self.subTest(replacement=replacement):
                self.path.write_bytes(b"abcd")
                before = self.path.stat()
                changed = False

                @contextmanager
                def mutate(fd, mode, **kwargs):
                    with fdopen(fd, mode, buffering=0, **kwargs) as source:
                        original = source.read

                        def read(size):
                            nonlocal changed
                            if not changed:
                                changed = True
                                # Cross the timestamp tick for the same-size case.
                                if len(replacement) == before.st_size:
                                    import time
                                    time.sleep(.02)
                                self.path.write_bytes(replacement)
                                os.utime(self.path, ns=(before.st_atime_ns, before.st_mtime_ns))
                            return original(size)

                        with patch.object(source, "read", side_effect=read):
                            yield source

                with patch("apps.native.notes_files.os.fdopen", side_effect=mutate):
                    with self.assertRaisesRegex(NotesError, expected):
                        self.read(limit)
                self.assertEqual(self.path.read_bytes(), replacement)
