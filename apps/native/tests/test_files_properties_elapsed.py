"""Elapsed directory observation boundary, including final path validation."""
import os
from pathlib import Path
import tempfile
from threading import Event
import unittest
from unittest.mock import patch
from contextlib import contextmanager
from apps.native import files_properties as m


class DeadlineTests(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.root = Path(t.name)
        (self.root/'asset.blend').write_bytes(b'123')
        self.cancel = Event()
        self.now = [0.0]
        self.addCleanup(patch.stopall)
        patch.object(m.time,'clock_gettime',side_effect=lambda clock: self.now[0]).start()
        patch.object(m.time,'monotonic',side_effect=lambda: 0.0).start()

    def inspect(self, path=None):
        path = self.root if path is None else path
        return m.inspect_entry(str(path),m.property_identity(path.lstat()),self.cancel)

    def test_suspend_during_stat(self):
        original = os.scandir
        class Entry:
            def stat(inner, **kw):
                self.now[0] = 3.0
                return (self.root/'asset.blend').lstat()
        @contextmanager
        def scan(fd):
            with original(fd):
                yield iter([Entry()])
        with patch.object(m.os,'scandir',side_effect=scan):
            result=self.inspect()
        self.assertTrue(result['limited'])
        self.assertTrue(result['partial'])
        self.assertEqual(result['files'],0)

    def test_elapsed_final_repin(self):
        original=m._pin_path
        calls=[]
        def pin(*args):
            fd=original(*args)
            calls.append(fd)
            if len(calls)==2: self.now[0]=3.0
            return fd
        with patch.object(m,'_pin_path',side_effect=pin):
            result=self.inspect()
        self.assertEqual(len(calls),2)
        self.assertEqual(result['files'],1)
        self.assertTrue(result['partial'])
        self.assertTrue(result['limited'])

    def test_replaced_root_rejected_even_after_deadline(self):
        original=m._pin_path
        calls=[]
        folder=self.root/'folder'
        folder.mkdir()
        def pin(path,check):
            calls.append(path)
            if len(calls)==2:
                folder.rename(self.root/'retired')
                folder.mkdir()
                self.now[0]=3.0
            return original(path,check)
        with patch.object(m,'_pin_path',side_effect=pin),self.assertRaisesRegex(ValueError,'replaced'):
            self.inspect(folder)

    def test_normal_directory_and_file_unchanged(self):
        before=set(os.listdir('/proc/self/fd'))
        result=self.inspect()
        self.assertFalse(result['partial'])
        self.assertEqual(result['sizeBytes'],'3')
        self.assertFalse(self.inspect(self.root/'asset.blend')['partial'])
        self.assertEqual(set(os.listdir('/proc/self/fd')),before)


if __name__=='__main__':
    unittest.main()
