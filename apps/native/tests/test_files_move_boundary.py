"""Real same-filesystem move boundaries, including deterministic path races."""
import errno
import os
from pathlib import Path
import tempfile
from threading import Event
import unittest
from unittest.mock import patch

from apps.native import files_move as move
from apps.native.files_copy import CopyCancelled
from apps.native.files_mutations import directory_identity, entry_identity


class MoveBoundaryTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.src = self.root / 'source'
        self.dst = self.root / 'destination'
        self.src.mkdir()
        self.dst.mkdir()
        self.file = self.src / '한글.blend'
        self.file.write_bytes(b'approved')
        self.expected = entry_identity(self.file.lstat())
        self.src_id = directory_identity(self.src.lstat())
        self.dst_id = directory_identity(self.dst.lstat())
        self.cancel = Event()

    def run_move(self):
        return move.move_file(str(self.file), self.expected, self.src_id,
                              str(self.dst), self.dst_id, self.cancel)

    def test_source_name_replaced_at_final_cancel_check_is_not_moved(self):
        original = move.check_cancel
        retired = self.src / 'retired'
        calls = 0

        def race(cancel):
            nonlocal calls
            calls += 1
            if calls == 2:
                self.file.rename(retired)
                self.file.write_bytes(b'foreign')
            original(cancel)

        with patch.object(move, 'check_cancel', side_effect=race):
            with self.assertRaises(ValueError):
                self.run_move()
        self.assertEqual(retired.read_bytes(), b'approved')
        self.assertTrue(self.file.exists(), 'unapproved replacement must not be moved')
        self.assertEqual(self.file.read_bytes(), b'foreign')
        self.assertEqual(list(self.dst.iterdir()), [])

    def test_parent_replaced_at_final_cancel_check_does_not_mutate_retired_directory(self):
        original = move.check_cancel
        retired = self.root / 'retired'
        calls = 0

        def race(cancel):
            nonlocal calls
            calls += 1
            if calls == 2:
                self.src.rename(retired)
                self.src.mkdir()
            original(cancel)

        with patch.object(move, 'check_cancel', side_effect=race):
            with self.assertRaises(ValueError):
                self.run_move()
        self.assertTrue((retired / self.file.name).exists(), 'retired directory must not be mutated')
        self.assertEqual((retired / self.file.name).read_bytes(), b'approved')
        self.assertEqual(list(self.dst.iterdir()), [])

    def test_source_replaced_during_rename_preparation_is_not_moved(self):
        real_cdll = move.ctypes.CDLL
        retired = self.src / 'retired'

        def race(*args, **kwargs):
            library = real_cdll(*args, **kwargs)
            self.file.rename(retired)
            self.file.write_bytes(b'foreign')
            return library

        with patch.object(move.ctypes, 'CDLL', side_effect=race):
            with self.assertRaises(ValueError) as caught:
                self.run_move()
        self.assertNotIsInstance(caught.exception, move.MoveUncertain)
        self.assertEqual(retired.read_bytes(), b'approved')
        self.assertEqual(self.file.read_bytes(), b'foreign')
        self.assertEqual(list(self.dst.iterdir()), [])

    def test_destination_replaced_during_rename_preparation_is_not_mutated(self):
        real_cdll = move.ctypes.CDLL
        retired = self.root / 'retired'

        def race(*args, **kwargs):
            library = real_cdll(*args, **kwargs)
            self.dst.rename(retired)
            self.dst.mkdir()
            return library

        with patch.object(move.ctypes, 'CDLL', side_effect=race):
            with self.assertRaises(ValueError) as caught:
                self.run_move()
        self.assertNotIsInstance(caught.exception, move.MoveUncertain)
        self.assertEqual(self.file.read_bytes(), b'approved')
        self.assertEqual(list(retired.iterdir()), [])
        self.assertEqual(list(self.dst.iterdir()), [])

    def test_source_parent_replaced_during_rename_preparation_is_not_mutated(self):
        real_cdll = move.ctypes.CDLL
        retired = self.root / 'retired'

        def race(*args, **kwargs):
            library = real_cdll(*args, **kwargs)
            self.src.rename(retired)
            self.src.mkdir()
            return library

        with patch.object(move.ctypes, 'CDLL', side_effect=race):
            with self.assertRaises(ValueError) as caught:
                self.run_move()
        self.assertNotIsInstance(caught.exception, move.MoveUncertain)
        self.assertEqual((retired / self.file.name).read_bytes(), b'approved')
        self.assertEqual(list(self.src.iterdir()), [])
        self.assertEqual(list(self.dst.iterdir()), [])

    def test_source_replaced_at_prepared_cancel_checkpoint_is_not_moved(self):
        original = move.check_cancel
        retired = self.src / 'retired'
        calls = 0

        def race(cancel):
            nonlocal calls
            calls += 1
            if calls == 3:
                self.file.rename(retired)
                self.file.write_bytes(b'foreign')
            original(cancel)

        with patch.object(move, 'check_cancel', side_effect=race):
            with self.assertRaises(ValueError) as caught:
                self.run_move()
        self.assertNotIsInstance(caught.exception, move.MoveUncertain)
        self.assertEqual(retired.read_bytes(), b'approved')
        self.assertEqual(self.file.read_bytes(), b'foreign')
        self.assertEqual(list(self.dst.iterdir()), [])

    def test_approved_inode_is_pinned_through_both_syncs_and_closed(self):
        original = os.open
        sync = os.fsync
        pins = []
        synced = []

        def opened(path, flags, **kwargs):
            fd = original(path, flags, **kwargs)
            if flags & os.O_PATH:
                pins.append(fd)
            return fd

        def record(fd):
            synced.append(os.fstat(fd).st_ino)
            self.assertEqual(len(pins), 1)
            self.assertEqual(os.fstat(pins[0]).st_ino, self.expected[1])
            sync(fd)

        with patch.object(move.os, 'open', side_effect=opened), patch.object(move.os, 'fsync', side_effect=record):
            self.assertTrue(self.run_move())
        self.assertEqual(synced, [self.dst_id[1], self.src_id[1]])
        with self.assertRaises(OSError):
            os.fstat(pins[0])
        self.assertEqual((self.dst / self.file.name).read_bytes(), b'approved')
        self.assertFalse(self.file.exists())

    def test_destination_replacement_during_sync_is_not_success(self):
        sync = os.fsync
        target = self.dst / self.file.name
        retired = self.dst / 'retired'

        def race(fd):
            sync(fd)
            if os.fstat(fd).st_ino == self.dst_id[1]:
                target.rename(retired)
                target.write_bytes(b'foreign')

        with patch.object(move.os, 'fsync', side_effect=race):
            with self.assertRaises(ValueError):
                self.run_move()
        self.assertEqual(retired.read_bytes(), b'approved')
        self.assertEqual(target.read_bytes(), b'foreign')

    def test_collision_and_cancellation_preserve_source(self):
        target = self.dst / self.file.name
        target.write_bytes(b'existing')
        with self.assertRaises(FileExistsError):
            self.run_move()
        self.cancel.set()
        with self.assertRaises(CopyCancelled):
            self.run_move()
        self.assertEqual(self.file.read_bytes(), b'approved')
        self.assertEqual(target.read_bytes(), b'existing')

    def test_sync_failure_preserves_published_file_and_reports_warning(self):
        with patch.object(move.os, 'fsync', side_effect=OSError(errno.EIO, 'sync failed')) as sync:
            self.assertFalse(self.run_move())
        self.assertEqual(sync.call_count, 2)
        self.assertEqual((self.dst / self.file.name).read_bytes(), b'approved')
        self.assertFalse(self.file.exists())

    def test_post_commit_missing_destination_is_distinct_from_precommit_failure(self):
        sync = os.fsync
        target = self.dst / self.file.name
        def remove_published(fd):
            sync(fd)
            if os.fstat(fd).st_ino == self.dst_id[1]:
                target.unlink()
        with patch.object(move.os, 'fsync', side_effect=remove_published):
            with self.assertRaises(ValueError) as caught:
                self.run_move()
        self.assertIsInstance(caught.exception, move.MoveUncertain)
        self.assertFalse(self.file.exists())
        self.assertFalse(target.exists())

    def test_post_commit_replacement_is_distinct_and_preserved(self):
        sync = os.fsync
        target = self.dst / self.file.name
        retired = self.dst / 'retired'
        def replace_published(fd):
            sync(fd)
            if os.fstat(fd).st_ino == self.dst_id[1]:
                target.rename(retired)
                target.write_bytes(b'foreign')
        with patch.object(move.os, 'fsync', side_effect=replace_published):
            with self.assertRaises(ValueError) as caught:
                self.run_move()
        self.assertIsInstance(caught.exception, move.MoveUncertain)
        self.assertEqual(target.read_bytes(), b'foreign')
        self.assertEqual(retired.read_bytes(), b'approved')

    def test_device_mismatch_is_known_refusal_without_attempting_rename(self):
        # No mount needed. Both approved and observed destination identities
        # describe the same file system change relative to the source.
        original = self.dst_id
        self.dst_id = (original[0] + 1, *original[1:])

        def observed(info):
            identity = directory_identity(info)
            return self.dst_id if identity == original else identity

        with patch.object(move, 'directory_identity', side_effect=observed), \
                patch.object(move, '_rename_noreplace') as rename:
            with self.assertRaises(OSError) as caught:
                self.run_move()
        rename.assert_not_called()
        self.assertEqual(caught.exception.errno, errno.EXDEV)
        self.assertIsInstance(caught.exception, move.CrossDeviceMove)
        self.assertEqual(self.file.read_bytes(), b'approved')
        self.assertEqual(list(self.dst.iterdir()), [])

    def test_exdev_during_post_commit_verification_is_uncertain(self):
        with patch.object(move, 'verify_published_entry', side_effect=OSError(errno.EXDEV, 'late')):
            with self.assertRaises(move.MoveUncertain):
                self.run_move()
        self.assertFalse(self.file.exists())
        self.assertEqual((self.dst / self.file.name).read_bytes(), b'approved')
