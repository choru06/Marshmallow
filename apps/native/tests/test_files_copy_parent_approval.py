"""Copy approval binds the parent, even when hardlinks preserve file stamps."""
import os
from pathlib import Path
import tempfile
from threading import Event
import unittest
from unittest.mock import patch

from apps.native import files_batch_copy as batch
from apps.native.files_copy import copy_file
from apps.native.files_mutations import directory_identity
from apps.native.files_preview import file_identity


class ParentApprovalTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.source, self.alt, self.dst = (self.root/name for name in ('source','alternate','dest'))
        for path in (self.source,self.alt,self.dst):
            path.mkdir()
        for name in ('a','b','c'):
            path = self.source/name
            path.write_bytes(name.encode()*64)
            os.link(path,self.alt/name)
        self.items = tuple(batch.BatchItem(str(self.source/name),file_identity((self.source/name).stat()))
                           for name in ('a','b','c'))
        self.src_id = directory_identity(self.source.stat())
        self.dst_id = directory_identity(self.dst.stat())
        self.cancel = Event()

    def swap(self):
        self.source.rename(self.root/'retired')
        self.alt.rename(self.source)
        for item in self.items:
            self.assertEqual(file_identity(os.stat(item.path)),item.expected)

    def run_batch(self, progress=None, **kwargs):
        return batch.copy_batch(self.items,str(self.dst),self.dst_id,self.cancel,progress,**kwargs)

    def test_before_transfer(self):
        self.swap()
        result = self.run_batch(source_directory=self.src_id)
        self.assertEqual(result.status,'check-required')
        self.assertEqual(result.stopped,self.items[0])
        self.assertEqual(result.completed,())
        self.assertFalse(list(self.dst.iterdir()))

    def test_during_transfer(self):
        def progress(done,total):
            if done and self.alt.exists():
                self.swap()
        result = self.run_batch(progress,source_directory=self.src_id)
        self.assertEqual(result.status,'check-required')
        self.assertEqual(result.completed,())
        self.assertFalse(list(self.dst.iterdir()))

    def test_between_files(self):
        def wrapped(*args,**kwargs):
            result = copy_file(*args,**kwargs)
            if self.alt.exists():
                self.swap()
            return result
        with patch.object(batch,'copy_file',side_effect=wrapped):
            result = self.run_batch(source_directory=self.src_id)
        self.assertEqual(result.status,'check-required')
        self.assertEqual(result.completed,self.items[:1])
        self.assertEqual(result.stopped,self.items[1])
        self.assertEqual(result.unattempted,self.items[2:])
        self.assertEqual([p.name for p in self.dst.iterdir()],['a'])

    def test_normal_and_invalid_parent(self):
        for identity in ((),(1,2,True),[1,2,3]):
            with self.assertRaises(ValueError):
                self.run_batch(source_directory=identity)
        self.assertFalse(list(self.dst.iterdir()))
        result = self.run_batch(source_directory=self.src_id)
        self.assertEqual(result.status,'complete')
        self.assertEqual(result.completed,self.items)

    def test_single_copy_uses_same_engine_boundary(self):
        self.swap()
        item = self.items[0]
        with self.assertRaisesRegex(ValueError,'source directory changed'):
            copy_file(item.path,item.expected,str(self.dst),self.dst_id,self.cancel,
                      source_directory=self.src_id)
        self.assertFalse(list(self.dst.iterdir()))
