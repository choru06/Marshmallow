import errno
import tempfile
import unittest
from pathlib import Path
from threading import Event
from unittest.mock import patch

from apps.native.files_batch_copy import BatchItem, copy_batch
from apps.native.files_copy import copy_file
from apps.native.files_mutations import directory_identity
from apps.native.files_preview import file_identity


class BatchCopyTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.dest = self.root / 'dest'
        self.dest.mkdir()
        self.paths = [self.root / name for name in ('한글.blend', 'texture.png', 'empty.txt')]
        for path, data in zip(self.paths, (b'a' * 1500000, b'b' * 17, b'')):
            path.write_bytes(data)
        self.items = tuple(BatchItem(str(p), file_identity(p.stat())) for p in self.paths)
        self.dest_id = directory_identity(self.dest.stat())
        self.cancel = Event()

    def run_batch(self, items=None, progress=None):
        return copy_batch(self.items if items is None else items, str(self.dest),
                          self.dest_id, self.cancel, progress)

    def test_success_aggregate_progress_and_source_preservation(self):
        updates = []
        result = self.run_batch(progress=lambda done, total: updates.append((done, total)))
        self.assertEqual(result.status, 'complete')
        self.assertEqual(result.completed, self.items)
        self.assertEqual(result.unattempted, ())
        self.assertEqual(updates[0], (0, 1500017))
        self.assertEqual(updates[-1], (1500017, 1500017))
        self.assertEqual(updates, sorted(updates))
        for path in self.paths:
            self.assertEqual((self.dest / path.name).read_bytes(), path.read_bytes())
        self.assertEqual(len(list(self.dest.iterdir())), 3)

    def test_collision_stops_preserves_completed_and_existing(self):
        (self.dest / self.paths[1].name).write_bytes(b'existing')
        result = self.run_batch()
        self.assertEqual(result.status, 'collision')
        self.assertEqual(result.completed, self.items[:1])
        self.assertEqual(result.stopped, self.items[1])
        self.assertEqual(result.unattempted, self.items[2:])
        self.assertEqual((self.dest / self.paths[1].name).read_bytes(), b'existing')
        self.assertFalse((self.dest / self.paths[2].name).exists())

    def test_cancel_before_and_between_items(self):
        self.cancel.set()
        result = self.run_batch()
        self.assertEqual(result.status, 'cancelled')
        self.assertEqual(result.unattempted, self.items)
        self.assertFalse(list(self.dest.iterdir()))
        self.cancel.clear()
        def copy_then_cancel(*args):
            result = copy_file(*args)
            self.cancel.set()
            return result
        with patch('apps.native.files_batch_copy.copy_file', side_effect=copy_then_cancel):
            result = self.run_batch()
        self.assertEqual(result.status, 'cancelled')
        self.assertEqual(result.completed, self.items[:1])
        self.assertEqual(result.unattempted, self.items[1:])

    def test_cancel_inside_file_cleans_partial_output(self):
        def stop(done, total):
            if done > 0:
                self.cancel.set()
        result = self.run_batch(progress=stop)
        self.assertEqual(result.status, 'cancelled')
        self.assertEqual(result.stopped, self.items[0])
        self.assertFalse(result.completed)
        self.assertEqual(result.unattempted, self.items[1:])
        self.assertFalse(list(self.dest.iterdir()))

    def test_stale_source_and_io_error_stop_without_retry(self):
        self.paths[1].write_bytes(b'changed')
        result = self.run_batch()
        self.assertEqual(result.status, 'check-required')
        self.assertEqual(result.completed, self.items[:1])
        self.assertEqual(result.stopped, self.items[1])
        self.assertEqual(result.unattempted, self.items[2:])
        (self.dest / self.paths[0].name).unlink()
        with patch('apps.native.files_batch_copy.copy_file', side_effect=OSError(errno.ENOSPC, 'full')):
            result = self.run_batch()
        self.assertEqual(result.error_number, errno.ENOSPC)
        self.assertEqual(result.status, 'check-required')
        self.assertFalse(result.completed)

    def test_cleanup_warning_is_committed_and_stops(self):
        def committed_warning(*args):
            self.assertTrue(copy_file(*args))
            return False
        with patch('apps.native.files_batch_copy.copy_file', side_effect=committed_warning):
            result = self.run_batch()
        self.assertEqual(result.status, 'cleanup-warning')
        self.assertEqual(result.completed, self.items[:1])
        self.assertEqual(result.unattempted, self.items[1:])
        self.assertIsNone(result.stopped)
        self.assertTrue((self.dest / self.paths[0].name).is_file())

    def test_reject_invalid_plan_before_any_write(self):
        other = self.root / 'other'
        other.mkdir()
        same_name = other / self.paths[0].name
        same_name.touch()
        collision = BatchItem(str(same_name), file_identity(same_name.stat()))
        for items in ((), self.items * 34, (self.items[0], self.items[0]),
                      (self.items[0], collision), (BatchItem('relative', (0, 0, 0, 0, 0)),),
                      (BatchItem(str(self.paths[0]), (0, 0, -1, 0, 0)),)):
            with self.subTest(items=items):
                with self.assertRaises(ValueError):
                    self.run_batch(items)
        self.assertFalse(list(self.dest.iterdir()))

    def test_replaced_destination_is_not_written(self):
        self.dest.rename(self.root / 'old')
        self.dest.mkdir()
        result = self.run_batch()
        self.assertEqual(result.status, 'check-required')
        self.assertFalse(result.completed)
        self.assertFalse(list(self.dest.iterdir()))
        self.assertFalse(list((self.root / 'old').iterdir()))
