"""Large sparse extents can use the bounded kernel copy without losing holes."""
import errno
import hashlib
import os
import tempfile
import unittest
from pathlib import Path
from threading import Event
from unittest.mock import patch

from apps.native.files_copy import CHUNK, CopyCancelled, copy_file
from apps.native.files_mutations import directory_identity
from apps.native.files_preview import file_identity


@unittest.skipUnless(all(hasattr(os, attr) for attr in ('copy_file_range','SEEK_DATA','SEEK_HOLE')),
                     'Linux extent/kernel copy unavailable')
class SparseKernelCopyTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.source = root/'large.blend'
        self.dest = root/'dest'
        self.dest.mkdir()
        self.target = self.dest/self.source.name
        self.cancel = Event()
        self.offsets = [4*CHUNK,24*CHUNK]
        self.extent_size = 9*CHUNK
        with self.source.open('wb') as f:
            data = os.urandom(CHUNK)
            for offset in self.offsets:
                f.seek(offset)
                for _ in range(9):
                    f.write(data)
            f.truncate(40*CHUNK)
        info = self.source.stat()
        if info.st_blocks*512 >= info.st_size:
            self.skipTest('filesystem does not report sparse files')
        with self.source.open('rb') as f:
            try:
                start = os.lseek(f.fileno(),0,os.SEEK_DATA)
                end = os.lseek(f.fileno(),start,os.SEEK_HOLE)
                second = os.lseek(f.fileno(),end,os.SEEK_DATA)
                last = os.lseek(f.fileno(),second,os.SEEK_HOLE)
            except OSError:
                self.skipTest('filesystem cannot report extents')
        if (start,end,second,last) != (self.offsets[0],self.offsets[0]+self.extent_size,
                                       self.offsets[1],self.offsets[1]+self.extent_size):
            self.skipTest('filesystem reports different extents')
        self.expected = file_identity(info)

    def copy(self, progress=None):
        return copy_file(str(self.source),self.expected,str(self.dest),
                         directory_identity(self.dest.stat()),self.cancel,progress)

    def assert_payload(self):
        def digest(path):
            with path.open('rb') as f:
                return hashlib.file_digest(f,'sha256').digest()
        self.assertEqual(digest(self.target),digest(self.source))
        info=self.target.stat()
        self.assertEqual(info.st_size,self.expected[2])
        self.assertLess(info.st_blocks*512,info.st_size)

    def test_actual_kernel_or_fallback_keeps_holes(self):
        progress=[]
        with patch('os.copy_file_range',wraps=os.copy_file_range) as kernel:
            self.assertTrue(self.copy(progress.append))
        self.assertGreater(kernel.call_count,0)
        self.assertTrue(all(0<c.args[2]<=CHUNK for c in kernel.call_args_list))
        self.assertEqual(progress,sorted(progress))
        self.assertEqual(progress[-1],self.expected[2])
        self.assert_payload()

    def test_partial_kernel_then_fallback_disables_later_extent(self):
        for failure in (errno.EXDEV,errno.EOPNOTSUPP,errno.EINVAL,errno.ENOSYS,None):
            calls=[]
            def kernel(src,out,count):
                calls.append(os.lseek(src,0,os.SEEK_CUR))
                if len(calls)==1:
                    return os.write(out,os.read(src,min(count,CHUNK//2)))
                if failure is None:
                    return 0
                raise OSError(failure,'unsupported')
            with self.subTest(failure=failure):
                progress=[]
                with patch('os.copy_file_range',side_effect=kernel):
                    self.assertTrue(self.copy(progress.append))
                self.assertEqual(calls,[self.offsets[0],self.offsets[0]+CHUNK//2])
                self.assertEqual(progress,sorted(progress))
                self.assertEqual(progress[-1],self.expected[2])
                self.assert_payload()
                self.target.unlink()

    def test_kernel_error_or_cancel_does_not_publish(self):
        with patch('os.copy_file_range',side_effect=OSError(errno.ENOSPC,'full')):
            with self.assertRaises(OSError):
                self.copy()
        self.assertEqual(list(self.dest.iterdir()),[])
        def progress(done):
            if done>self.offsets[0]:
                self.cancel.set()
        def kernel(src,out,count):
            return os.write(out,os.read(src,min(count,CHUNK//2)))
        with patch('os.copy_file_range',side_effect=kernel) as transfer:
            with self.assertRaises(CopyCancelled):
                self.copy(progress)
        transfer.assert_called_once()
        self.assertEqual(list(self.dest.iterdir()),[])
        self.assertEqual(file_identity(self.source.stat()),self.expected)
