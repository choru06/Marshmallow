"""Exercise binary alpha through PNG validation, streaming and re-encoding."""
import random
import struct
import unittest
from unittest.mock import patch
import zlib

from apps.native import files_png_box as box, files_png_preview as png
from test_png_box_binary import make_strip, scalar


def fixture(width, height, channels, mode, seed=703):
    rows = make_strip(random.Random(seed), width, 1, height, channels, mode)
    color = 6 if channels == 4 else 4
    header = struct.pack('>IIBBBBB', width, height, 8, color, 0, 0, 0)
    compressed = zlib.compress(b''.join(b'\0' + row for row in rows), 1)
    return rows, (png.SIGNATURE + png._chunk(b'IHDR', header)
                  + png._chunk(b'sRGB', b'\0') + png._chunk(b'IDAT', compressed)
                  + png._chunk(b'IEND', b''))


def decoded_rows(data):
    offset, chunks = 8, []
    while offset < len(data):
        size, kind = struct.unpack_from('>I4s', data, offset)
        if kind == b'IDAT':
            chunks.append(data[offset + 8:offset + 8 + size])
        offset += size + 12
    return zlib.decompress(b''.join(chunks))


class BinaryAlphaStreamTests(unittest.TestCase):
    def test_stream_matches_independent_scalar(self):
        for width, height, channels, mode, edge in (
            (8192, 32, 4, 'blocks', 1024),
            (4096, 16, 2, 'binary', 1024),
            (1024, 12, 4, 'fractional', 256),
        ):
            with self.subTest(width=width, channels=channels, mode=mode):
                rows, data = fixture(width, height, channels, mode)
                ratio = width // edge
                expected = b''.join(b'\0' + scalar(rows[y:y + ratio], edge, ratio, channels)
                                    for y in range(0, height, ratio))
                result, out_w, out_h, alpha = png.stream_png_preview(data, edge, sampling='box')
                self.assertEqual((out_w, out_h, alpha), (edge, height // ratio, True))
                self.assertEqual(decoded_rows(result), expected)
                self.assertIn(png._chunk(b'sRGB', b'\0'), result)

    def test_progressive_binary_mask_uses_new_path_only_for_refinement(self):
        _, data = fixture(2048, 8, 4, 'blocks')
        published = []
        with patch.object(box, '_bin_planes', side_effect=AssertionError('weighted gather')):
            final = png.progressive_png_preview(data, 1024, publish=published.append)
        self.assertEqual(published, [png.stream_png_preview(data, 1024)])
        self.assertEqual(final, png.stream_png_preview(data, 1024, sampling='box'))


if __name__ == '__main__':
    unittest.main()
