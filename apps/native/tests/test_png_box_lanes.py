"""Exact integer-bin reduction: channel lanes, alpha and rounding."""
import random
import unittest
from unittest.mock import patch
from apps.native import files_png_box as box


def scalar(rows, bins, bin_width, channels):
    result = bytearray()
    alpha = channels in (2,4)
    for x in range(bins):
        pixels = [row[(x*bin_width+i)*channels:(x*bin_width+i+1)*channels]
                  for row in rows for i in range(bin_width)]
        count = len(pixels)
        weight = sum(p[-1] for p in pixels) if alpha else 0
        for c in range(channels):
            if alpha and c != channels-1 and weight:
                total = sum(p[c]*p[-1] for p in pixels)
                result.append((total+weight//2)//weight)
            else:
                total = sum(p[c] for p in pixels)
                result.append((total+count//2)//count)
    return bytes(result)


def strip(rng, bins, width, rows, channels, alpha=None):
    result = []
    for _ in range(rows):
        data = bytearray(rng.randbytes(bins*width*channels))
        if alpha is not None:
            data[channels-1::channels] = bytes((alpha,))*(bins*width)
        result.append(bytes(data))
    return result


class BoxLaneTests(unittest.TestCase):
    def test_rounding_all_possible_sums(self):
        # Exhaust every sum for every permitted count, including ties and
        # maximum values; the reciprocal must never cross a quotient boundary.
        for count in {w*h for w in range(1,9) for h in range(1,17)}:
            reciprocal = ((1<<24)+count-1)//count
            for total in range(255*count+1):
                rounded = total+count//2
                if (rounded*reciprocal)>>24 != rounded//count:
                    self.fail(f'count={count}, total={total}')

    def test_lane_geometry_and_uniform_alpha_match_scalar(self):
        rng = random.Random(42)
        for channels in range(1,5):
            for width in range(1,9):
                for height in range(2,17):
                    alpha = (0,127,255)[(width+height)%3] if channels in (2,4) else None
                    rows = strip(rng,256,width,height,channels,alpha)
                    sampler = box.BoxSampler(256*width,height,256,1,channels,channels in (2,4))
                    with patch.object(box,'_reduce_uniform_strip',wraps=box._reduce_uniform_strip) as fast:
                        self.assertEqual(sampler._reduce(rows),scalar(rows,256,width,channels))
                        self.assertEqual(fast.call_count,1)

    def test_mixed_alpha_uses_original_weighted_path(self):
        rng = random.Random(72)
        for channels in (2,4):
            for width,height in ((1,2),(3,5),(4,4),(8,8)):
                rows = strip(rng,256,width,height,channels)
                sampler = box.BoxSampler(256*width,height,256,1,channels,True)
                with patch.object(box,'_reduce_uniform_strip',side_effect=AssertionError('mixed alpha')):
                    self.assertEqual(sampler._reduce(rows),scalar(rows,256,width,channels))

    def test_no_cross_lane_carry_at_maximum_values(self):
        for channels in range(1,5):
            for width,height in ((8,16),(7,15),(1,2),(3,3)):
                rows = [bytes((255,0,254,1)[(i//channels)%4] if c!=channels-1 or channels not in (2,4) else 255
                              for i in range(256*width*channels) for c in (i%channels,)) for _ in range(height)]
                # Direct helper test; do not let repeated strips bypass lanes.
                self.assertEqual(box._reduce_uniform_strip(rows,256,width,channels),scalar(rows,256,width,channels))

    def test_repeated_rows_keep_uniform_lane_reduction(self):
        rng = random.Random(314)
        for channels in range(1, 5):
            for width in range(2, 9):
                for alpha in ((0, 127, 255) if channels in (2, 4) else (None,)):
                    row, = strip(rng, 256, width, 1, channels, alpha)
                    sampler = box.BoxSampler(256 * width, 8, 256, 2, channels, alpha is not None)
                    expected = scalar([row] * 4, 256, width, channels)
                    with patch.object(box, '_reduce_uniform_strip', wraps=box._reduce_uniform_strip) as fast:
                        for _ in range(2):
                            for _ in range(3):
                                self.assertIsNone(sampler.push(row))
                            self.assertEqual(sampler.push(row), expected)
                        self.assertEqual(fast.call_count, 1)
                        self.assertEqual(len(fast.call_args.args[0]), 1)


if __name__ == '__main__':
    unittest.main()
