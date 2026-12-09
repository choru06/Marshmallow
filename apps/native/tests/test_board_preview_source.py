"""Reference image reads bind to the verified file, not a changing name."""
from contextlib import contextmanager
from io import BytesIO
import os
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch

from PIL import Image
from apps.native import board_core as board


class PreviewSourceTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.folder = self.root / 'selected'
        self.folder.mkdir()
        self.path = self.folder / '레퍼런스.png'
        Image.new('RGBA', (40, 20), (200, 50, 30, 128)).save(self.path)
        os.utime(self.path, ns=(1_000_000_000, 1_000_000_000))
        self.raw = self.path.read_bytes()

    @contextmanager
    def after_read(self, change):
        original = os.fdopen
        @contextmanager
        def wrap(fd, mode, **kwargs):
            with original(fd, mode, **kwargs) as stream:
                read = stream.read
                def changed(size):
                    data = read(size)
                    change()
                    return data
                with patch.object(stream, 'read', side_effect=changed):
                    yield stream
        with patch.object(board.os, 'fdopen', side_effect=wrap):
            yield

    def test_same_size_edit_with_restored_mtime_rejected(self):
        info = self.path.stat()
        def change():
            time.sleep(.02)
            modified = bytearray(self.raw)
            modified[-1] ^= 1
            self.path.write_bytes(modified)
            os.utime(self.path, ns=(info.st_atime_ns, info.st_mtime_ns))
            self.assertEqual(self.path.stat().st_size, info.st_size)
            self.assertNotEqual(self.path.stat().st_ctime_ns, info.st_ctime_ns)
        with self.after_read(change), self.assertRaisesRegex(ValueError, 'changed-file'):
            board.preview_file(self.path)

    def test_replaced_ancestor_is_not_reported_as_selected_image(self):
        retired = self.root / 'retired'
        def change():
            self.folder.rename(retired)
            self.folder.mkdir()
            Image.new('RGB', (8, 8), 'blue').save(self.path)
        with self.after_read(change):
            self.assertEqual(board.inspect_batch([self.path]), ([], 1))
        self.assertEqual((retired / self.path.name).read_bytes(), self.raw)
        _, preview = board.preview_file(self.path)
        with Image.open(BytesIO(preview)) as image:
            self.assertEqual(image.size, (8, 8))

    def test_special_file_replacement_never_content_opened(self):
        original = os.open
        flags_seen = []
        def opened(path, flags, *args, **kwargs):
            flags_seen.append(flags)
            if len(flags_seen) == 1:
                self.path.unlink()
                os.mkfifo(self.path)
            return original(path, flags, *args, **kwargs)
        with patch.object(board.os, 'open', side_effect=opened), self.assertRaises(ValueError):
            board.preview_file(self.path)
        self.assertEqual(len(flags_seen), 1)
        self.assertTrue(flags_seen[0] & os.O_PATH)

    def test_failed_stream_creation_closes_every_descriptor(self):
        original = os.open
        descriptors = []
        def opened(*args, **kwargs):
            fd = original(*args, **kwargs)
            descriptors.append(fd)
            return fd
        try:
            with patch.object(board.os, 'open', side_effect=opened), \
                 patch.object(board.os, 'fdopen', side_effect=RuntimeError('stream failed')):
                with self.assertRaisesRegex(RuntimeError, 'stream failed'):
                    board.preview_file(self.path)
            self.assertEqual(len(descriptors), 2)
            for fd in descriptors:
                with self.assertRaises(OSError):
                    os.fstat(fd)
        finally:
            for fd in descriptors:
                try:
                    os.close(fd)
                except OSError:
                    pass

    def test_read_budget_uses_observed_size_and_preview_stays_identical(self):
        expected = board.preview_file(self.path)
        original = os.fdopen
        requests = []
        @contextmanager
        def wrap(fd, mode, **kwargs):
            with original(fd, mode, **kwargs) as stream:
                read = stream.read
                def observed(size):
                    requests.append(size)
                    return read(size)
                with patch.object(stream, 'read', side_effect=observed):
                    yield stream
        with patch.object(board.os, 'fdopen', side_effect=wrap):
            self.assertEqual(board.preview_file(self.path), expected)
        self.assertEqual(requests, [len(self.raw) + 1])
        with Image.open(BytesIO(expected[1])) as image:
            self.assertEqual(image.size, (40, 20))
            self.assertEqual(image.mode, 'RGB')
