"""Bounded internal RGBA handoff avoids encoding a large intermediate PNG."""
import ctypes
import gzip
import random
import struct
import unittest
from unittest.mock import patch

from apps.native import files_blend_preview as blend
from apps.native.files_blend_compressed import read_blend_thumbnail


def fixture(width, height, pixels):
    return (b'BLENDER17-01v0500' + struct.pack('<4siQqqii', b'TEST', 0, 0,
            len(pixels) + 8, 1, width, height) + pixels)


def zstd(raw):
    lib = ctypes.CDLL('libzstd.so.1')
    lib.ZSTD_compressBound.argtypes = [ctypes.c_size_t]
    lib.ZSTD_compressBound.restype = ctypes.c_size_t
    lib.ZSTD_compress.argtypes = [ctypes.c_void_p, ctypes.c_size_t, ctypes.c_void_p, ctypes.c_size_t, ctypes.c_int]
    lib.ZSTD_compress.restype = ctypes.c_size_t
    lib.ZSTD_isError.argtypes = [ctypes.c_size_t]
    lib.ZSTD_isError.restype = ctypes.c_uint
    dest = ctypes.create_string_buffer(lib.ZSTD_compressBound(len(raw)))
    size = lib.ZSTD_compress(dest, len(dest), raw, len(raw), 1)
    if lib.ZSTD_isError(size):
        raise ValueError('zstd fixture compression failed')
    return dest.raw[:size]


def read(raw, **kwargs):
    return read_blend_thumbnail(lambda offset, count: raw[offset:offset+count], len(raw), **kwargs)


class BlendRawTests(unittest.TestCase):
    def test_large_plain_and_compressed_keep_exact_rgba_without_encoder(self):
        width, height = 257, 193
        pixels = random.Random(17).randbytes(width * height * 4)
        plain = fixture(width, height, pixels)
        for name, encode in (('', bytes), ('gzip', gzip.compress), ('zstd', zstd)):
            with self.subTest(compression=name):
                data = encode(plain)
                with patch.object(blend, '_compress_rows', side_effect=AssertionError('intermediate PNG')):
                    result = read(data, raw_above=128)
                self.assertEqual(result['format'], 'rgba-bottom-up')
                self.assertEqual(result['data'], pixels)
                self.assertEqual((result['width'], result['height']), (width, height))
                self.assertEqual(result.get('blendCompression', ''), name)
                self.assertEqual(result['blendVersion'], '5.0')

    def test_small_and_explicit_preview_keep_exact_original_png(self):
        for width in (127, 128, 129):
            raw = fixture(width, 1, bytes((1,2,3,4))*width)
            original = read(raw)
            self.assertEqual(original['format'], 'png')
            if width <= 128:
                self.assertEqual(read(raw, raw_above=128), original)
            else:
                self.assertEqual(read(raw, raw_above=128)['format'], 'rgba-bottom-up')

    def test_invalid_dimensions_and_truncation_still_rejected(self):
        for raw in (fixture(1025, 1, b'x'*4100), fixture(129, 1, b'x'*515),
                    fixture(129, 1, b'x'*516)[:-1]):
            with self.subTest(size=len(raw)), self.assertRaises(ValueError):
                read(raw, raw_above=128)

    def test_cancel_after_raw_read_cannot_return_pixels(self):
        raw = fixture(129, 1, b'x'*516)
        done = False

        def read_at(offset, count):
            nonlocal done
            if count == 516:
                done = True
            return raw[offset:offset+count]

        def check():
            if done:
                raise ValueError('cancelled')

        with self.assertRaisesRegex(ValueError, 'cancelled'):
            read_blend_thumbnail(read_at, len(raw), raw_above=128, check_cancel=check)
