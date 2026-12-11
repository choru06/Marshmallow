"""Exact binary-alpha reduction, including hidden colors and fallback."""
import random
import unittest
from unittest.mock import patch

from apps.native import files_png_box as box


def make_strip(rng, bins, width, height, channels, mode):
    rows = []
    for y in range(height):
        row = bytearray(rng.randbytes(bins * width * channels))
        if mode == 'binary':
            alpha = bytes(255 * rng.randrange(2) for _ in range(bins * width))
        elif mode == 'blocks':
            alpha = bytes(255 if (x // (3 * width) + y // 4) % 3 == 0 else 0
                          for x in range(bins * width))
        elif mode == 'sparse':
            alpha = bytes(255 if rng.randrange(20) == 0 else 0 for _ in range(bins * width))
        else:
            alpha = rng.randbytes(bins * width)
        row[channels - 1::channels] = alpha
        rows.append(bytes(row))
    return rows


def scalar(rows, bins, width, channels):
    result = bytearray()
    for x in range(bins):
        pixels = [row[(x * width + i) * channels:(x * width + i + 1) * channels]
                  for row in rows for i in range(width)]
        count = len(pixels)
        alpha = sum(p[-1] for p in pixels)
        for c in range(channels - 1):
            if alpha:
                result.append((sum(p[c] * p[-1] for p in pixels) + alpha // 2) // alpha)
            else:
                result.append((sum(p[c] for p in pixels) + count // 2) // count)
        result.append((alpha + count // 2) // count)
    return bytes(result)


class BinaryAlphaTests(unittest.TestCase):
    def test_binary_strip_avoids_weighted_gather(self):
        rows = make_strip(random.Random(701), 256, 8, 16, 4, 'blocks')
        sampler = box.BoxSampler(2048, 16, 256, 1, 4, True)
        with patch.object(box, '_bin_planes', side_effect=AssertionError('weighted gather')):
            self.assertEqual(sampler._reduce(rows), scalar(rows, 256, 8, 4))

    def test_every_supported_lane_geometry(self):
        rng = random.Random(701)
        for channels in (2, 4):
            for width in range(1, 9):
                for height in range(2, 17):
                    for mode in ('binary', 'blocks', 'sparse', 'fractional'):
                        rows = make_strip(rng, 256, width, height, channels, mode)
                        sampler = box.BoxSampler(256 * width, height, 256, 1, channels, True)
                        with self.subTest(channels=channels, width=width, height=height, mode=mode):
                            self.assertEqual(sampler._reduce(rows), scalar(rows, 256, width, channels))

    def test_late_fractional_alpha_uses_weighted_path(self):
        rows = make_strip(random.Random(702), 512, 3, 5, 4, 'binary')
        rows[-1] = rows[-1][:-1] + bytes((127,))
        sampler = box.BoxSampler(1536, 5, 512, 1, 4, True)
        with patch.object(box, '_bin_planes', wraps=box._bin_planes) as gather:
            self.assertEqual(sampler._reduce(rows), scalar(rows, 512, 3, 4))
            self.assertEqual(gather.call_count, 1)

    def test_single_row_binary_and_fractional_fallback(self):
        rng = random.Random(315)
        for channels in (2, 4):
            for width in range(2, 9):
                for mode in ('binary', 'blocks', 'sparse', 'fractional'):
                    rows = make_strip(rng, 256, width, 1, channels, mode)
                    sampler = box.BoxSampler(256 * width, 1, 256, 1, channels, True)
                    with patch.object(box, '_reduce_binary_strip', wraps=box._reduce_binary_strip) as fast, \
                            patch.object(box, '_bin_planes', side_effect=AssertionError('single row gather')):
                        self.assertEqual(sampler.push(rows[0]), scalar(rows, 256, width, channels))
                        self.assertEqual(fast.call_count, 1)


if __name__ == '__main__':
    unittest.main()
