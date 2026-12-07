import errno
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from apps.native.files_trash import TrashStore, identity, directory_identity


class TrashTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.home = Path(self.temp.name)
        self.work = self.home / 'work'
        self.work.mkdir()
        self.source = self.work / '한글 # %.blend'
        self.source.write_bytes(b'original bytes')
        self.source.chmod(0o640)
        self.store = TrashStore(self.home, self.home / 'data')

    def trash(self):
        return self.store.trash(str(self.source), identity(self.source.lstat()),
                                directory_identity(self.work.lstat()))

    def test_round_trip_and_metadata(self):
        before = self.source.stat()
        entry, durable = self.trash()
        self.assertTrue(durable)
        self.assertFalse(self.source.exists())
        self.assertEqual(self.store.entries().entries, (entry,))
        info = self.home / 'data/Trash/info' / (entry.key + '.trashinfo')
        self.assertIn('Path=', info.read_text())
        self.assertIn('%25.blend', info.read_text())
        self.assertEqual(self.store.restore(entry), True)
        self.assertEqual(self.source.read_bytes(), b'original bytes')
        self.assertEqual(self.source.stat().st_ino, before.st_ino)
        self.assertEqual(self.source.stat().st_mode, before.st_mode)
        self.assertEqual(self.store.entries().entries, ())

    def test_restore_collision_preserves_both(self):
        entry, _ = self.trash()
        for kind in ('file', 'link', 'directory'):
            if kind == 'file':
                self.source.write_bytes(b'new')
            elif kind == 'link':
                self.source.symlink_to(self.work / 'missing')
            else:
                self.source.mkdir()
            with self.assertRaises(FileExistsError):
                self.store.restore(entry)
            self.assertEqual(self.store.entries().entries, (entry,))
            if kind == 'directory':
                self.source.rmdir()
            else:
                self.source.unlink()
        self.store.restore(entry)
        self.assertEqual(self.source.read_bytes(), b'original bytes')

    def test_missing_and_replaced_parent(self):
        entry, _ = self.trash()
        self.work.rename(self.home / 'moved')
        with self.assertRaises(OSError):
            self.store.restore(entry)
        self.work.mkdir()
        with self.assertRaises(ValueError):
            self.store.restore(entry)
        self.assertEqual(self.store.entries().entries, (entry,))
        self.assertFalse(self.source.exists())

    def test_reject_stale_special_and_outside(self):
        old = identity(self.source.lstat())
        self.source.write_bytes(b'changed')
        with self.assertRaises(ValueError):
            self.store.trash(str(self.source), old, directory_identity(self.work.lstat()))
        self.source.unlink()
        self.source.symlink_to(self.work / 'missing')
        with self.assertRaises(ValueError):
            self.trash()
        self.source.unlink()
        os.mkfifo(self.source)
        with self.assertRaises(ValueError):
            self.trash()
        with self.assertRaises(ValueError):
            self.store.trash('/outside.txt', (), ())
        self.assertEqual(self.store.entries().entries, ())

    def test_rename_failure_keeps_source(self):
        with patch('apps.native.files_trash.rename_exclusive', side_effect=OSError(errno.EXDEV, 'cross device')):
            with self.assertRaises(OSError) as error:
                self.trash()
        self.assertEqual(error.exception.errno, errno.EXDEV)
        self.assertEqual(self.source.read_bytes(), b'original bytes')
        self.assertEqual(self.store.entries().entries, ())
        self.assertEqual(list((self.home / 'data/Trash/info').iterdir()), [])

    def test_replaced_payload_and_malformed_record(self):
        entry, _ = self.trash()
        trash = self.home / 'data/Trash'
        payload = trash / 'files' / entry.key
        payload.write_bytes(b'changed')
        with self.assertRaises(ValueError):
            self.store.restore(entry)
        fresh = self.store.entries().entries[0]
        info = trash / 'info' / (entry.key + '.trashinfo')
        info.write_text('[Trash Info]\nPath=/outside\nDeletionDate=invalid\n')
        with self.assertRaises(ValueError):
            self.store.restore(fresh)
        self.assertEqual(self.store.entries().entries, ())
        self.assertEqual(payload.read_bytes(), b'changed')

    def test_symlink_trash_directory_rejected(self):
        data = self.home / 'data'
        data.mkdir()
        (data / 'Trash').symlink_to(self.work, target_is_directory=True)
        with self.assertRaises(OSError):
            self.trash()
        self.assertEqual(self.source.read_bytes(), b'original bytes')

    def test_post_commit_sync_failure_is_not_false_failure(self):
        from apps.native import files_trash
        real = files_trash.os.fsync
        def sync(fd):
            if not self.source.exists():
                raise OSError(errno.EIO, 'sync failed')
            real(fd)
        with patch('apps.native.files_trash.os.fsync', side_effect=sync):
            entry, durable = self.trash()
        self.assertFalse(durable)
        self.assertFalse(self.source.exists())
        self.assertEqual(self.store.entries().entries, (entry,))
        self.assertTrue(self.store.restore(entry))

    def test_read_empty_does_not_create_trash(self):
        self.assertEqual(self.store.entries().entries, ())
        self.assertFalse((self.home / 'data').exists())

    def test_other_desktop_entries_are_not_modified(self):
        entry, _ = self.trash()
        root = self.home / 'data/Trash'
        (root / 'files/foreign').write_bytes(b'foreign')
        (root / 'info/foreign.trashinfo').write_text('[Trash Info]\nPath=/somewhere\nDeletionDate=2026-01-01T00:00:00\n')
        self.assertEqual(self.store.entries().entries, (entry,))
        self.store.restore(entry)
        self.assertEqual((root / 'files/foreign').read_bytes(), b'foreign')

    def test_restore_sync_failure_keeps_recovery_metadata(self):
        entry, _ = self.trash()
        with patch('apps.native.files_trash.os.fsync', side_effect=OSError(errno.EIO, 'sync failed')):
            self.assertFalse(self.store.restore(entry))
        self.assertEqual(self.source.read_bytes(), b'original bytes')
        self.assertTrue((self.home / 'data/Trash/info' / (entry.key + '.trashinfo')).is_file())
        self.assertEqual(self.store.entries().entries, ())
        self.assertEqual(self.store.entries().skipped, 1)
