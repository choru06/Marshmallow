import errno
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from apps.native.files_mutations import directory_identity, entry_identity as identity
from apps.native.files_trash import TrashStore, rename_noreplace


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


    def test_list_missing_store_does_not_create_any_directory(self):
        path = self.root / 'unused' / 'vault'
        self.assertEqual(TrashStore(path).list(), ([], 0))
        self.assertFalse(path.parent.exists())

    def test_store_ancestor_symlink_is_rejected(self):
        actual = self.root / 'actual'
        actual.mkdir()
        alias = self.root / 'alias'
        alias.symlink_to(actual, target_is_directory=True)
        store = TrashStore(alias / 'vault')
        with self.assertRaises(OSError):
            store.put(str(self.source), self.expected, self.directory)
        self.assertFalse((actual / 'vault').exists())
        self.assertEqual(self.source.read_bytes(), b'model')

    def test_record_replacement_after_listing_rejects_same_metadata(self):
        self.put()
        record = self.record()
        meta = self.store.path / record['id'] / 'meta.json'
        replacement = meta.with_name('replacement')
        replacement.write_bytes(meta.read_bytes())
        replacement.chmod(0o600)
        replacement.replace(meta)
        with self.assertRaises(ValueError):
            self.store.restore(record)
        self.assertFalse(self.source.exists())
        self.assertEqual((meta.parent / 'payload').read_bytes(), b'model')

    def test_restore_reports_parent_move_after_commit_and_keeps_record(self):
        self.put()
        record = self.record()
        detached = self.root / 'detached'

        def race(*args):
            rename_noreplace(*args)
            self.parent.rename(detached)
            self.parent.mkdir()

        with patch('apps.native.files_trash.rename_noreplace', side_effect=race):
            self.assertEqual(self.store.restore(record), 'restored-unconfirmed')
        self.assertFalse(self.source.exists())
        self.assertEqual((detached / self.source.name).read_bytes(), b'model')
        self.assertTrue((self.store.path / record['id'] / 'meta.json').is_file())

    def test_exact_filename_roundtrip_does_not_use_rename_input_validation(self):
        source = self.parent / '  한글 <%>.txt '
        source.write_bytes(b'exact')
        self.assertEqual(self.store.put(str(source), identity(source.stat()), self.directory), 'moved')
        record = self.record()
        self.assertEqual(record['name'], source.name)
        self.assertEqual(self.store.restore(record), 'restored')
        self.assertEqual(source.read_bytes(), b'exact')
