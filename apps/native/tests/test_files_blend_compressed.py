import ctypes
import gzip
import os
import struct
import tempfile
import tracemalloc
import unittest
from pathlib import Path
from unittest.mock import patch

from apps.native.files_blend_compressed import CHUNK, _zstd_library, read_blend_thumbnail
from apps.native.files_preview import file_identity, read_preview
from apps.native.tests.test_files_blend_preview import fixture


def zstd(data):
    lib = _zstd_library()
    lib.ZSTD_compressBound.argtypes = [ctypes.c_size_t]
    lib.ZSTD_compressBound.restype = ctypes.c_size_t
    lib.ZSTD_compress.argtypes = [ctypes.c_void_p, ctypes.c_size_t, ctypes.c_void_p, ctypes.c_size_t, ctypes.c_int]
    lib.ZSTD_compress.restype = ctypes.c_size_t
    output = ctypes.create_string_buffer(lib.ZSTD_compressBound(len(data)))
    size = lib.ZSTD_compress(output, len(output), data, len(data), 3)
    if lib.ZSTD_isError(size):
        raise RuntimeError('test compression failed')
    return output.raw[:size]


def parse(data):
    return read_blend_thumbnail(lambda off, count: data[off:off + count], len(data))


class CompressedBlendTests(unittest.TestCase):
    def test_real_gzip_zstd_and_plain_equivalent(self):
        for layout in ('modern', '32', '64', 'big'):
            data = fixture(layout)
            expected = parse(data)
            for name, compress in (('gzip', gzip.compress), ('zstd', zstd)):
                with self.subTest(layout=layout, compression=name):
                    self.assertEqual(parse(compress(data)), dict(expected, blendCompression=name))

    def test_concatenated_frames(self):
        data = fixture()
        for name, compress in (('gzip', gzip.compress), ('zstd', zstd)):
            encoded = b''.join(compress(data[i:i + 9]) for i in range(0, len(data), 9))
            self.assertEqual(parse(encoded), dict(parse(data), blendCompression=name))

    def test_reject_invalid_and_truncated_prefix(self):
        data = fixture()
        for compress in (gzip.compress, zstd):
            encoded = compress(data)
            for invalid in (encoded[:5], encoded[:len(encoded)//2], compress(data[:-1]), compress(b'not blend')):
                with self.assertRaises(ValueError):
                    parse(invalid)

    def test_large_scene_stops_reading_after_thumbnail(self):
        data = fixture() + os.urandom(CHUNK * 6)
        for compress in (gzip.compress, zstd):
            encoded = compress(data)
            calls = []
            def read_at(offset, count):
                calls.append((offset, count))
                return encoded[offset:offset + count]
            result = read_blend_thumbnail(read_at, len(encoded))
            self.assertEqual(result['width'], 1)
            self.assertLessEqual(sum(count for _, count in calls), CHUNK * 2 + 4)
            self.assertLess(sum(count for _, count in calls), len(encoded))

    def test_large_render_block_is_not_retained(self):
        size = 8 * 1024 * 1024 + 7
        base = fixture()
        data = (base[:17] + struct.pack('<4siQqq', b'REND', 0, 0, size, 1)
                + bytes(size) + base[17:])
        expected = parse(base)
        for name, compress in (('gzip', gzip.compress), ('zstd', zstd)):
            with self.subTest(compression=name):
                encoded = compress(data)
                # The encoded input and expected output are built before
                # tracing. This bounds Python allocations, not native RSS.
                tracemalloc.start()
                try:
                    result = parse(encoded)
                    peak = tracemalloc.get_traced_memory()[1]
                finally:
                    tracemalloc.stop()
                self.assertEqual(result, dict(expected, blendCompression=name))
                self.assertLess(peak, 2 * 1024 * 1024)

    def test_render_skip_and_pixels_across_chunks(self):
        size = CHUNK * 2 + 7
        base = fixture(width=256, height=128, pixels=bytes(range(256)) * 512)
        data = (base[:17] + struct.pack('<4siQqq', b'REND', 0, 0, size, 1)
                + bytes(size) + base[17:])
        expected = parse(base)
        for name, compress in (('gzip', gzip.compress), ('zstd', zstd)):
            with self.subTest(compression=name):
                self.assertEqual(parse(compress(data)), dict(expected, blendCompression=name))
                with self.assertRaises(ValueError):
                    parse(compress(data[:size]))

    def test_compressed_and_decoded_budgets(self):
        data = fixture()
        for compress in (gzip.compress, zstd):
            encoded = compress(data)
            with patch('apps.native.files_blend_compressed.MAX_COMPRESSED', 8):
                with self.assertRaises(ValueError):
                    parse(encoded)
            with patch('apps.native.files_blend_compressed.MAX_PREFIX', 24):
                with self.assertRaises(ValueError):
                    parse(encoded)

    def test_zstd_window_limit_and_missing_library(self):
        # Non-single-segment frame with 128 MiB advertised window, then a
        # final empty raw block. The decoder must reject before allocation.
        oversized = b'\x28\xb5\x2f\xfd\x00\x88\x01\x00\x00'
        with self.assertRaisesRegex(ValueError, 'oversized zstd frame'):
            parse(oversized)
        data = zstd(fixture())
        with patch('apps.native.files_blend_compressed.ctypes.CDLL', side_effect=OSError('missing')):
            with self.assertRaisesRegex(ValueError, 'decoder unavailable'):
                parse(data)

    def test_actual_files_and_stale_identity(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / '작업.blend'
            for compress in (gzip.compress, zstd):
                path.write_bytes(compress(fixture()))
                expected = file_identity(path.stat())
                self.assertEqual(read_preview(str(path), expected)['width'], 1)
                path.write_bytes(b'changed')
                with self.assertRaises(ValueError):
                    read_preview(str(path), expected)

    def test_step_limit(self):
        encoded = b''.join(gzip.compress(bytes([b])) for b in fixture())
        with patch('apps.native.files_blend_compressed.MAX_STEPS', 3):
            with self.assertRaisesRegex(ValueError, 'step limit'):
                parse(encoded)
