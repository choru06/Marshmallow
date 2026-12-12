"""Reuse only trusted, already bounded PNGs produced by the BLEND extractor."""
import base64
import gzip
import os
import random
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from PySide6.QtGui import QImage

from apps.native import files_image_preview as images
from apps.native.files_preview import file_identity, read_preview
from apps.native.files_preview_cache import PreviewCache
from test_files_blend_compressed import zstd
from test_files_blend_preview import fixture


class BlendThumbnailFastTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    def write(self, name, data):
        path = self.root / name
        path.write_bytes(data)
        return str(path), file_identity(path.stat())

    def test_small_plain_and_compressed_thumbnails_keep_exact_png(self):
        pixels = random.Random(47).randbytes(128 * 128 * 4)
        for layout in ('modern', '32', '64', 'big'):
            for label, compress in (('plain', bytes), ('gzip', gzip.compress), ('zstd', zstd)):
                with self.subTest(layout=layout, compression=label):
                    path, expected = self.write('작업.blend', compress(fixture(layout, 128, 128, pixels)))
                    original = read_preview(path, expected)
                    with patch.object(images, '_decode_raster', create=True,
                                      side_effect=AssertionError('unnecessary raster decode')):
                        result = images.load_thumbnail(path, expected)
                    self.assertEqual(result, {'kind': 'image', 'width': 128, 'height': 128,
                        'source': 'data:image/png;base64,' + base64.b64encode(original['data']).decode('ascii')})
                    self.assertLessEqual(len(result['source']), 96 * 1024)

    def test_explicit_preview_keeps_blend_metadata(self):
        path, expected = self.write('scene.blend', zstd(fixture(width=256, height=1, pixels=b'\x00' * 1024)))
        with patch.object(images, '_decode_raster', create=True,
                          side_effect=AssertionError('unnecessary raster decode')):
            result = images.load_preview(path, expected)
        self.assertEqual((result['width'], result['height']), (256, 1))
        self.assertEqual(result['blendVersion'], '5.0')
        self.assertEqual(result['blendCompression'], 'zstd')
        self.assertEqual(base64.b64decode(result['source'].split(',', 1)[1]), read_preview(path, expected)['data'])

    def test_large_blend_uses_raw_decoder_and_ordinary_raster_still_uses_png_decoder(self):
        path, expected = self.write('large.blend', fixture(width=129, height=1, pixels=b'\x00' * 516))
        original = read_preview(path, expected)
        raster_path, raster_expected = self.write('texture.png', original['data'])
        jpeg_path, jpeg_expected = self.write('texture.jpg', b'\xff\xd8\xff\x00')
        sentinel = {'kind': 'image', 'source': 'mock scaled result'}
        with patch.object(images, '_decode_blend_rgba', return_value=sentinel) as decode, \
                patch.object(images, '_decode_raster', side_effect=AssertionError('intermediate PNG')):
            self.assertIs(images.load_thumbnail(path, expected), sentinel)
            decode.assert_called_once_with(read_preview(path, expected, blend_raw_above=128), 128, cancelled=None)
        for filename, stamp in ((raster_path, raster_expected), (jpeg_path, jpeg_expected)):
            with self.subTest(path=filename), patch.object(images, '_decode_raster', create=True, return_value=sentinel) as decode:
                self.assertIs(images.load_thumbnail(filename, stamp), sentinel)
                decode.assert_called_once_with(read_preview(filename, stamp), 128, cancelled=None)

    def test_large_raw_thumbnail_keeps_orientation_alpha_and_aspect(self):
        width, height = 256, 192
        # Saved BLEND rows are bottom-first: red translucent bottom, blue
        # opaque top. Use broad constant regions to test stable interior pixels.
        pixels = bytes((255, 0, 0, 64)) * (width * (height // 2))
        pixels += bytes((0, 0, 255, 255)) * (width * (height // 2))
        for label, compress in (('plain', bytes), ('gzip', gzip.compress), ('zstd', zstd)):
            with self.subTest(compression=label):
                path, expected = self.write('large.blend', compress(fixture(width=width, height=height, pixels=pixels)))
                with patch('apps.native.files_blend_preview._compress_rows',
                           side_effect=AssertionError('full PNG encoding')):
                    result = images.load_thumbnail(path, expected)
                decoded = QImage.fromData(base64.b64decode(result['source'].split(',', 1)[1]), 'PNG')
                self.assertEqual((result['width'], result['height']), (width, height))
                self.assertEqual((decoded.width(), decoded.height()), (128, 96))
                self.assertEqual(decoded.pixelColor(64, 10).getRgb(), (0, 0, 255, 255))
                bottom = decoded.pixelColor(64, 85)
                self.assertGreaterEqual(bottom.red(), 250)
                self.assertEqual((bottom.green(), bottom.blue(), bottom.alpha()), (0, 0, 64))

    def test_raw_thumbnail_extreme_aspect_keeps_at_least_one_pixel(self):
        for width, height in ((1024, 1), (1, 1024)):
            path, expected = self.write('thin.blend', fixture(width=width, height=height,
                                        pixels=bytes((1, 2, 3, 255)) * (width * height)))
            result = images.load_thumbnail(path, expected)
            decoded = QImage.fromData(base64.b64decode(result['source'].split(',', 1)[1]), 'PNG')
            self.assertEqual((decoded.width(), decoded.height()), (128, 1) if width > height else (1, 128))

    def test_cache_hit_and_file_replacement_preserve_identity_guard(self):
        path, expected = self.write('scene.blend', gzip.compress(fixture()))
        cache = PreviewCache()
        with patch.object(images, '_decode_raster', create=True,
                          side_effect=AssertionError('unnecessary raster decode')):
            first = cache.load(path, expected, images.load_thumbnail)
            with patch.object(images, 'read_preview', side_effect=AssertionError('unexpected read')):
                self.assertEqual(cache.load(path, expected, images.load_thumbnail), first)
            replacement = self.root / 'replacement'
            replacement.write_bytes(zstd(fixture(pixels=b'\x00\xff\x00\xff\xff\xff\x00\xff')))
            os.replace(replacement, path)
            with self.assertRaises(ValueError):
                cache.load(path, expected, images.load_thumbnail)
            fresh = file_identity(os.stat(path))
            second = cache.load(path, fresh, images.load_thumbnail)
        self.assertNotEqual(first['source'], second['source'])

    def test_malformed_blend_and_non_image_never_enter_raster_decoder(self):
        for name, data in (('broken.blend', b'not a blend'), ('note.txt', b'text')):
            path, expected = self.write(name, data)
            with patch.object(images, '_decode_raster', create=True,
                              side_effect=AssertionError('unexpected raster decode')):
                with self.assertRaises(ValueError):
                    images.load_thumbnail(path, expected)
