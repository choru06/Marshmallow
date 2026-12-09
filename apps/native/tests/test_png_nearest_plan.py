"""Exact pixel-center sampling without per-pixel slice allocation."""
import random
import struct
import unittest
from unittest.mock import patch
import zlib

from apps.native import files_png_preview as core


def reference(row, width, out_w, bpp):
    return b''.join(row[x:x+bpp] for x in
                    (((2*i+1)*width//(2*out_w))*bpp for i in range(out_w)))


def png(width, height, color, rows):
    return (core.SIGNATURE + core._chunk(b'IHDR', struct.pack('>IIBBBBB', width, height, 8, color, 0, 0, 0))
            + core._chunk(b'gAMA', struct.pack('>I', 45455))
            + core._chunk(b'IDAT', zlib.compress(b''.join(b'\0'+row for row in rows)))
            + core._chunk(b'IEND', b''))


class NearestPlanTests(unittest.TestCase):
    def test_identity_reuses_exact_immutable_row(self):
        for bpp in range(1, 5):
            row = bytes(range(17*bpp))
            plan = core._nearest_row_sampler(17, 17, bpp)
            self.assertIs(plan(row), row)

    def test_all_small_geometries_and_random_large_geometries(self):
        rng = random.Random(821)
        pairs = [(w, o) for w in range(1, 65) for o in range(1, w+1)]
        pairs += [(8192, 1024), (4096, 1024), (3840, 1024), (3000, 1024), (8191, 1023)]
        pairs += [(w, rng.randint(1, min(w, 1024))) for w in
                  (rng.randint(1, 8192) for _ in range(256))]
        for width, out_w in pairs:
            for bpp in range(1, 5):
                row = rng.randbytes(width*bpp)
                self.assertEqual(core._nearest_row_sampler(width, out_w, bpp)(row),
                                 reference(row, width, out_w, bpp))

    def test_all_filters_and_split_idat_preserve_pixels(self):
        rng = random.Random(823)
        for color, bpp in core.CHANNELS.items():
            width, height, edge = 73, 10, 32
            rows = [rng.randbytes(width*bpp) for _ in range(height)]
            previous = bytes(width*bpp)
            filtered = []
            for y, row in enumerate(rows):
                mode = y % 5
                residual = bytearray(len(row))
                for i, value in enumerate(row):
                    a = row[i-bpp] if i >= bpp else 0
                    b = previous[i]
                    c = previous[i-bpp] if i >= bpp else 0
                    p = a+b-c
                    paeth = min((a,b,c), key=lambda v: abs(p-v))
                    prediction = (0,a,b,(a+b)//2,paeth)[mode]
                    residual[i] = (value-prediction)&255
                filtered.append(bytes((mode,))+residual)
                previous = row
            compressed = zlib.compress(b''.join(filtered))
            data = (core.SIGNATURE + core._chunk(b'IHDR', struct.pack('>IIBBBBB', width, height, 8, color, 0, 0, 0))
                    + b''.join(core._chunk(b'IDAT', compressed[i:i+7]) for i in range(0,len(compressed),7))
                    + core._chunk(b'IEND', b''))
            actual, w, h, alpha = core.stream_png_preview(data, edge)
            self.assertEqual((w,h,alpha),(32,4,color in (4,6)))
            length, kind = struct.unpack_from('>I4s', actual, 33)
            self.assertEqual(kind,b'IDAT')
            expected = b''.join(b'\0'+reference(rows[(2*y+1)*height//(2*h)],width,w,bpp) for y in range(h))
            self.assertEqual(zlib.decompress(actual[41:41+length]),expected)
            with self.assertRaisesRegex(ValueError,'preview cancelled'):
                core.stream_png_preview(data,edge,cancelled=lambda:True)

    def test_png_bytes_metadata_and_progressive_box_path(self):
        rng = random.Random(822)
        for width, height, edge in [(16, 9, 16), (32, 16, 8), (17, 11, 8), (1, 15, 8), (31, 1, 1)]:
            for color, bpp in core.CHANNELS.items():
                rows = [rng.randbytes(width*bpp) for _ in range(height)]
                data = png(width, height, color, rows)
                actual = core.stream_png_preview(data, edge)
                with patch.object(core, '_nearest_row_sampler', side_effect=lambda w,o,c: lambda r: reference(r,w,o,c)):
                    self.assertEqual(core.stream_png_preview(data, edge), actual)
                published = []
                final = core.progressive_png_preview(data, edge, publish=published.append)
                self.assertEqual(published, [actual])
                with patch.object(core, '_nearest_row_sampler', side_effect=AssertionError('box must not build nearest plan')):
                    self.assertEqual(core.stream_png_preview(data, edge, sampling='box'), final)
                with self.assertRaises(ValueError):
                    core.stream_png_preview(data[:-1], edge)


if __name__ == '__main__':
    unittest.main()
