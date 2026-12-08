"""Bound transient PNG encoding allocations and preserve the saved pixels."""
import struct
import tracemalloc
import unittest
import zlib

from apps.native.files_blend_preview import _png_chunk, extract_thumbnail
from test_files_blend_preview import fixture


class BlendEncodingTests(unittest.TestCase):
    def test_chunk_crc_without_second_full_payload_copy(self):
        data = b'x' * (4 * 1024 * 1024)
        tracemalloc.start()
        try:
            chunk = _png_chunk(b'IDAT', data)
            peak = tracemalloc.get_traced_memory()[1]
        finally:
            tracemalloc.stop()
        self.assertEqual(chunk, struct.pack('>I', len(data)) + b'IDAT' + data
                         + struct.pack('>I', zlib.crc32(b'IDAT' + data)))
        self.assertLess(peak, len(data) * 3 // 2)

    def test_large_saved_thumbnail_uses_bounded_row_buffer(self):
        width = height = 1024
        stride = width * 4
        pixels = b''.join(bytes((row % 256, 17, 129, 255)) * width
                          for row in range(height))
        data = fixture(width=width, height=height, pixels=pixels)
        expected = b''.join(b'\0' + pixels[i:i + stride]
                            for i in range(len(pixels) - stride, -1, -stride))
        tracemalloc.start()
        try:
            png = extract_thumbnail(lambda off, count: data[off:off + count], len(data))['data']
            peak = tracemalloc.get_traced_memory()[1]
        finally:
            tracemalloc.stop()
        offset = png.index(b'IDAT')
        length = struct.unpack_from('>I', png, offset - 4)[0]
        self.assertEqual(zlib.decompress(png[offset + 4:offset + 4 + length]), expected)
        self.assertLess(peak, 8 * 1024 * 1024)
