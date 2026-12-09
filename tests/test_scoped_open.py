# SPDX-License-Identifier: MIT
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'companion-shell'))
import favorite_folders as folders


class ScopedOpenTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name) / 'Assets'
        self.root.mkdir()
        self.parent = self.root / 'Models'
        self.parent.mkdir()
        self.path = self.parent / '모델 #% .blend'
        self.path.write_bytes(b'BLENDER-v300')

    def token(self, path):
        policy = folders.document_open_policy()
        info = self.parent.stat()
        return folders.open_token(policy, self.root, self.root.stat(),
                                  ((self.parent.name, info.st_dev, info.st_ino),), path, path.lstat())

    def test_search_produces_tokens_without_reading_and_preserves_plain_results(self):
        executable = self.parent / 'executable.blend'
        executable.write_bytes(b'BLENDER-v300')
        executable.chmod(0o700)
        roots = [str(self.root), str(self.parent)]
        with patch('os.read', side_effect=AssertionError('search read file contents')):
            plain = folders.search_all(roots, 'ext:blend')
            enriched = folders.search_all(roots, 'ext:blend', include_open=True)
        self.assertEqual(plain['rows'], [{k: v for k, v in row.items() if k != 'openToken'}
                                         for row in enriched['rows']])
        rows = {row['path']: row for row in enriched['rows']}
        row = rows[str(self.path)]
        self.assertEqual(row['root'], str(self.parent))
        self.assertNotIn('openToken', rows[str(executable)])
        self.assertEqual(folders.open_result(row['root'], row['path'], row['openToken'])['uri'],
                         self.path.as_uri())
        with patch.object(folders, 'document_open_policy', return_value=None):
            self.assertEqual(folders.search_all(roots, 'ext:blend', include_open=True), plain)
            with self.assertRaises(folders.FolderError):
                folders.open_result(row['root'], row['path'], row['openToken'])

    def test_document_returns_literal_uri_and_original_remains(self):
        token = self.token(self.path)
        self.assertEqual(folders.open_result(str(self.root), str(self.path), token),
                         {'path': str(self.path), 'uri': self.path.as_uri(), 'openToken': token})
        self.assertEqual(self.path.read_bytes(), b'BLENDER-v300')

    def test_scan_identity_rejects_replacement_and_changed_mode(self):
        token = self.token(self.path)
        self.path.write_bytes(b'BLENDER-new')
        with self.assertRaises(folders.FolderError):
            folders.open_result(str(self.root), str(self.path), token)
        token = self.token(self.path)
        self.path.chmod(0o700)
        with self.assertRaises(folders.FolderError):
            folders.open_result(str(self.root), str(self.path), token)
        self.assertIsNone(self.token(self.path))

    def test_prefix_policy_rejects_disguised_documents(self):
        for name, data in [('fake.blend', b'ELF'), ('script.txt', b'#!/bin/sh\necho hi'),
                           ('launcher.txt', b'[Desktop Entry]\nType=Application'), ('fake.pdf', b'not a pdf')]:
            path = self.parent / name
            path.write_bytes(data)
            token = self.token(path)
            self.assertIsNotNone(token)
            with self.subTest(name=name), self.assertRaises(folders.FolderError):
                folders.open_result(str(self.root), str(path), token)

    def test_parent_replacement_and_special_files_are_rejected(self):
        token = self.token(self.path)
        original_read = os.read
        def replace(fd, size):
            data = original_read(fd, size)
            self.parent.rename(self.root / 'Moved')
            self.parent.mkdir()
            self.path.write_bytes(b'BLENDER-replacement')
            return data
        with patch('os.read', side_effect=replace), self.assertRaises(folders.FolderError):
            folders.open_result(str(self.root), str(self.path), token)
        self.path.unlink()
        os.mkfifo(self.path)
        with self.assertRaises(folders.FolderError):
            folders.open_result(str(self.root), str(self.path), token)
        self.path.unlink()
        self.path.symlink_to(self.root / 'Moved' / self.path.name)
        with self.assertRaises(folders.FolderError):
            folders.open_result(str(self.root), str(self.path), token)
        with self.assertRaises(folders.FolderError):
            folders.open_result(str(self.root), str(self.root.parent / 'outside.blend'), token)


if __name__ == '__main__':
    unittest.main()
