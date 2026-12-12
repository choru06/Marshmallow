"""Reject observed replacements after publication without undoing external writes."""
import os
from pathlib import Path
import tempfile
from threading import Event
import unittest
from unittest.mock import patch

from apps.native.files_copy import copy_file
from apps.native.files_batch_copy import BatchItem, copy_batch
from apps.native.files_folder_copy import copy_folder
from apps.native.files_move import move_file
from apps.native.files_mutations import directory_identity, entry_identity
from apps.native.files_preview import file_identity


class PublicationIdentityTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.source = self.root / 'source'
        self.source.mkdir()
        self.destination = self.root / 'destination'
        self.destination.mkdir()
        self.source_id = directory_identity(self.source.stat())
        self.dest_id = directory_identity(self.destination.stat())
        self.file = self.source / 'a.txt'
        self.file.write_bytes(b'original')
        self.cancel = Event()

    def during_final_sync(self, action):
        real = os.fsync
        triggered = []
        def sync(fd):
            real(fd)
            if not triggered and directory_identity(os.fstat(fd)) == self.dest_id:
                triggered.append(True)
                action()
        self.addCleanup(lambda: self.assertEqual(triggered, [True]))
        return patch('os.fsync', side_effect=sync)

    def test_copy_replaced_published_file_is_not_success(self):
        target = self.destination / self.file.name
        def replace():
            target.rename(self.root / 'retired')
            target.write_bytes(b'foreign')
        with self.during_final_sync(replace), self.assertRaises(ValueError):
            copy_file(str(self.file), file_identity(self.file.stat()), str(self.destination), self.dest_id, self.cancel)
        self.assertEqual(target.read_bytes(), b'foreign')
        self.assertEqual((self.root / 'retired').read_bytes(), b'original')
        self.assertEqual(self.file.read_bytes(), b'original')

    def test_batch_stops_on_observed_publication_change(self):
        second = self.source / 'b.txt'
        second.write_bytes(b'second')
        target = self.destination / self.file.name
        items = tuple(BatchItem(str(p), file_identity(p.stat())) for p in (self.file, second))
        def edit_after_publish():
            before = target.stat()
            target.write_bytes(b'changed!')
            # Keep the inode and size while making the observed edit deterministic.
            os.utime(target, ns=(before.st_atime_ns, before.st_mtime_ns - 1_000_000_000))
        with self.during_final_sync(edit_after_publish):
            result = copy_batch(items, str(self.destination), self.dest_id, self.cancel)
        self.assertEqual(result.status, 'check-required')
        self.assertEqual(result.completed, ())
        self.assertEqual(result.stopped, items[0])
        self.assertEqual(result.unattempted, items[1:])
        self.assertFalse((self.destination / second.name).exists())
        self.assertEqual(target.read_bytes(), b'changed!')

    def test_folder_destination_replaced_during_sync_is_not_success(self):
        retired = self.root / 'retired'
        def replace():
            self.destination.rename(retired)
            self.destination.mkdir()
            (self.destination / 'foreign').write_bytes(b'keep')
        with self.during_final_sync(replace), self.assertRaises(ValueError):
            copy_folder(str(self.source), entry_identity(self.source.stat()), str(self.destination), self.dest_id, self.cancel)
        self.assertEqual((retired / self.source.name / self.file.name).read_bytes(), b'original')
        self.assertEqual((self.destination / 'foreign').read_bytes(), b'keep')
        self.assertEqual(self.file.read_bytes(), b'original')

    def test_move_replaced_target_is_not_success(self):
        target = self.destination / self.file.name
        def replace():
            target.rename(self.root / 'retired')
            target.write_bytes(b'foreign')
        with self.during_final_sync(replace), self.assertRaises(ValueError):
            move_file(str(self.file), entry_identity(self.file.stat()), self.source_id,
                      str(self.destination), self.dest_id, self.cancel)
        self.assertEqual(target.read_bytes(), b'foreign')
        self.assertEqual((self.root / 'retired').read_bytes(), b'original')
        self.assertFalse(self.file.exists())

    def test_copy_replaced_destination_is_not_success(self):
        retired = self.root / 'retired'
        def replace():
            self.destination.rename(retired)
            self.destination.mkdir()
        with self.during_final_sync(replace), self.assertRaises(ValueError):
            copy_file(str(self.file), file_identity(self.file.stat()), str(self.destination), self.dest_id, self.cancel)
        self.assertEqual((retired / self.file.name).read_bytes(), b'original')
        self.assertEqual(list(self.destination.iterdir()), [])

    def test_move_source_swap_at_rename_is_not_success(self):
        from apps.native.files_move import _rename_noreplace
        retired = self.root / 'retired'
        real_sync = os.fsync
        synced = []
        def replace(source_fd, name, dest_fd, cancel=None, revalidate=None):
            # Inject the residual race after the new identity observations,
            # not during libc preparation (covered by precommit tests).
            def late_revalidate():
                self.assertIsNotNone(revalidate)
                revalidate()
                self.file.rename(retired)
                self.file.write_bytes(b'foreign')
            _rename_noreplace(source_fd, name, dest_fd, cancel, late_revalidate)
        def sync(fd):
            synced.append(directory_identity(os.fstat(fd)))
            real_sync(fd)
        with patch('apps.native.files_move._rename_noreplace', side_effect=replace), \
                patch('os.fsync', side_effect=sync), self.assertRaises(ValueError):
            move_file(str(self.file), entry_identity(self.file.stat()), self.source_id,
                      str(self.destination), self.dest_id, self.cancel)
        self.assertEqual(synced, [self.dest_id, self.source_id])
        self.assertEqual(retired.read_bytes(), b'original')
        self.assertEqual((self.destination / self.file.name).read_bytes(), b'foreign')

    def test_folder_replaced_published_root_is_not_success(self):
        target = self.destination / self.source.name
        retired = self.root / 'retired'
        def replace():
            target.rename(retired)
            target.mkdir()
            (target / 'foreign').write_bytes(b'keep')
        with self.during_final_sync(replace), self.assertRaises(ValueError):
            copy_folder(str(self.source), entry_identity(self.source.stat()), str(self.destination), self.dest_id, self.cancel)
        self.assertEqual((retired / self.file.name).read_bytes(), b'original')
        self.assertEqual((target / 'foreign').read_bytes(), b'keep')

    def test_copy_removed_published_name_is_not_success(self):
        target = self.destination / self.file.name
        with self.during_final_sync(target.unlink), self.assertRaises((OSError, ValueError)):
            copy_file(str(self.file), file_identity(self.file.stat()), str(self.destination), self.dest_id, self.cancel)
        self.assertEqual(list(self.destination.iterdir()), [])
        self.assertEqual(self.file.read_bytes(), b'original')

    def test_copy_publishes_pinned_inode_when_staging_name_swapped_at_link(self):
        target = self.destination / self.file.name
        retired = self.root / 'retired'
        real_link = os.link
        foreign = []

        def replace(*args, **kwargs):
            stage = next(self.destination.glob('.mallow-copy-*'))
            (stage / 'data').rename(retired)
            (stage / 'data').write_bytes(b'foreign')
            foreign.append(stage / 'data')
            return real_link(*args, **kwargs)

        with patch('apps.native.files_copy.os.link', side_effect=replace):
            self.assertFalse(copy_file(str(self.file), file_identity(self.file.stat()),
                                       str(self.destination), self.dest_id, self.cancel))
        self.assertEqual(target.read_bytes(), b'original')
        self.assertEqual(foreign[0].read_bytes(), b'foreign')
        self.assertEqual(retired.read_bytes(), b'original')
        self.assertEqual(self.file.read_bytes(), b'original')

    def test_folder_descendant_edit_during_sync_is_not_success(self):
        sub = self.source / 'nested'
        sub.mkdir()
        (sub / 'texture').write_bytes(b'original')
        target = self.destination / self.source.name / 'nested/texture'
        with self.during_final_sync(lambda: target.write_bytes(b'foreign!')), self.assertRaises(ValueError):
            copy_folder(str(self.source), entry_identity(self.source.stat()), str(self.destination), self.dest_id, self.cancel)
        self.assertEqual(target.read_bytes(), b'foreign!')
        self.assertEqual((sub / 'texture').read_bytes(), b'original')

    def test_cancel_after_publication_does_not_relabel_success(self):
        with self.during_final_sync(self.cancel.set):
            self.assertTrue(copy_folder(str(self.source), entry_identity(self.source.stat()),
                                        str(self.destination), self.dest_id, self.cancel))
        self.assertEqual((self.destination / self.source.name / self.file.name).read_bytes(), b'original')
