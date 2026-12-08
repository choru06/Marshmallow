"""A valid terminal revision remains exportable without permitting overflow."""
import tempfile
import unittest
from pathlib import Path
from apps.native.notes_documents import export_document
from apps.native.notes_store import MAX_REVISION, NotesError, NotesStore


class TerminalExportTests(unittest.TestCase):
    def setUp(self):
        folder = self.enterContext(tempfile.TemporaryDirectory())
        self.root = Path(folder)
        self.store = NotesStore(self.root / 'notes.sqlite3')
        self.addCleanup(self.store.close)
        self.note_id = 'a' * 32
        self.store.db.execute('INSERT INTO notes (id,title,body,revision,updated,trashed) VALUES (?,?,?,?,?,0)',
                              (self.note_id, '한글 [제목]', '본문 😀\n', MAX_REVISION - 1, 1))
        self.note = self.store.save(self.note_id, MAX_REVISION - 1, '한글 [제목]', '본문 😀\n')
        self.assertEqual(self.note['revision'], MAX_REVISION)

    def test_terminal_revision_exports_txt_and_markdown_without_mutation(self):
        for suffix, content in (('.txt', '한글 [제목]\n\n본문 😀\n'),
                                ('.md', '# 한글 \\[제목\\]\n\n본문 😀\n')):
            path = self.root / ('note' + suffix)
            self.assertTrue(export_document(self.store, path, self.note_id, MAX_REVISION))
            self.assertEqual(path.read_text(encoding='utf-8'), content)
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        self.assertEqual(self.store.get(self.note_id), self.note)

    def test_export_preserves_strict_revision_and_stale_checks(self):
        path = self.root / 'note.txt'
        for invalid in (0, -1, True, float(MAX_REVISION), MAX_REVISION + 1, str(MAX_REVISION)):
            with self.subTest(invalid=invalid), self.assertRaisesRegex(NotesError, 'invalid-revision'):
                export_document(self.store, path, self.note_id, invalid)
            self.assertFalse(path.exists())
        with self.assertRaisesRegex(NotesError, 'stale-revision'):
            export_document(self.store, path, self.note_id, MAX_REVISION - 1)
        self.assertFalse(path.exists())

    def test_terminal_revision_still_rejects_mutation_and_export_collision(self):
        with self.assertRaisesRegex(NotesError, 'invalid-revision'):
            self.store.save(self.note_id, MAX_REVISION, 'changed', 'changed')
        path = self.root / 'note.txt'
        path.write_bytes(b'keep')
        with self.assertRaises(FileExistsError):
            export_document(self.store, path, self.note_id, MAX_REVISION)
        self.assertEqual(path.read_bytes(), b'keep')
        self.assertEqual(self.store.get(self.note_id), self.note)
