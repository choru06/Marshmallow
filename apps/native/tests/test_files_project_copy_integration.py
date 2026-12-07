"""Exercise the shared copy engine through batch and project-folder plans."""
import errno
import os
import tempfile
import unittest
from pathlib import Path
from threading import Event
from unittest.mock import patch

from apps.native.files_batch_copy import BatchItem, copy_batch
from apps.native.files_copy import CHUNK, KERNEL_COPY_MIN
from apps.native.files_folder_copy import copy_folder
from apps.native.files_mutations import directory_identity, entry_identity
from apps.native.files_preview import file_identity


class ProjectCopyTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.project = self.root / '작업'
        self.project.mkdir()
        self.dest = self.root / 'backup'
        self.dest.mkdir()
        self.dest_id = directory_identity(self.dest.stat())
        self.cancel = Event()

    def assets(self):
        dense = self.project / 'scene.blend'
        dense.write_bytes(b'x' * KERNEL_COPY_MIN)
        sparse = self.project / 'cache.bin'
        with sparse.open('wb') as file:
            file.seek(CHUNK)
            file.write(b'cache')
            file.truncate(5 * CHUNK)
        info = sparse.stat()
        if info.st_blocks * 512 >= info.st_size or not hasattr(os, 'SEEK_HOLE'):
            self.skipTest('filesystem does not support sparse extents')
        with sparse.open('rb') as file:
            try:
                hole = os.lseek(file.fileno(), 0, os.SEEK_HOLE)
            except OSError:
                self.skipTest('filesystem does not report sparse extents')
        if hole != 0:
            self.skipTest('filesystem reports leading hole as data')
        return dense, sparse

    def folder(self, progress=None):
        return copy_folder(str(self.project), entry_identity(self.project.stat()),
                           str(self.dest), self.dest_id, self.cancel, progress)

    def check_assets(self, assets, target):
        for source in assets:
            copied = target / source.name
            self.assertEqual(copied.read_bytes(), source.read_bytes())
            self.assertEqual(copied.stat().st_size, source.stat().st_size)
        # Physical allocation may vary; on this same filesystem holes must
        # not be materialized as the full logical size.
        self.assertLess((target / assets[1].name).stat().st_blocks * 512,
                        assets[1].stat().st_size)

    def test_batch_and_folder_reuse_sparse_and_dense_engine(self):
        assets = self.assets()
        total = sum(p.stat().st_size for p in assets)
        plan = tuple(BatchItem(str(p), file_identity(p.stat())) for p in assets)
        for mode in ('batch', 'folder'):
            updates = []
            def report(done, size):
                updates.append((done, size))
            if mode == 'batch':
                result = copy_batch(plan, str(self.dest), self.dest_id, self.cancel, report)
                self.assertEqual(result.status, 'complete')
                self.assertEqual(result.completed, plan)
                target = self.dest
            else:
                self.assertTrue(self.folder(report))
                target = self.dest / self.project.name
            self.check_assets(assets, target)
            self.assertEqual(updates[0], (0, total))
            self.assertEqual(updates[-1], (total, total))
            self.assertEqual(updates, sorted(updates))

    def test_batch_directory_sync_warning_stops_with_committed_item(self):
        first, second = (self.project / name for name in ('a.txt', 'b.txt'))
        for path in (first, second):
            path.write_text(path.name)
        plan = tuple(BatchItem(str(p), file_identity(p.stat())) for p in (first, second))
        real_sync = os.fsync
        def sync(fd):
            if directory_identity(os.fstat(fd)) == self.dest_id:
                raise OSError(errno.EIO, 'destination sync')
            real_sync(fd)
        with patch('os.fsync', side_effect=sync):
            result = copy_batch(plan, str(self.dest), self.dest_id, self.cancel)
        self.assertEqual(result.status, 'cleanup-warning')
        self.assertEqual(result.completed, plan[:1])
        self.assertEqual(result.unattempted, plan[1:])
        self.assertIsNone(result.stopped)
        self.assertEqual((self.dest / first.name).read_text(), first.name)
        self.assertFalse((self.dest / second.name).exists())
        self.assertTrue(second.exists())

    def test_folder_final_directory_sync_follows_staging_cleanup(self):
        (self.project / 'a.txt').write_text('original')
        real_sync = os.fsync
        final = self.dest / self.project.name
        observed = []
        def sync(fd):
            if directory_identity(os.fstat(fd)) == self.dest_id:
                observed.append(sorted(p.name for p in self.dest.iterdir()))
            real_sync(fd)
        with patch('os.fsync', side_effect=sync):
            self.assertTrue(self.folder())
        self.assertEqual(observed, [[self.project.name]])
        self.assertEqual((final / 'a.txt').read_text(), 'original')

    def test_folder_cleanup_warning_still_syncs_published_destination(self):
        (self.project / 'a.txt').write_text('original')
        real_sync, real_rmdir = os.fsync, os.rmdir
        observed = []
        def sync(fd):
            if directory_identity(os.fstat(fd)) == self.dest_id:
                observed.append('sync')
            real_sync(fd)
        def rmdir(path, **kwargs):
            if path.startswith('.mallow-folder-'):
                observed.append('cleanup')
                raise OSError(errno.EIO, 'cleanup')
            return real_rmdir(path, **kwargs)
        with patch('os.fsync', side_effect=sync), patch('os.rmdir', side_effect=rmdir):
            self.assertFalse(self.folder())
        self.assertEqual(observed, ['cleanup', 'sync'])
        self.assertEqual((self.dest / self.project.name / 'a.txt').read_text(), 'original')
        self.assertEqual((self.project / 'a.txt').read_text(), 'original')
