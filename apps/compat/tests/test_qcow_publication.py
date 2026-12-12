# SPDX-License-Identifier: MIT
"""Real filesystem publication; qemu-img output is a disposable fixture."""
import os
from pathlib import Path
import stat
import struct
import tempfile
import unittest
from unittest.mock import patch

from apps.compat import qcow


class PublicationTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.parent = self.root / 'selected'
        self.parent.mkdir()
        self.target = self.parent / 'new.img'
        self.binary = self.root / 'qemu-img'
        self.binary.write_bytes(b'fixture')
        self.binary.chmod(0o700)
        self.data = b'approved' * 128
        self.stage = None

    def tool(self, argv, **kwargs):
        self.stage = Path(kwargs['cwd']).resolve(strict=True)
        (self.stage / 'image').write_bytes(self.data)
        return type('Result', (), {'returncode': 0})()

    def publish(self, fmt='raw', size=None, verify_source=None, on_published=None):
        with patch.object(qcow.os, 'geteuid', return_value=1000), \
             patch.object(qcow, 'command', return_value=str(self.binary)), \
             patch.object(qcow.subprocess, 'run', side_effect=self.tool):
            return qcow.publish_image(self.target, fmt, ['create'],
                                      len(self.data) if size is None else size,
                                      verify_source=verify_source, on_published=on_published)

    def test_stage_swap_at_publication_never_links_or_deletes_foreign_inode(self):
        link = os.link

        def swap(*args, **kwargs):
            (self.stage / 'image').rename(self.stage / 'approved')
            (self.stage / 'image').write_bytes(b'foreign')
            return link(*args, **kwargs)

        with patch.object(qcow.os, 'link', side_effect=swap):
            with self.assertRaises(ValueError):
                self.publish()
        self.assertEqual((self.stage / 'image').read_bytes(), b'foreign')
        self.assertEqual((self.stage / 'approved').read_bytes(), self.data)
        if self.target.exists():
            self.assertEqual(self.target.read_bytes(), self.data)
            self.assertTrue(os.path.samefile(self.target, self.stage / 'approved'))

    def test_parent_replaced_after_directory_sync_does_not_report_success(self):
        sync = os.fsync
        displaced = self.root / 'displaced'

        def swap(fd):
            sync(fd)
            if stat.S_ISDIR(os.fstat(fd).st_mode) and not displaced.exists():
                self.parent.rename(displaced)
                self.parent.mkdir()
                self.target.write_bytes(b'foreign')

        with patch.object(qcow.os, 'fsync', side_effect=swap):
            with self.assertRaises(ValueError):
                self.publish()
        self.assertEqual(self.target.read_bytes(), b'foreign')
        self.assertEqual((displaced / self.target.name).read_bytes(), self.data)

    def test_published_name_replaced_after_sync_is_not_success(self):
        sync = os.fsync
        displaced = self.parent / 'approved'
        receipts = []

        def swap(fd):
            sync(fd)
            if stat.S_ISDIR(os.fstat(fd).st_mode) and not displaced.exists():
                self.target.rename(displaced)
                self.target.write_bytes(b'foreign')

        with patch.object(qcow.os, 'fsync', side_effect=swap):
            with self.assertRaises(ValueError):
                self.publish(on_published=receipts.append)
        self.assertEqual(receipts, [])
        self.assertEqual(self.target.read_bytes(), b'foreign')
        self.assertEqual(displaced.read_bytes(), self.data)

    def test_output_content_changed_after_file_sync_is_not_published(self):
        sync = os.fsync

        def mutate(fd):
            sync(fd)
            if stat.S_ISREG(os.fstat(fd).st_mode):
                (self.stage / 'image').write_bytes(b'foreign')

        with patch.object(qcow.os, 'fsync', side_effect=mutate):
            with self.assertRaises(ValueError):
                self.publish()
        self.assertFalse(self.target.exists())

    def test_replaced_staging_directory_is_not_removed(self):
        calls = 0
        displaced = self.parent / 'displaced'

        def verify():
            nonlocal calls
            calls += 1
            if calls == 2:
                self.stage.rename(displaced)
                self.stage.mkdir()

        with self.assertRaises(ValueError):
            self.publish(verify_source=verify)
        self.assertEqual(calls, 2)
        self.assertTrue(self.stage.is_dir())
        self.assertFalse(self.target.exists())

    def test_failed_tool_cleans_its_partial_output(self):
        original = self.tool

        def fail(argv, **kwargs):
            original(argv, **kwargs)
            return type('Result', (), {'returncode': 1})()

        self.tool = fail
        with self.assertRaises(ValueError):
            self.publish()
        self.assertFalse(self.target.exists())
        self.assertFalse(list(self.parent.glob('.mallow-image-*')))

    def test_normal_raw_and_qcow_publication_and_collision(self):
        for fmt in ('raw', 'qcow2'):
            with self.subTest(fmt=fmt):
                size = len(self.data)
                if fmt == 'qcow2':
                    header = bytearray(4 * 65536)
                    size = 1024**3
                    struct.pack_into('>4sIQIIQIIQQIIQQQQII', header, 0, b'QFI\xfb', 3,
                                     0, 0, 16, size, 0, 2, 3 * 65536,
                                     65536, 1, 0, 0, 0, 0, 0, 4, 104)
                    self.data = bytes(header)
                result = self.publish(fmt, size)
                self.assertEqual(result['size_bytes'], size)
                self.assertEqual(self.target.read_bytes(), self.data)
                self.assertEqual(self.target.stat().st_mode & 0o777, 0o600)
                self.assertFalse(list(self.parent.glob('.mallow-image-*')))
                with self.assertRaises(ValueError):
                    self.publish(fmt, size)
                self.assertEqual(self.target.read_bytes(), self.data)
                self.target.unlink()

    def test_replacement_before_stage_open_preserves_existing_file(self):
        mkdir = os.mkdir
        foreign = self.parent / 'foreign'
        foreign.mkdir(mode=0o700)
        (foreign / 'image').write_bytes(b'important guest data')
        displaced = self.parent / 'original-stage'
        def swap(name, *args, **kwargs):
            mkdir(name, *args, **kwargs)
            if str(name).startswith('.mallow-image-'):
                stage = self.parent / name
                stage.rename(displaced)
                foreign.rename(stage)
        with patch.object(qcow.os, 'mkdir', side_effect=swap):
            with self.assertRaises(ValueError):
                self.publish()
        stage = next(self.parent.glob('.mallow-image-*'))
        self.assertIsNone(self.stage)
        self.assertEqual((stage / 'image').read_bytes(), b'important guest data')
        self.assertFalse(self.target.exists())

    def test_preexisting_stage_is_not_deleted_on_tool_lookup_failure(self):
        mkdir = os.mkdir
        foreign = self.parent / 'foreign'
        foreign.mkdir(mode=0o700)
        (foreign / 'image').write_bytes(b'important guest data')
        def swap(name, *args, **kwargs):
            mkdir(name, *args, **kwargs)
            if str(name).startswith('.mallow-image-'):
                stage = self.parent / name
                stage.rename(self.parent / 'original-stage')
                foreign.rename(stage)
        with patch.object(qcow.os, 'mkdir', side_effect=swap), \
             patch.object(qcow.os, 'geteuid', return_value=1000), \
             patch.object(qcow, 'command', side_effect=qcow.CompatError('missing tool')):
            with self.assertRaises(ValueError):
                qcow.publish_image(self.target, 'raw', ['create'], len(self.data))
        stage = next(self.parent.glob('.mallow-image-*'))
        self.assertEqual((stage / 'image').read_bytes(), b'important guest data')
        self.assertFalse(self.target.exists())

    def test_output_replaced_during_source_check_is_not_adopted(self):
        def verify():
            original = self.stage / 'approved'
            if not original.exists():
                (self.stage / 'image').rename(original)
                (self.stage / 'image').write_bytes(b'F' * len(self.data))
        with self.assertRaises(ValueError):
            self.publish(verify_source=verify)
        self.assertFalse(self.target.exists())
        self.assertEqual((self.stage / 'approved').read_bytes(), self.data)
        self.assertEqual((self.stage / 'image').read_bytes(), b'F' * len(self.data))

    def test_edited_output_is_preserved_on_failure(self):
        sync = os.fsync
        def mutate(fd):
            sync(fd)
            if stat.S_ISREG(os.fstat(fd).st_mode):
                (self.stage / 'image').write_bytes(b'foreign')
        with patch.object(qcow.os, 'fsync', side_effect=mutate):
            with self.assertRaises(ValueError):
                self.publish()
        self.assertFalse(self.target.exists())
        self.assertEqual((self.stage / 'image').read_bytes(), b'foreign')

    def test_native_raw_edited_during_sync_is_preserved_without_receipt(self):
        sync = os.fsync
        receipts = []

        def mutate(fd):
            sync(fd)
            if stat.S_ISREG(os.fstat(fd).st_mode):
                self.stage = next(self.parent.glob('.mallow-image-*'))
                (self.stage / 'image').write_bytes(b'important guest data')

        with patch.object(qcow.os, 'geteuid', return_value=1000), \
             patch.object(qcow.os, 'fsync', side_effect=mutate):
            with self.assertRaises(qcow.CompatError):
                qcow.publish_image(self.target, 'raw', None, len(self.data), on_published=receipts.append)
        self.assertFalse(self.target.exists())
        self.assertEqual((self.stage / 'image').read_bytes(), b'important guest data')
        self.assertEqual(receipts, [])

    def test_callback_receives_verified_receipt_without_changing_public_result(self):
        receipts = []
        result = self.publish(on_published=receipts.append)
        self.assertEqual(receipts, [qcow.file_stamp(self.target.stat())])
        self.assertEqual(set(result), {'path', 'format', 'size_bytes', 'warning'})
        with self.assertRaises(ValueError):
            self.publish(on_published=receipts.append)
        self.assertEqual(len(receipts), 1)


if __name__ == '__main__':
    unittest.main()
