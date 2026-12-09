"""Reject an import if its selected path no longer names the read inode."""
import os
import tempfile
import unittest
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import Mock, patch

from apps.native.notes_documents import import_document
from apps.native.notes_files import read_regular_file
from apps.native.notes_store import NotesError


class ImportPathTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.folder = self.root / 'selected'
        self.folder.mkdir()
        self.path = self.folder / 'note.txt'
        self.path.write_bytes(b'original content')
        self.retired = self.root / 'retired'

    def replace_after_read(self, replacement):
        fdopen = os.fdopen

        @contextmanager
        def open_source(fd, mode, **kwargs):
            with fdopen(fd, mode, **kwargs) as source:
                def read(size):
                    data = source.read(size)
                    before = os.fstat(fd)
                    self.folder.rename(self.retired)
                    replacement()
                    after = os.fstat(fd)
                    self.assertEqual((before.st_dev, before.st_ino, before.st_size,
                                      before.st_mtime_ns, before.st_ctime_ns),
                                     (after.st_dev, after.st_ino, after.st_size,
                                      after.st_mtime_ns, after.st_ctime_ns))
                    return data
                wrapped = Mock(wraps=source)
                wrapped.read.side_effect = read
                yield wrapped

        return patch('apps.native.notes_files.os.fdopen', side_effect=open_source)

    def read(self):
        return read_regular_file(self.path, 1024, 'invalid-document', 'document-limit')

    def test_replaced_ancestor_does_not_import_retired_contents(self):
        def replace():
            self.folder.mkdir()
            self.path.write_bytes(b'new file')
        store = Mock()
        with self.replace_after_read(replace), self.assertRaisesRegex(NotesError, 'import-file-changed'):
            import_document(store, self.path)
        store.save.assert_not_called()
        self.assertEqual(self.path.read_bytes(), b'new file')
        self.assertEqual((self.retired / self.path.name).read_bytes(), b'original content')
        self.assertEqual(self.read(), b'new file')

    def test_disappeared_path_rejected(self):
        with self.replace_after_read(lambda: None), self.assertRaisesRegex(NotesError, 'import-file-changed'):
            self.read()
        self.assertFalse(self.path.exists())

    def test_symlink_replacement_rejected_even_to_same_inode(self):
        def replace():
            self.folder.mkdir()
            self.path.symlink_to(self.retired / self.path.name)
        with self.replace_after_read(replace), self.assertRaisesRegex(NotesError, 'import-file-changed'):
            self.read()
        self.assertTrue(self.path.is_symlink())

    def test_unchanged_regular_file_and_existing_ancestor_alias(self):
        self.assertEqual(self.read(), b'original content')
        alias = self.root / 'alias'
        alias.symlink_to(self.folder, target_is_directory=True)
        self.assertEqual(read_regular_file(alias / self.path.name, 1024, 'invalid-document', 'document-limit'),
                         b'original content')
