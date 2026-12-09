import random
import struct
import tracemalloc
import unittest
import zlib

from apps.native.files_preview import channel_png


def reference(pixels, width, height, mode):
    samples = pixels['rgba'.index(mode)::4]
    raw = b''.join(b'\0' + samples[i:i + width] for i in range(0, len(samples), width))

    def chunk(kind, data):
        return (struct.pack('>I', len(data)) + kind + data
                + struct.pack('>I', zlib.crc32(kind + data)))

    return (b'\x89PNG\r\n\x1a\n'
            + chunk(b'IHDR', struct.pack('>IIBBBBB', width, height, 8, 0, 0, 0, 0))
            + chunk(b'IDAT', zlib.compress(raw, 1))
            + chunk(b'IEND', b''))


class ChannelEncodingTests(unittest.TestCase):
    def test_encoded_bytes_match_reference(self):
        rng = random.Random(42)
        for width, height in ((1, 1), (7, 65), (1024, 63), (17, 129), (1024, 1024)):
            pixels = rng.randbytes(width * height * 4)
            for mode in 'rgba':
                with self.subTest(width=width, height=height, mode=mode):
                    self.assertEqual(channel_png(pixels, width, height, mode),
                                     reference(pixels, width, height, mode))

    def test_large_texture_has_bounded_transient_memory(self):
        pixels = bytes((17, 129, 43, 255)) * (1024 * 1024)
        expected = reference(pixels, 1024, 1024, 'g')
        tracemalloc.start()
        try:
            result = channel_png(pixels, 1024, 1024, 'g')
            peak = tracemalloc.get_traced_memory()[1]
        finally:
            tracemalloc.stop()
        self.assertEqual(result, expected)
        self.assertLess(peak, 1024 * 1024)

    def test_invalid_channel_and_shape_remain_rejected(self):
        for width, height, mode, pixels in ((1, 1, 'x', bytes(4)), (0, 1, 'r', b''),
                                           (1025, 1, 'r', bytes(4100)), (1, 1, 'a', b'abc')):
            with self.subTest(width=width, height=height, mode=mode), self.assertRaises(ValueError):
                channel_png(pixels, width, height, mode)


if __name__ == '__main__':
    unittest.main()
