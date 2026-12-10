"""Compare the stb-derived Paeth predictor through the real PNG stream."""
import random
import struct
import unittest
from unittest.mock import patch
import zlib

from apps.native import files_png_preview as png


def fixture(width, height, channels, kind):
    rng = random.Random(314)
    rows = []
    for y in range(height):
        if kind == 'random':
            row = rng.randbytes(width * channels)
        elif kind == 'smooth':
            row = bytes((x // channels + y // 2 + (x % channels) * 39) % 256
                        for x in range(width * channels))
        else:
            row = (bytes(range(channels)) * width if y % 3 == 0 else rng.randbytes(width * channels))
        rows.append(row)
    return rows


def make_png(rows, channels):
    width, height = len(rows[0]) // channels, len(rows)
    color = {1:0, 2:4, 3:2, 4:6}[channels]
    previous = bytes(len(rows[0]))
    raw = bytearray()
    for row in rows:
        raw.append(4)
        for i, value in enumerate(row):
            a = row[i-channels] if i >= channels else 0
            b = previous[i]
            c = previous[i-channels] if i >= channels else 0
            pa, pb, pc = abs(b-c), abs(a-c), abs(a+b-2*c)
            predictor = a if pa <= pb and pa <= pc else b if pb <= pc else c
            raw.append((value - predictor) & 255)
        previous = row
    data = zlib.compress(raw, 1)
    return (png.SIGNATURE + png._chunk(b'IHDR', struct.pack('>IIBBBBB', width, height, 8, color, 0, 0, 0))
            + b''.join(png._chunk(b'IDAT', data[i:i+8192]) for i in range(0,len(data),8192))
            + png._chunk(b'IEND', b''))


def uncompressed(rows, channels):
    width, height = len(rows[0])//channels, len(rows)
    color = {1:0, 2:4, 3:2, 4:6}[channels]
    return (png.SIGNATURE + png._chunk(b'IHDR',struct.pack('>IIBBBBB',width,height,8,color,0,0,0))
            + png._chunk(b'IDAT',zlib.compress(b''.join(b'\0'+r for r in rows))) + png._chunk(b'IEND',b''))


class PaethTests(unittest.TestCase):
    def test_boundary_and_tie_triples_in_real_stream(self):
        # Each pair of 2-pixel neighborhoods supplies (a,b,c).
        # Exercise all b and representative a,c including ties.
        for c in (0,1,63,64,127,128,191,254,255):
            for a in (0,1,63,127,128,191,254,255):
                before = bytes(v for b in range(256) for v in (c,b))
                after = bytes(v for b in range(256) for v in (a,(a+b+c)&255))
                rows = [before,after]
                self.assertEqual(png.stream_png_preview(make_png(rows,1),512),
                                 png.stream_png_preview(uncompressed(rows,1),512))

    def test_channels_and_sampling(self):
        for channels in (1,2,3,4):
            for kind in ('random','smooth','mixed'):
                rows = fixture(257,31,channels,kind)
                for sampling in ('nearest','box'):
                    self.assertEqual(png.stream_png_preview(make_png(rows,channels),128,sampling=sampling),
                                     png.stream_png_preview(uncompressed(rows,channels),128,sampling=sampling))

    def test_uniform_predecessor_preserves_pixels_without_scalar_work(self):
        rng = random.Random(443)
        for channels in (1, 2, 3, 4):
            width = 257
            rows = [bytes((1 + y * 43 + c * 29) % 256 for c in range(channels)) * width
                    for y in range(6)]
            rows.append(rng.randbytes(width * channels))
            data = make_png(rows, channels)
            expected = uncompressed(rows, channels)
            with patch.object(png, 'SLOW_FILTER_LIMIT', 0):
                for sampling in ('nearest', 'box'):
                    self.assertEqual(png.stream_png_preview(data, 128, sampling=sampling),
                                     png.stream_png_preview(expected, 128, sampling=sampling))

    def test_uniform_prefix_alone_does_not_bypass_scalar_limit(self):
        for channels in (1, 2, 3, 4):
            pixel = bytes(range(1, channels + 1))
            previous = pixel * 2 + bytes([200]) * channels
            following = bytes([33]) * (3 * channels)
            with patch.object(png, 'SLOW_FILTER_LIMIT', 0):
                with self.assertRaisesRegex(ValueError, 'filter work limit'):
                    png.stream_png_preview(make_png([previous, following], channels), 3)

    def test_work_limit_and_cancel_unchanged(self):
        rows = fixture(128,32,4,'random')
        data = make_png(rows,4)
        with patch.object(png,'SLOW_FILTER_LIMIT',128):
            with self.assertRaisesRegex(ValueError,'filter work limit'):
                png.stream_png_preview(data)
        checks = iter((False,False,True))
        with self.assertRaisesRegex(ValueError,'preview cancelled'):
            png.stream_png_preview(data,cancelled=lambda:next(checks))


if __name__ == '__main__':
    unittest.main()
