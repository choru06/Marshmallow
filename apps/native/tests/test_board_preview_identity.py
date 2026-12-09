"""Reference images must describe the selected regular-file observation."""
from io import BytesIO
import os
from pathlib import Path
import tempfile
import time
import tracemalloc
import unittest
from unittest.mock import patch
from PIL import Image
from apps.native import board_core as board


class BoardPreviewIdentityTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.path = self.root / 'reference.png'
        Image.new('RGBA', (64, 32), (200, 50, 30, 128)).save(self.path)

    def test_small_preview_does_not_allocate_maximum_file_allowance(self):
        board.preview_file(self.path)
        tracemalloc.start()
        try:
            name, raw = board.preview_file(self.path)
            peak = tracemalloc.get_traced_memory()[1]
        finally:
            tracemalloc.stop()
        self.assertEqual(name, self.path.name)
        with Image.open(BytesIO(raw)) as image:
            self.assertEqual((image.mode, image.size), ('RGB', (64, 32)))
        self.assertLess(peak, 2 * 1024 * 1024)

    def test_same_size_edit_with_restored_mtime_is_rejected(self):
        before = self.path.stat()
        real = os.open
        changed = False
        def edit(name, flags, *args, **kwargs):
            nonlocal changed
            if name == self.path and not changed:
                changed = True
                time.sleep(.02)  # Linux ctime is coarse-grained.
                raw = self.path.read_bytes()
                self.path.write_bytes(raw)
                os.utime(self.path, ns=(before.st_atime_ns, before.st_mtime_ns))
                self.assertNotEqual(self.path.stat().st_ctime_ns, before.st_ctime_ns)
            return real(name, flags, *args, **kwargs)
        with patch.object(board.os, 'open', side_effect=edit), self.assertRaises(ValueError):
            board.preview_file(self.path)
        self.assertTrue(changed)

    def test_replacement_fifo_is_not_opened_for_reading(self):
        real = os.open
        flags_seen = []
        changed = False
        def replace(name, flags, *args, **kwargs):
            nonlocal changed
            if name == self.path and not changed:
                changed = True
                self.path.rename(self.root / 'original.png')
                os.mkfifo(self.path)
            flags_seen.append(flags)
            return real(name, flags, *args, **kwargs)
        before = len(os.listdir('/proc/self/fd'))
        with patch.object(board.os, 'open', side_effect=replace), self.assertRaises(ValueError):
            board.preview_file(self.path)
        self.assertTrue(changed)
        self.assertEqual(flags_seen, [os.O_PATH | os.O_NOFOLLOW | os.O_CLOEXEC])
        self.assertEqual(len(os.listdir('/proc/self/fd')), before)

    def test_ancestor_replacement_during_decode_discards_preview(self):
        folder = self.root / 'project'
        folder.mkdir()
        path = folder / self.path.name
        self.path.rename(path)
        replacement = self.root / 'replacement'
        replacement.mkdir()
        Image.new('RGB', (64, 32), 'blue').save(replacement / path.name)
        real = Image.open
        changed = False
        def replace(*args, **kwargs):
            nonlocal changed
            if not changed:
                changed = True
                folder.rename(self.root / 'retired')
                replacement.rename(folder)
            return real(*args, **kwargs)
        before = len(os.listdir('/proc/self/fd'))
        with patch.object(board.Image, 'open', side_effect=replace), self.assertRaises(ValueError):
            board.preview_file(path)
        self.assertTrue(changed)
        self.assertEqual(len(os.listdir('/proc/self/fd')), before)
        with Image.open(path) as image:
            self.assertEqual(image.getpixel((0, 0)), (0, 0, 255))

    def test_batch_preserves_good_images_and_rejects_invalid(self):
        bad = self.root / 'broken.png'
        bad.write_bytes(b'not an image')
        expected = board.preview_file(self.path)
        self.assertEqual(board.inspect_batch([bad, self.path, self.path]), ([expected], 1))
