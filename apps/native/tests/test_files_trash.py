import errno
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from apps.native.files_trash import TrashStore, identity, directory_identity, rename_noreplace


class TrashTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.parent = self.root / 'source'
        self.parent.mkdir()
        self.source = self.parent / '작업.blend'
        self.source.write_bytes(b'model')
        self.source.chmod(0o640)
        self.store = TrashStore(self.root / 'vault')
        self.expected = identity(self.source.stat())
        self.directory = directory_identity(self.parent.stat())

    def put(self):
        return self.store.put(str(self.source), self.expected, self.directory)

    def record(self):
        rows, skipped = self.store.list()
        self.assertEqual(skipped, 0)
        self.assertEqual(len(rows), 1)
        return rows[0]

    def test_round_trip_reopen_preserves_inode(self):
        self.assertEqual(self.put(), 'moved')
        self.assertFalse(self.source.exists())
        self.store = TrashStore(self.store.path)
        record = self.record()
        self.assertEqual(record['path'], str(self.source))
        self.assertEqual(self.store.restore(record), 'restored')
        self.assertEqual(self.source.read_bytes(), b'model')
        self.assertEqual(identity(self.source.stat())[:5], self.expected[:5])
        self.assertEqual(self.store.list(), ([], 0))

    def test_collision_and_dangling_symlink(self):
        self.put()
        record = self.record()
        self.source.write_bytes(b'existing')
        with self.assertRaises(FileExistsError):
            self.store.restore(record)
        self.assertEqual(self.source.read_bytes(), b'existing')
        self.source.unlink()
        self.source.symlink_to(self.root / 'missing')
        with self.assertRaises(FileExistsError):
            self.store.restore(record)
        self.assertTrue(self.source.is_symlink())
        self.assertEqual(self.record(), record)

    def test_missing_or_replaced_parent(self):
        self.put()
        record = self.record()
        self.parent.rename(self.root / 'old')
        with self.assertRaises(FileNotFoundError):
            self.store.restore(record)
        self.parent.mkdir()
        with self.assertRaises(ValueError):
            self.store.restore(record)
        self.assertEqual(self.record(), record)

    def test_stale_source_and_special_files(self):
        self.source.write_bytes(b'changed')
        with self.assertRaises(ValueError):
            self.put()
        self.source.unlink()
        self.source.symlink_to(self.root / 'missing')
        self.expected = identity(self.source.lstat())
        with self.assertRaises(ValueError):
            self.put()
        self.source.unlink()
        os.mkfifo(self.source)
        self.expected = identity(self.source.lstat())
        with self.assertRaises(ValueError):
            self.put()
        self.assertEqual(self.store.list(), ([], 0))

    def test_precommit_sync_and_cross_device_fail_safe(self):
        with patch('apps.native.files_trash.os.fsync', side_effect=OSError('sync')):
            with self.assertRaises(OSError):
                self.put()
        with patch('apps.native.files_trash.rename_noreplace', side_effect=OSError(errno.EXDEV, 'cross-device')):
            with self.assertRaises(OSError) as error:
                self.put()
            self.assertEqual(error.exception.errno, errno.EXDEV)
        self.assertEqual(self.source.read_bytes(), b'model')
        self.assertEqual(self.store.list(), ([], 0))

    def test_postcommit_sync_warning_keeps_record(self):
        with patch('apps.native.files_trash.sync_all', return_value=False):
            self.assertEqual(self.put(), 'moved-unsynced')
        record = self.record()
        with patch('apps.native.files_trash.sync_all', return_value=False):
            self.assertEqual(self.store.restore(record), 'restored-unsynced')
        self.assertEqual(self.source.read_bytes(), b'model')
        self.assertEqual(self.store.list(), ([], 1))

    def test_changed_payload_and_corrupt_metadata_not_removed(self):
        self.put()
        record = self.record()
        item = self.store.path / record['id']
        (item / 'payload').write_bytes(b'changed')
        with self.assertRaises(ValueError):
            self.store.restore(record)
        (item / 'meta.json').write_text('invalid')
        self.assertEqual(self.store.list(), ([], 1))
        self.assertEqual((item / 'payload').read_bytes(), b'changed')

    def test_hardlink_and_duplicate_metadata_keys(self):
        alias = self.parent / 'alias'
        os.link(self.source, alias)
        self.expected = identity(self.source.stat())
        with self.assertRaises(ValueError):
            self.put()
        alias.unlink()
        self.expected = identity(self.source.stat())
        self.put()
        record = self.record()
        meta = self.store.path / record['id'] / 'meta.json'
        meta.write_text(meta.read_text().replace('{', '{"v": 1, ', 1))
        self.assertEqual(self.store.list(), ([], 1))
        self.assertTrue((meta.parent / 'payload').is_file())

    def test_unsafe_root_and_publication_race(self):
        self.store.path.mkdir(mode=0o755)
        with self.assertRaises(ValueError):
            self.put()
        self.store.path.chmod(0o700)
        self.put()
        record = self.record()
        def race(*args):
            self.source.write_bytes(b'racer')
            return rename_noreplace(*args)
        with patch('apps.native.files_trash.rename_noreplace', side_effect=race):
            with self.assertRaises(FileExistsError):
                self.store.restore(record)
        self.assertEqual(self.source.read_bytes(), b'racer')
        self.assertEqual(self.record(), record)
