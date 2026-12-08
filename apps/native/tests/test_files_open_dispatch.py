"""Recheck the approved document at the worker-to-dispatch boundary."""
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from apps.native import files_open
from apps.native.files_preview import file_identity


class OpenDispatchTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.folder = self.root / 'project'
        self.folder.mkdir()
        self.path = self.folder / '한글 # %.txt'
        self.path.write_text('original')
        self.expected = file_identity(self.path.lstat())
        self.validated = files_open.validate_open(str(self.path), self.expected)

    def check(self, validated=None):
        return files_open.verify_open_dispatch(str(self.path), self.expected,
                                              self.validated if validated is None else validated)

    def test_unchanged_document_needs_only_metadata_recheck(self):
        with patch('os.read', side_effect=AssertionError('unexpected content read')), \
                patch('os.open', side_effect=AssertionError('unexpected open')), \
                patch('os.lstat', wraps=os.lstat) as looked_up:
            self.assertEqual(self.check(), str(self.path))
        looked_up.assert_called_once_with(str(self.path))

    def test_unexpected_worker_result_is_rejected_before_lookup(self):
        with patch('os.lstat', side_effect=AssertionError('unexpected lookup')):
            with self.assertRaises(ValueError):
                self.check(str(self.root / 'other.txt'))

    def test_same_name_replacement_and_executable_change_rejected(self):
        self.path.chmod(0o700)
        with self.assertRaises(ValueError):
            self.check()
        self.path.chmod(0o600)
        expected = file_identity(self.path.lstat())
        validated = files_open.validate_open(str(self.path), expected)
        replacement = self.folder / 'replacement'
        replacement.write_text('modified')
        os.utime(replacement, ns=(self.path.stat().st_atime_ns, self.path.stat().st_mtime_ns))
        replacement.replace(self.path)
        with self.assertRaises(ValueError):
            files_open.verify_open_dispatch(str(self.path), expected, validated)

    def test_ancestor_replacement_and_symlink_rejected(self):
        retired = self.root / 'retired'
        self.folder.rename(retired)
        self.folder.mkdir()
        self.path.write_text('different document')
        self.assertEqual(file_identity((retired / self.path.name).stat()), self.expected)
        with self.assertRaises(ValueError):
            self.check()
        self.path.unlink()
        with self.assertRaises(OSError):
            self.check()
        self.path.symlink_to(retired / self.path.name)
        with self.assertRaises(ValueError):
            self.check()
