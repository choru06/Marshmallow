from contextlib import contextmanager
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from apps.native.notes_store import MAX_BODY, NotesError, NotesStore
from apps.native.notes_documents import export_document, import_document
from apps.native.notes_backup import export_notes, import_notes


class NotesDocumentTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.store = NotesStore(self.root / "notes.sqlite3")
        self.addCleanup(self.store.close)

    def test_export_txt_markdown_and_stale_revision(self):
        note = self.store.save("", 0, "한글 [제목] #", "본문\n😀\n")
        txt = self.root / "memo.TXT"
        md = self.root / "memo.md"
        export_document(self.store, txt, note["id"], 1)
        export_document(self.store, md, note["id"], 1)
        self.assertEqual(txt.read_text(), "한글 [제목] #\n\n본문\n😀\n")
        self.assertEqual(md.read_text(), "# 한글 \\[제목\\] \\#\n\n본문\n😀\n")
        self.assertEqual(txt.stat().st_mode & 0o777, 0o600)
        self.assertEqual(self.store.get(note["id"]), note)
        self.store.save(note["id"], 1, "new", "body")
        stale = self.root / "stale.txt"
        with self.assertRaisesRegex(NotesError, "stale-revision"):
            export_document(self.store, stale, note["id"], 1)
        self.assertFalse(stale.exists())

    def test_import_as_new_note_and_preserve_source(self):
        path = self.root / "프로젝트.md"
        source = "\ufeff# heading\r\n\r\n[link](https://example.invalid)\r😀\n".encode("utf-8")
        path.write_bytes(source)
        original = self.store.save("", 0, "프로젝트", "keep")
        first = import_document(self.store, path)
        second = import_document(self.store, path)
        self.assertEqual(first["title"], "프로젝트")
        self.assertEqual(first["body"], "# heading\n\n[link](https://example.invalid)\n😀\n")
        self.assertEqual(first["revision"], 1)
        self.assertEqual(first["pinned"], 0)
        self.assertNotEqual(first["id"], second["id"])
        self.assertEqual(self.store.get(original["id"]), original)
        self.assertEqual(path.read_bytes(), source)

    def test_reject_invalid_large_and_special_files(self):
        path = self.root / "note.txt"
        for raw in (b"\xff", b"a\0b", b"x" * (MAX_BODY + 1)):
            path.write_bytes(raw)
            with self.assertRaises(NotesError):
                import_document(self.store, path)
        path.write_bytes(b"x" * (4 * MAX_BODY + 4))
        with self.assertRaisesRegex(NotesError, "document-limit"):
            import_document(self.store, path)
        link = self.root / "link.txt"
        link.symlink_to(path)
        with self.assertRaises(OSError):
            import_document(self.store, link)
        fifo = self.root / "pipe.txt"
        os.mkfifo(fifo)
        with self.assertRaisesRegex(NotesError, "invalid-document"):
            import_document(self.store, fifo)
        wrong = self.root / "note.pdf"
        wrong.write_bytes(b"text")
        with self.assertRaisesRegex(NotesError, "document-format"):
            import_document(self.store, wrong)
        self.assertEqual(self.store.list(), [])

    def test_export_never_replaces_file_or_link_and_cleans_up(self):
        note = self.store.save("", 0, "", "body")
        path = self.root / "memo.txt"
        path.write_bytes(b"keep")
        with self.assertRaises(FileExistsError):
            export_document(self.store, path, note["id"], 1)
        link = self.root / "link.md"
        link.symlink_to(path)
        with self.assertRaises(FileExistsError):
            export_document(self.store, link, note["id"], 1)
        self.assertEqual(path.read_bytes(), b"keep")
        path.unlink()
        with patch("apps.native.notes_files.os.fsync", side_effect=OSError("disk")):
            with self.assertRaises(OSError):
                export_document(self.store, path, note["id"], 1)
        self.assertFalse(path.exists())
        self.assertFalse(list(self.root.glob(".mallow-notes-*")))

    def test_empty_title_and_full_unicode_body(self):
        body = "😀" * MAX_BODY
        path = self.root / "empty.txt"
        path.write_bytes(body.encode("utf-8"))
        note = import_document(self.store, path)
        self.assertEqual(note["body"], body)
        empty = self.store.save("", 0, "", "")
        target = self.root / "empty.md"
        export_document(self.store, target, empty["id"], 1)
        self.assertEqual(target.read_bytes(), b"")


@contextmanager
def change_during_read(change):
    # Read a real prefix, mutate the real file through another descriptor,
    # then read the rest. No timing races or fabricated stat results.
    fdopen = os.fdopen

    @contextmanager
    def wrapped(fd, mode):
        with fdopen(fd, mode) as source:
            original = source.read

            def read(limit):
                prefix = original(1)
                change()
                return prefix + original(limit - len(prefix))

            with patch.object(source, "read", side_effect=read):
                yield source

    with patch("apps.native.notes_files.os.fdopen", side_effect=wrapped):
        yield


class NotesFileReadTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.store = NotesStore(self.root / "notes.sqlite3")
        self.addCleanup(self.store.close)

    def test_changed_document_leaves_database_untouched(self):
        existing = self.store.save("", 0, "existing", "keep")
        path = self.root / "memo.md"
        for replacement in (b"other", b"shorter or longer", b""):
            with self.subTest(replacement=replacement):
                path.write_bytes(b"first")
                before = path.stat()

                def change():
                    path.write_bytes(replacement)
                    # Even an editor preserving mtime must not hide a write.
                    os.utime(path, ns=(before.st_atime_ns, before.st_mtime_ns))

                with change_during_read(change), self.assertRaisesRegex(NotesError, "import-file-changed"):
                    import_document(self.store, path)
                self.assertEqual([row["id"] for row in self.store.list()], [existing["id"]])
                self.assertEqual(self.store.get(existing["id"]), existing)
                self.assertEqual(path.read_bytes(), replacement)
        path.write_text("complete", encoding="utf-8")
        self.assertEqual(import_document(self.store, path)["body"], "complete")

    def test_changed_backup_is_not_restored_and_stable_retry_works(self):
        note = self.store.save("", 0, "source", "original")
        path = self.root / "backup.json"
        export_notes(self.store, path)
        original = path.read_bytes()
        other = NotesStore(self.root / "other.sqlite3")
        self.addCleanup(other.close)
        existing = other.save("", 0, "existing", "keep")
        replacement = original.replace(b"original", b"modified")
        self.assertNotEqual(original, replacement)
        self.assertEqual(len(original), len(replacement))
        with change_during_read(lambda: path.write_bytes(replacement)), \
                self.assertRaisesRegex(NotesError, "import-file-changed"):
            import_notes(other, path)
        self.assertEqual([row["id"] for row in other.list()], [existing["id"]])
        self.assertEqual(other.get(existing["id"]), existing)
        self.assertEqual(path.read_bytes(), replacement)
        self.assertEqual(import_notes(other, path), {"added": 1, "skipped": 0})
        self.assertEqual(other.get(note["id"])["body"], "modified")
