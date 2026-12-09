import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch
from PIL import Image
from apps.native import board_core as core


class DecodeBatchTests(unittest.TestCase):
    def test_independent_decodes_overlap_but_return_in_input_order(self):
        first_started = threading.Event()
        second_started = threading.Event()
        def decode(path, **kwargs):
            if path == 'first':
                first_started.set()
                if not second_started.wait(2):
                    raise AssertionError('second decode never started')
            elif path == 'second':
                if not first_started.wait(2):
                    raise AssertionError('first decode never started')
                second_started.set()
            else:
                raise ValueError('bad-image')
            return path, b'preview'
        with patch.object(core, 'preview_file', side_effect=decode) as mock:
            self.assertEqual(core.inspect_batch(['first', 'bad', 'second', 'first']),
                             ([('first', b'preview'), ('second', b'preview')], 1))
            self.assertEqual(mock.call_count, 3)

    def test_single_item_uses_caller_and_preserves_failure_contract(self):
        caller = threading.get_ident()
        def decode(path, **kwargs):
            self.assertEqual(threading.get_ident(), caller)
            raise OSError('missing')
        with patch.object(core, 'preview_file', side_effect=decode):
            self.assertEqual(core.inspect_batch(['a','a']), ([], 1))
        for paths in ([], ['x'] * 17):
            with self.assertRaisesRegex(ValueError, 'batch-limit'):
                core.inspect_batch(paths)

    def test_real_images_match_serial_bytes_and_skips(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            paths = []
            for fmt in ('PNG','JPEG','WEBP'):
                for orientation in range(1, 9):
                    mode = 'RGB' if fmt == 'JPEG' else 'RGBA'
                    image = Image.new(mode, (769, 513))
                    image.paste((200, 40, 90) if mode == 'RGB' else (200, 40, 90, 120), (4, 8, 450, 420))
                    exif = image.getexif()
                    exif[274] = orientation
                    path = root / f'{fmt}-{orientation}.{fmt.lower()}'
                    image.save(path, format=fmt, exif=exif)
                    paths.append(path)
            broken = root / 'broken.png'
            broken.write_bytes(b'invalid')
            link = root / 'link.png'
            link.symlink_to(paths[0])
            for start in (0, 12):
                selected = paths[start:start+12] + [broken, link, paths[start]]
                serial = [core.preview_file(p) for p in paths[start:start+12]]
                self.assertEqual(core.inspect_batch(selected), (serial, 2))

    def test_pixel_budget_serializes_large_images(self):
        budget = core._DecodeBudget()
        first = threading.Event()
        second_attempted = threading.Event()
        second = threading.Event()
        release = threading.Event()
        def a():
            with budget.reserve(20_000_000):
                first.set()
                release.wait(3)
        def b():
            first.wait(3)
            second_attempted.set()
            with budget.reserve(20_000_000):
                second.set()
        t1, t2 = threading.Thread(target=a), threading.Thread(target=b)
        t1.start(); t2.start()
        try:
            self.assertTrue(second_attempted.wait(3))
            self.assertFalse(second.wait(.05))
        finally:
            release.set(); t1.join(3); t2.join(3)
        self.assertTrue(second.is_set())
        self.assertEqual(budget.used, 0)
        with self.assertRaises(RuntimeError):
            with budget.reserve(32_000_000):
                raise RuntimeError('decode failed')
        self.assertEqual(budget.used, 0)

if __name__ == '__main__':
    unittest.main()
