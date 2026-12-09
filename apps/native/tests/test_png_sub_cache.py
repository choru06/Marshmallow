"""PNG Sub scanline reuse must preserve all filter dependencies."""
import random
import struct
import unittest
import zlib

from apps.native import files_png_preview as png


def fixture(rows, channels, modes, chunk_size=65536):
    width = len(rows[0]) // channels
    color = {1: 0, 2: 4, 3: 2, 4: 6}[channels]
    prev = bytes(len(rows[0]))
    filtered = bytearray()
    for row, mode in zip(rows, modes, strict=True):
        filtered.append(mode)
        for i, value in enumerate(row):
            a = row[i-channels] if i >= channels else 0
            b = prev[i]
            c = prev[i-channels] if i >= channels else 0
            if mode == 0:
                pred = 0
            elif mode == 1:
                pred = a
            elif mode == 2:
                pred = b
            elif mode == 3:
                pred = (a+b)//2
            else:
                p = a+b-c
                pred = min((a,b,c), key=lambda x: abs(p-x))
            filtered.append((value-pred)&255)
        prev = row
    data = zlib.compress(filtered, 1)
    header = struct.pack('>IIBBBBB', width, len(rows), 8, color, 0, 0, 0)
    return (png.SIGNATURE + png._chunk(b'IHDR', header)
            + b''.join(png._chunk(b'IDAT', data[i:i+chunk_size])
                       for i in range(0, len(data), chunk_size)) + png._chunk(b'IEND', b''))


def raster(data):
    offset, chunks = 8, []
    while offset < len(data):
        length, kind = struct.unpack_from('>I4s', data, offset)
        if kind == b'IDAT':
            chunks.append(data[offset+8:offset+8+length])
        offset += length+12
    return zlib.decompress(b''.join(chunks))


class SubReuseTests(unittest.TestCase):
    def test_mixed_filters_and_idat_boundaries(self):
        for channels in range(1,5):
            rng = random.Random(channels)
            a, b = (rng.randbytes(257*channels) for _ in range(2))
            zero = bytes(len(a))
            # Identical Sub residuals across other modes; Paeth with both
            # zero and nonzero predecessor; changed residuals and zero rows.
            rows = [a,a,b,a,zero,a,a,b,a,zero,zero,b,b,a]
            modes = [1,1,0,1,0,4,2,3,4,1,4,1,1,1]
            data = fixture(rows, channels, modes, 37)
            for sampling in ('nearest','box'):
                with self.subTest(channels=channels, sampling=sampling):
                    result,w,h,alpha = png.stream_png_preview(data, sampling=sampling)
                    self.assertEqual((w,h,alpha),(257,len(rows),channels in (2,4)))
                    self.assertEqual(raster(result),b''.join(b'\0'+row for row in rows))

    def test_paeth_with_nonzero_predecessor_cannot_reuse_sub_result(self):
        a = bytes((15,40,220,10,200,30))
        raw = bytes((value-(a[i-1] if i else 0))&255 for i,value in enumerate(a))
        b = bytearray()
        for i,value in enumerate(raw):
            left = b[i-1] if i else 0
            above = a[i]
            diagonal = a[i-1] if i else 0
            p = left+above-diagonal
            b.append((value+min((left,above,diagonal),key=lambda x:abs(p-x)))&255)
        self.assertNotEqual(a,bytes(b))
        rows = [a,bytes(b),a]
        result,_,_,_ = png.stream_png_preview(fixture(rows,1,[1,4,1]))
        self.assertEqual(raster(result),b''.join(b'\0'+row for row in rows))

    def test_large_repeated_rows_and_near_misses(self):
        width, channels = 8192, 4
        a = random.Random(17).randbytes(width*channels)
        b = a[:-16] + bytes((a[-16]^1,)) + a[-15:]
        rows = [a]*8+[b]*8+[a]*8
        data = fixture(rows, channels, [1]*len(rows))
        result,w,h,alpha = png.stream_png_preview(data)
        expected = b''.join(b'\0'+b''.join(row[x*4:x*4+4] for x in range(4,width,8))
                            for row in (a,b,a))
        self.assertEqual((w,h,alpha),(1024,3,True))
        self.assertEqual(raster(result),expected)

    def test_cache_is_local_and_cancelled_decode_still_raises(self):
        a,b = bytes(range(256))*8, bytes(reversed(range(256)))*8
        for row in (a,b,a):
            data = fixture([row]*8, 2, [1]*8)
            result,_,_,_ = png.stream_png_preview(data)
            self.assertEqual(raster(result),(b'\0'+row)*8)
        calls = 0
        def cancelled():
            nonlocal calls
            calls += 1
            return calls > 4
        with self.assertRaisesRegex(ValueError,'preview cancelled'):
            png.stream_png_preview(fixture([a]*64,2,[1]*64),cancelled=cancelled)

if __name__ == '__main__':
    unittest.main()
