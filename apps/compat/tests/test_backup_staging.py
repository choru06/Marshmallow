# SPDX-License-Identifier: MIT
"""Real filesystem checks for Wine backup/restore staging ownership."""
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from apps.compat import backup
from apps.compat.core import CompatError


class StagingTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.fd = os.open(self.root, backup.DIR)
        self.addCleanup(os.close, self.fd)

    def replace_stage(self, name):
        stage = self.root / name
        stage.rename(self.root / 'displaced')
        stage.mkdir(mode=0o700)
        (stage / 'user-data').write_bytes(b'preserve')

    def test_replacement_before_first_open_preserves_user_data(self):
        real_open = os.open
        names, candidates = [], []

        def replace(path, flags, *args, **kwargs):
            if (isinstance(path, str) and path.startswith('.backup-stage-')
                    and not names):
                names.append(path)
                self.replace_stage(path)
                candidate = real_open(path, flags, *args, **kwargs)
                candidates.append(candidate)
                return candidate
            return real_open(path, flags, *args, **kwargs)

        with patch.object(backup.os, 'open', side_effect=replace):
            with self.assertRaises((CompatError, RuntimeError)) as caught:
                with backup.staging(self.fd, 'saved'):
                    raise RuntimeError('injected failure after adoption')
        self.assertEqual((self.root / names[0] / 'user-data').read_bytes(), b'preserve')
        self.assertTrue((self.root / 'displaced').is_dir())
        self.assertIsInstance(caught.exception, CompatError)
        self.assertFalse((self.root / 'saved').exists())
        for candidate in candidates:
            with self.assertRaises(OSError):
                os.fstat(candidate)

    def test_empty_replacement_before_first_open_is_not_adopted(self):
        real_open = os.open
        names = []

        def replace(path, flags, *args, **kwargs):
            if (isinstance(path, str) and path.startswith('.backup-stage-')
                    and not names):
                names.append(path)
                (self.root / path).rename(self.root / 'displaced')
                (self.root / path).mkdir(mode=0o700)
            return real_open(path, flags, *args, **kwargs)

        with patch.object(backup.os, 'open', side_effect=replace):
            with self.assertRaises(CompatError):
                with backup.staging(self.fd, 'saved'):
                    self.fail('replacement adopted')
        self.assertTrue((self.root / names[0]).is_dir())
        self.assertTrue((self.root / 'displaced').is_dir())

    def test_nonempty_replacement_immediately_after_mkdir_is_not_adopted(self):
        real_mkdir = os.mkdir
        names = []

        def replace(path, *args, **kwargs):
            real_mkdir(path, *args, **kwargs)
            if (isinstance(path, str) and path.startswith('.backup-stage-')
                    and not names):
                names.append(path)
                self.replace_stage(path)

        with patch.object(backup.os, 'mkdir', side_effect=replace):
            with self.assertRaises((CompatError, RuntimeError)) as caught:
                with backup.staging(self.fd, 'saved'):
                    raise RuntimeError('injected failure after adoption')
        self.assertEqual((self.root / names[0] / 'user-data').read_bytes(), b'preserve')
        self.assertTrue((self.root / 'displaced').is_dir())
        self.assertIsInstance(caught.exception, CompatError)
        self.assertFalse((self.root / 'saved').exists())

    def test_replacement_during_rename_preparation_is_not_published(self):
        real_cdll = backup.ctypes.CDLL
        with self.assertRaises(CompatError):
            with backup.staging(self.fd, 'saved') as (name, fd):
                (self.root / name / 'approved').write_bytes(b'original')

                def replace(*args, **kwargs):
                    lib = real_cdll(*args, **kwargs)
                    self.replace_stage(name)
                    return lib

                with patch.object(backup.ctypes, 'CDLL', side_effect=replace):
                    backup.publish(self.fd, name, 'saved', fd)
        self.assertFalse((self.root / 'saved').exists())
        self.assertEqual((self.root / name / 'user-data').read_bytes(), b'preserve')
        self.assertEqual((self.root / 'displaced' / 'approved').read_bytes(), b'original')

    def test_failed_operation_preserves_replacement_directory(self):
        with self.assertRaisesRegex(RuntimeError, 'injected failure'):
            with backup.staging(self.fd, 'saved') as (name, fd):
                (self.root / name / 'partial').write_bytes(b'original')
                self.replace_stage(name)
                raise RuntimeError('injected failure')
        self.assertEqual((self.root / name / 'user-data').read_bytes(), b'preserve')
        self.assertEqual((self.root / 'displaced' / 'partial').read_bytes(), b'original')
        self.assertFalse((self.root / 'saved').exists())

    def test_replaced_stage_cannot_be_published(self):
        with self.assertRaises(CompatError):
            with backup.staging(self.fd, 'saved') as (name, fd):
                (self.root / name / 'approved').write_bytes(b'original')
                self.replace_stage(name)
                backup.publish(self.fd, name, 'saved', fd)
        self.assertFalse((self.root / 'saved').exists())
        self.assertEqual((self.root / name / 'user-data').read_bytes(), b'preserve')
        self.assertEqual((self.root / 'displaced' / 'approved').read_bytes(), b'original')

    def test_replacement_after_sync_cannot_report_success(self):
        sync = os.fsync

        def swap(fd):
            sync(fd)
            if fd == self.fd:
                self.replace_stage('saved')

        with self.assertRaises(CompatError):
            with backup.staging(self.fd, 'saved') as (name, fd):
                (self.root / name / 'approved').write_bytes(b'original')
                with patch.object(backup.os, 'fsync', side_effect=swap):
                    backup.publish(self.fd, name, 'saved', fd)
        self.assertEqual((self.root / 'saved' / 'user-data').read_bytes(), b'preserve')
        self.assertEqual((self.root / 'displaced' / 'approved').read_bytes(), b'original')

    def test_ordinary_cleanup_and_publication(self):
        with self.assertRaisesRegex(RuntimeError, 'injected failure'):
            with backup.staging(self.fd, 'saved') as (name, fd):
                stage = self.root / name
                (stage / 'nested').mkdir()
                (stage / 'nested' / 'partial').write_bytes(b'partial')
                (stage / 'link').symlink_to(self.root)
                raise RuntimeError('injected failure')
        self.assertEqual(list(self.root.iterdir()), [])
        with backup.staging(self.fd, 'saved') as (name, fd):
            (self.root / name / 'approved').write_bytes(b'original')
            backup.publish(self.fd, name, 'saved', fd)
        self.assertEqual((self.root / 'saved' / 'approved').read_bytes(), b'original')
        self.assertEqual(list(self.root.iterdir()), [self.root / 'saved'])

    def test_collision_preserves_destination_and_cleans_stage(self):
        with self.assertRaises(FileExistsError):
            with backup.staging(self.fd, 'saved') as (name, fd):
                (self.root / name / 'partial').write_bytes(b'partial')
                (self.root / 'saved').mkdir()
                (self.root / 'saved' / 'user-data').write_bytes(b'preserve')
                backup.publish(self.fd, name, 'saved', fd)
        self.assertFalse((self.root / name).exists())
        self.assertEqual((self.root / 'saved' / 'user-data').read_bytes(), b'preserve')


if __name__ == '__main__':
    unittest.main()
