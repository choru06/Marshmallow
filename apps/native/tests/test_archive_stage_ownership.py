"""Real filesystem checks for extraction staging identity and cleanup."""
import os
from pathlib import Path
import shutil
import tempfile
from threading import Event
import unittest
from unittest.mock import patch

from apps.native import archive_zip as m
from apps.native.archive_fs import CopyCancelled, directory_identity


class ArchiveStageOwnershipTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.dest = self.root / 'dest'
        self.dest.mkdir()
        self.displaced = self.root / 'displaced'
        self.cancel = Event()

    def stage(self):
        return next(self.dest.glob('.mallow-zip-*'))

    def publish(self, build):
        before = len(os.listdir('/proc/self/fd'))
        try:
            return m._publish(str(self.dest), directory_identity(self.dest.stat()),
                              'unpacked', self.cancel, build, before_publish=lambda: None)
        finally:
            self.assertEqual(len(os.listdir('/proc/self/fd')), before)

    @staticmethod
    def build(target):
        output = Path(target)
        output.mkdir(mode=0o700, exist_ok=True)
        (output / 'partial').mkdir()
        (output / 'partial' / 'data').write_bytes(b'approved')

    def swap(self, path):
        path.rename(self.displaced)
        path.mkdir(mode=0o700)
        (path / 'keep').write_bytes(b'user data')

    def test_stage_replaced_at_recursive_cleanup_is_preserved(self):
        def build(target):
            self.build(target)
            raise CopyCancelled('fixture')

        rmtree = shutil.rmtree
        replaced = []

        def swap_then_remove(path, *args, **kwargs):
            if not replaced:
                stage = self.stage()
                replaced.append(stage)
                self.swap(stage)
            return rmtree(path, *args, **kwargs)

        with patch.object(m.shutil, 'rmtree', side_effect=swap_then_remove):
            with self.assertRaises((CopyCancelled, OSError)):
                self.publish(build)
        self.assertEqual((replaced[0] / 'keep').read_bytes(), b'user data')
        self.assertFalse((self.dest / 'unpacked').exists())

    def test_output_replaced_at_recursive_cleanup_is_preserved(self):
        def build(target):
            self.build(target)
            raise CopyCancelled('fixture')

        rmtree = shutil.rmtree
        replaced = []

        def swap_then_remove(path, *args, **kwargs):
            if not replaced:
                output = self.stage() / 'unpacked'
                replaced.append(output)
                self.swap(output)
            return rmtree(path, *args, **kwargs)

        with patch.object(m.shutil, 'rmtree', side_effect=swap_then_remove):
            with self.assertRaises((CopyCancelled, OSError)):
                self.publish(build)
        self.assertEqual((replaced[0] / 'keep').read_bytes(), b'user data')
        self.assertFalse((self.dest / 'unpacked').exists())

    def test_replaced_output_during_build_is_never_published(self):
        def build(target):
            self.build(target)
            self.swap(self.stage() / 'unpacked')

        with self.assertRaises((ValueError, OSError)):
            self.publish(build)
        self.assertEqual((self.stage() / 'unpacked' / 'keep').read_bytes(), b'user data')
        self.assertEqual((self.displaced / 'partial' / 'data').read_bytes(), b'approved')
        self.assertFalse((self.dest / 'unpacked').exists())

    def test_regular_failure_removes_only_owned_partial_tree(self):
        def build(target):
            self.build(target)
            raise CopyCancelled('fixture')
        with self.assertRaises(CopyCancelled):
            self.publish(build)
        self.assertEqual(list(self.dest.iterdir()), [])

    def test_normal_publication_and_existing_destination(self):
        self.assertTrue(self.publish(self.build))
        self.assertEqual((self.dest / 'unpacked' / 'partial' / 'data').read_bytes(), b'approved')
        with self.assertRaises(FileExistsError):
            self.publish(self.build)
        self.assertEqual(list(self.dest.iterdir()), [self.dest / 'unpacked'])
        self.assertEqual((self.dest / 'unpacked' / 'partial' / 'data').read_bytes(), b'approved')


    def replace_before_open(self, output, build):
        real_open = os.open
        replaced = []

        def substitute(path, flags, *args, **kwargs):
            match = (path == 'unpacked' and kwargs.get('dir_fd') is not None) if output else (
                isinstance(path, str) and Path(path).name.startswith('.mallow-zip-'))
            if match and not replaced:
                target = self.stage() / 'unpacked' if output else self.stage()
                self.swap(target)
                replaced.append(target)
            return real_open(path, flags, *args, **kwargs)

        with patch.object(m.os, 'open', side_effect=substitute):
            with self.assertRaises((ValueError, OSError, CopyCancelled)):
                self.publish(build)
        self.assertEqual(len(replaced), 1)
        self.assertEqual((replaced[0] / 'keep').read_bytes(), b'user data')
        self.assertEqual(list(replaced[0].iterdir()), [replaced[0] / 'keep'])
        self.assertEqual(list(self.displaced.iterdir()), [])
        self.assertFalse((self.dest / 'unpacked').exists())

    def test_stage_replaced_before_open_is_not_adopted(self):
        self.replace_before_open(False, self.build)

    def test_output_replaced_before_open_is_not_published(self):
        self.replace_before_open(True, self.build)

    def test_output_replaced_before_open_is_not_deleted_on_failure(self):
        def build(target):
            self.build(target)
            raise CopyCancelled('fixture')

        self.replace_before_open(True, build)


if __name__ == '__main__':
    unittest.main()
