"""Copy keeps source modification times without weakening private publication."""
import errno
import os
from pathlib import Path
import stat
import tempfile
from threading import Event
import unittest
from unittest.mock import patch

from apps.native.files_copy import copy_file
from apps.native.files_folder_copy import copy_folder
from apps.native.files_mutations import directory_identity, entry_identity
from apps.native.files_preview import file_identity


class CopyMtimeTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.src = self.root / '작업'
        self.src.mkdir()
        self.dst = self.root / 'target'
        self.dst.mkdir()
        self.cancel = Event()

    def set_mtime(self, path, offset):
        old = 1577836800123456789 + offset
        os.utime(path, ns=(old, old))
        return path.stat().st_mtime_ns

    def copy_file(self, path):
        return copy_file(str(path), file_identity(path.stat()), str(self.dst),
                         directory_identity(self.dst.stat()), self.cancel)

    def copy_folder(self):
        return copy_folder(str(self.src), entry_identity(self.src.stat()), str(self.dst),
                           directory_identity(self.dst.stat()), self.cancel)

    def test_regular_empty_sparse_and_dense_files(self):
        for index, size in enumerate((0, 1024, 12 * 1024 * 1024)):
            path = self.src / f'{index}.blend'
            with path.open('wb') as stream:
                if index == 2:
                    stream.seek(size - 1)
                    stream.write(b'x')
                else:
                    stream.write(b'x' * size)
            path.chmod(0o755)
            expected = self.set_mtime(path, index)
            self.assertTrue(self.copy_file(path))
            target = self.dst / path.name
            self.assertEqual(target.stat().st_mtime_ns, expected)
            self.assertEqual(path.stat().st_mtime_ns, expected)
            self.assertEqual(target.read_bytes(), path.read_bytes())
            self.assertEqual(stat.S_IMODE(target.stat().st_mode), 0o600)
        dense = self.src / 'dense.blend'
        dense.write_bytes(b'abc' * 3000000)
        expected = self.set_mtime(dense, 9)
        self.assertTrue(self.copy_file(dense))
        self.assertEqual((self.dst / dense.name).stat().st_mtime_ns, expected)
        self.assertEqual((self.dst / dense.name).read_bytes(), dense.read_bytes())

    def test_directory_mtimes_are_applied_after_children(self):
        nested = self.src / 'nested'
        nested.mkdir()
        empty = nested / 'empty'
        empty.mkdir()
        file = nested / 'mesh.obj'
        file.write_bytes(b'v 0 0 0')
        stamps = {str(p.relative_to(self.src)): self.set_mtime(p, i)
                  for i, p in enumerate((file, empty, nested, self.src))}
        self.assertTrue(self.copy_folder())
        target = self.dst / self.src.name
        for relative, stamp in stamps.items():
            self.assertEqual((target / relative).stat().st_mtime_ns, stamp)
            self.assertEqual((self.src / relative).stat().st_mtime_ns, stamp)
        self.assertEqual(stat.S_IMODE((target / 'nested').stat().st_mode), 0o700)

    def test_timestamp_failure_is_prepublication_and_cleans_staging(self):
        path = self.src / 'file.txt'
        path.write_bytes(b'keep')
        self.set_mtime(path, 0)
        real = os.utime
        for directory in (False, True):
            def fail(fd, *args, **kwargs):
                if stat.S_ISDIR(os.fstat(fd).st_mode) == directory:
                    raise OSError(errno.EIO, 'timestamp')
                return real(fd, *args, **kwargs)
            with self.subTest(directory=directory), patch('os.utime', side_effect=fail):
                with self.assertRaises(OSError):
                    self.copy_folder() if directory else self.copy_file(path)
            self.assertEqual(list(self.dst.iterdir()), [])
            self.assertEqual(path.read_bytes(), b'keep')

    def test_changed_staged_directory_metadata_is_not_published(self):
        nested = self.src / 'nested'
        nested.mkdir()
        (nested / 'file').write_bytes(b'keep')
        real = os.fsync
        def change(fd):
            real(fd)
            if stat.S_ISDIR(os.fstat(fd).st_mode) and '/nested' in os.readlink(f'/proc/self/fd/{fd}'):
                os.utime(fd, ns=(1, 1))
        with patch('os.fsync', side_effect=change), self.assertRaises(ValueError):
            self.copy_folder()
        self.assertEqual(list(self.dst.iterdir()), [])
        self.assertTrue((nested / 'file').exists())
