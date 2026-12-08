import os
import tempfile
import unittest
from pathlib import Path

from apps.native.files_preview import TEXT_LIMIT, IMAGE_LIMIT, file_identity, preview_kind, read_preview


class PreviewTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name)

    def read(self, name, data):
        path = self.path / name
        path.write_bytes(data)
        return read_preview(str(path), file_identity(path.stat()))

    def test_text_bom_and_literal_markup(self):
        result = self.read('한글.MD', '\ufeff<script>한글 😀</script>\n'.encode())
        self.assertEqual(result, {'kind': 'text', 'text': '<script>한글 😀</script>\n', 'truncated': False})

    def test_truncated_utf8_boundary(self):
        result = self.read('long.txt', b'a' * (TEXT_LIMIT - 1) + '😀'.encode())
        self.assertTrue(result['truncated'])
        self.assertEqual(result['text'], 'a' * (TEXT_LIMIT - 1))

    def test_binary_and_bad_utf8_rejected(self):
        for data in (b'abc\0def', b'\xff', b'\xf0\x9f'):
            with self.assertRaises(ValueError):
                self.read('binary.txt', data)

    def test_changed_file_symlink_fifo_rejected(self):
        path = self.path / 'file.txt'
        path.write_text('original')
        expected = file_identity(path.stat())
        path.write_text('changed')
        with self.assertRaises(ValueError):
            read_preview(str(path), expected)
        path.unlink()
        target = self.path / 'other.txt'
        target.write_text('secret')
        path.symlink_to(target)
        with self.assertRaises(ValueError):
            read_preview(str(path), file_identity(path.lstat()))
        path.unlink()
        os.mkfifo(path)
        with self.assertRaises(ValueError):
            read_preview(str(path), file_identity(path.lstat()))

    def test_image_magic_and_limit(self):
        for name, data, fmt in (('x.PNG', b'\x89PNG\r\n\x1a\n', 'png'),
                                ('x.jpeg', b'\xff\xd8\xff', 'jpeg')):
            self.assertEqual(self.read(name, data), {'kind': 'image', 'format': fmt, 'data': data})
        with self.assertRaises(ValueError):
            self.read('fake.png', b'<svg/>')
        path = self.path / 'big.jpg'
        with path.open('wb') as file:
            file.truncate(IMAGE_LIMIT + 1)
        with self.assertRaises(ValueError):
            read_preview(str(path), file_identity(path.stat()))
        self.assertEqual(preview_kind('x.svg'), '')
        self.assertEqual(preview_kind('x.blend'), '')

    def test_channel_png_exact_samples_and_odd_width(self):
        import struct
        import zlib
        from apps.native.files_preview import channel_png
        pixels = bytes((1, 2, 3, 0, 255, 128, 64, 255, 30, 40, 50, 60,
                        7, 8, 9, 10, 11, 12, 13, 14, 15, 16, 17, 18))
        for index, channel in enumerate(("r", "g", "b", "a")):
            png = channel_png(pixels, 3, 2, channel)
            self.assertEqual(png[:8], b'\x89PNG\r\n\x1a\n')
            offset, payload = 8, b''
            while offset < len(png):
                length, kind = struct.unpack_from(">I4s", png, offset)
                data = png[offset + 8:offset + 8 + length]
                crc, = struct.unpack_from(">I", png, offset + 8 + length)
                self.assertEqual(crc, zlib.crc32(kind + data))
                if kind == b'IHDR':
                    self.assertEqual(struct.unpack(">IIBBBBB", data), (3, 2, 8, 0, 0, 0, 0))
                elif kind == b'IDAT':
                    payload += data
                offset += length + 12
            samples = pixels[index::4]
            self.assertEqual(zlib.decompress(payload), b'\0' + samples[:3] + b'\0' + samples[3:])

    def test_channel_png_rejects_invalid_requests(self):
        from apps.native.files_preview import channel_png
        for pixels, width, height, mode in ((b'', 0, 1, 'r'), (b'', 1025, 1, 'a'),
                                            (b'abc', 1, 1, 'r'), (b'abcd', 1, 1, 'x')):
            with self.assertRaises(ValueError):
                channel_png(pixels, width, height, mode)

    def test_image_info_distinguishes_original_and_decoded_geometry(self):
        from apps.native.files_preview import image_preview_info
        info = image_preview_info(2048, 1024, 1024, 512, 1250000, 'png', True)
        self.assertEqual(info, {'format': 'PNG', 'fileBytes': 1250000,
                                'fileSizeLabel': '1.25 MB', 'aspectRatio': '2:1',
                                'previewWidth': 1024, 'previewHeight': 512,
                                'previewHasAlpha': True, 'powerOfTwo': True})
        # EXIF rotation can swap the actual decoded dimensions.
        info = image_preview_info(600, 400, 400, 600, 999, 'jpeg', False)
        self.assertEqual(info['aspectRatio'], '3:2')
        self.assertEqual((info['previewWidth'], info['previewHeight']), (400, 600))
        self.assertEqual(info['fileSizeLabel'], '999 B')
        self.assertEqual(info['format'], 'JPEG')
        self.assertFalse(info['powerOfTwo'])
        self.assertFalse(info['previewHasAlpha'])

    def test_image_info_size_units_and_ratio_edges(self):
        from apps.native.files_preview import image_preview_info
        for size, label in ((1000, '1 KB'), (1500, '1.5 KB'),
                            (999999, '1 MB'), (1000000, '1 MB'),
                            (16777216, '16.78 MB')):
            with self.subTest(size=size):
                info = image_preview_info(1023, 511, 1023, 511, size, 'png', False)
                self.assertEqual(info['fileSizeLabel'], label)
                self.assertEqual(info['fileBytes'], size)
                self.assertEqual(info['aspectRatio'], '1023:511')
                self.assertFalse(info['powerOfTwo'])
        info = image_preview_info(1, 1, 1, 1, 70, 'png', True)
        self.assertEqual(info['aspectRatio'], '1:1')
        self.assertTrue(info['powerOfTwo'])

    def test_image_info_rejects_invalid_metadata(self):
        from apps.native.files_preview import image_preview_info
        for args in ((0, 1, 1, 1, 70, 'png', True),
                     (1, 1, 1025, 1, 70, 'png', True),
                     (1, 1, 1, 1, 0, 'png', True),
                     (1, 1, 1, 1, IMAGE_LIMIT + 1, 'png', True),
                     (1, 1, 1, 1, 70, 'svg', True),
                     (1, 1, 1, 1, 70, 'png', 1)):
            with self.subTest(args=args), self.assertRaises(ValueError):
                image_preview_info(*args)

    def test_high_resolution_policy(self):
        from apps.native.files_preview import preview_dimensions_allowed
        for width, height, fmt, scaled, single, allowed in (
                (4096, 4096, 'png', False, False, True),
                (4097, 4096, 'png', True, True, False),
                (8192, 8192, 'png', True, True, False),
                (8192, 8192, 'jpeg', True, True, True),
                (8192, 8192, 'jpeg', False, True, False),
                (8192, 8192, 'jpeg', True, False, False),
                (8193, 8192, 'jpeg', True, True, False),
                (8193, 2048, 'jpeg', True, True, False),
                (4096, 4096, 'jpeg', False, False, True),
                (0, 8192, 'jpeg', True, True, False),
                (8192, 8192, 'svg', True, True, False)):
            with self.subTest(width=width, height=height, fmt=fmt, scaled=scaled, single=single):
                self.assertEqual(preview_dimensions_allowed(width, height, fmt, scaled, single), allowed)
        from apps.native.files_preview import image_preview_info
        self.assertEqual(image_preview_info(8192, 8192, 1024, 1024, 100, 'jpeg', False)['aspectRatio'], '1:1')
        with self.assertRaises(ValueError):
            image_preview_info(8192, 8192, 1024, 1024, 100, 'png', True)

    def test_large_jpeg_gate_requires_single_baseline_scan(self):
        import struct
        from apps.native.files_preview import jpeg_single_scan_dimensions

        def segment(marker, payload):
            return bytes((255, marker)) + struct.pack('>H', len(payload) + 2) + payload

        frame = bytes((8,)) + struct.pack('>HHB', 8192, 8192, 3) + bytes((1, 0x22, 0, 2, 0x11, 1, 3, 0x11, 1))
        scan = bytes((3, 1, 0, 2, 0x11, 3, 0x11, 0, 63, 0))
        start = b'\xff\xd8' + segment(0xe1, b'\xff\xc2')
        header = start + segment(0xc0, frame) + segment(0xda, scan)
        entropy = b'abc\xff\x00def\xff\xd0ghi\xff\xd9'
        self.assertEqual(jpeg_single_scan_dimensions(header + entropy), (8192, 8192))
        for invalid in (start + segment(0xc2, frame) + segment(0xda, scan) + entropy,
                        start + segment(0xc0, frame) + segment(0xda, bytes((1, 1, 0, 0, 63, 0))) + entropy,
                        header + b'abc\xff\xda' + entropy,
                        header + entropy[:-2], header + entropy + b'extra',
                        b'\xff\xd8\xff\xe1\x00\x01',
                        start + segment(0xc0, frame[:-1]) + segment(0xda, scan) + entropy,
                        start + segment(0xc0, frame) + segment(0xc0, frame) + segment(0xda, scan) + entropy):
            self.assertIsNone(jpeg_single_scan_dimensions(invalid))

    def test_stream_png_filters_and_chunk_boundaries(self):
        import struct
        import zlib
        from apps.native.files_png_preview import stream_png_preview

        def chunk(kind, payload):
            return (struct.pack('>I', len(payload)) + kind + payload
                    + struct.pack('>I', zlib.crc32(kind + payload)))

        def paeth(a, b, c):
            p = a + b - c
            return min((a, b, c), key=lambda v: abs(p - v))

        for color_type, channels in ((0, 1), (2, 3), (4, 2), (6, 4)):
            width, height = 7, 5
            rows = [bytes((i * 47 + y * 71) % 256 for i in range(width * channels))
                    for y in range(height)]
            previous = bytes(width * channels)
            filtered = []
            for mode, row in enumerate(rows):
                residual = bytearray(len(row))
                for i, value in enumerate(row):
                    a = row[i - channels] if i >= channels else 0
                    b = previous[i]
                    c = previous[i - channels] if i >= channels else 0
                    predictor = (0, a, b, (a + b) // 2, paeth(a, b, c))[mode]
                    residual[i] = (value - predictor) & 255
                filtered.append(bytes((mode,)) + residual)
                previous = row
            data = zlib.compress(b''.join(filtered))
            png = (b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('>IIBBBBB', width, height, 8, color_type, 0, 0, 0))
                   + b''.join(chunk(b'IDAT', data[i:i + 3]) for i in range(0, len(data), 3))
                   + chunk(b'IEND', b''))
            for edge, expected_w, expected_h, xs, ys in ((3, 3, 2, (1, 3, 5), (1, 3)),
                                                        (7, 7, 5, range(7), range(5))):
                out, w, h, alpha = stream_png_preview(png, max_edge=edge)
                self.assertEqual((w, h, alpha), (expected_w, expected_h, color_type in (4, 6)))
                pos, payload = 8, b''
                while pos < len(out):
                    length, kind = struct.unpack_from('>I4s', out, pos)
                    if kind == b'IDAT':
                        payload += out[pos + 8:pos + 8 + length]
                    pos += length + 12
                expected = b''.join(b'\0' + b''.join(rows[y][x * channels:(x + 1) * channels]
                                                     for x in xs) for y in ys)
                self.assertEqual(zlib.decompress(payload), expected)

    def test_stream_png_rejects_corruption_and_unsupported_layouts(self):
        import struct
        import zlib
        from apps.native.files_png_preview import stream_png_preview

        def chunk(kind, payload):
            return (struct.pack('>I', len(payload)) + kind + payload
                    + struct.pack('>I', zlib.crc32(kind + payload)))

        def png(raw, *, width=3, height=2, depth=8, color=0, interlace=0, extra=b'', compressed=None):
            return (b'\x89PNG\r\n\x1a\n'
                    + chunk(b'IHDR', struct.pack('>IIBBBBB', width, height, depth, color, 0, 0, interlace))
                    + extra + chunk(b'IDAT', zlib.compress(raw) if compressed is None else compressed)
                    + chunk(b'IEND', b''))

        valid = b'\0abc\0def'
        good = png(valid)
        self.assertEqual(stream_png_preview(good, max_edge=2)[1:3], (2, 1))
        for bad in (good[:-1], good + b'x', good[:-1] + bytes((good[-1] ^ 1,)),
                    png(valid, width=8193), png(valid, depth=16), png(valid, color=3),
                    png(valid, interlace=1), png(valid, extra=chunk(b'tRNS', b'\0\0')),
                    png(valid, extra=chunk(b'iCCP', b'x')), png(valid, extra=chunk(b'acTL', b'12345678')),
                    png(valid, extra=chunk(b'ABCD', b'')), png(valid[:-1]), png(valid + b'x'),
                    png(b'\x05abc\0def'), png(valid, compressed=zlib.compress(valid) + b'x'),
                    png(valid, compressed=zlib.compress(valid)[:-1])):
            with self.subTest(bad=bad[:40]), self.assertRaises(ValueError):
                stream_png_preview(bad, max_edge=2)

    def test_streamed_png_metadata_requires_explicit_path(self):
        from apps.native.files_preview import image_preview_info
        info = image_preview_info(8192, 8192, 1024, 1024, 100, 'png', True, streamed_png=True)
        self.assertEqual(info['aspectRatio'], '1:1')
        self.assertTrue(info['powerOfTwo'])
        with self.assertRaises(ValueError):
            image_preview_info(8193, 8192, 1024, 1024, 100, 'png', True, streamed_png=True)

    def test_stream_png_8k_rgba_and_work_budget(self):
        import struct
        import zlib
        from unittest.mock import patch
        from apps.native.files_png_preview import stream_png_preview

        def chunk(kind, payload):
            return (struct.pack('>I', len(payload)) + kind + payload
                    + struct.pack('>I', zlib.crc32(kind + payload)))

        width = height = 8192
        row = b'\0' + bytes((32, 96, 192, 128)) * width
        encoder = zlib.compressobj(1)
        data = bytearray()
        for _ in range(height):
            data.extend(encoder.compress(row))
        data.extend(encoder.flush())
        gamma = chunk(b'gAMA', struct.pack('>I', 45455))
        png = (b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('>IIBBBBB', width, height, 8, 6, 0, 0, 0))
               + gamma + chunk(b'IDAT', data) + chunk(b'IEND', b''))
        out, w, h, alpha = stream_png_preview(png)
        self.assertEqual((w, h, alpha), (1024, 1024, True))
        averaged, bw, bh, ba = stream_png_preview(png, sampling='box')
        self.assertEqual((bw, bh, ba), (w, h, alpha))
        self.assertEqual(averaged, out)
        self.assertIn(gamma, out)
        pos = 8 + 25 + len(gamma)
        length, kind = struct.unpack_from('>I4s', out, pos)
        self.assertEqual(kind, b'IDAT')
        decoded = zlib.decompress(out[pos + 8:pos + 8 + length])
        self.assertEqual(decoded, (b'\0' + bytes((32, 96, 192, 128)) * 1024) * 1024)
        slow = (b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('>IIBBBBB', 3, 2, 8, 0, 0, 0, 0))
                + chunk(b'IDAT', zlib.compress(b'\0abc\x03def')) + chunk(b'IEND', b''))
        with patch('apps.native.files_png_preview.SLOW_FILTER_LIMIT', 2):
            with self.assertRaisesRegex(ValueError, 'filter work limit'):
                stream_png_preview(slow)

    def test_stream_png_box_sampling_checker_and_alpha(self):
        import struct
        import zlib
        from apps.native.files_png_preview import stream_png_preview

        def chunk(kind, payload):
            return (struct.pack('>I', len(payload)) + kind + payload
                    + struct.pack('>I', zlib.crc32(kind + payload)))

        def sample(width, height, color, rows, edge, sampling):
            png = (b'\x89PNG\r\n\x1a\n'
                   + chunk(b'IHDR', struct.pack('>IIBBBBB', width, height, 8, color, 0, 0, 0))
                   + chunk(b'IDAT', zlib.compress(b''.join(b'\0' + row for row in rows)))
                   + chunk(b'IEND', b''))
            out, w, h, alpha = stream_png_preview(png, max_edge=edge, sampling=sampling)
            length, kind = struct.unpack_from('>I4s', out, 33)
            self.assertEqual(kind, b'IDAT')
            return zlib.decompress(out[41:41 + length]), w, h, alpha

        checker = [bytes(255 * ((x + y) % 2) for x in range(8)) for y in range(8)]
        self.assertEqual(sample(8, 8, 0, checker, 1, 'nearest'), (b'\0\0', 1, 1, False))
        self.assertEqual(sample(8, 8, 0, checker, 1, 'box'), (b'\0\x80', 1, 1, False))
        rgba = [bytes((255, 0, 0, 255, 0, 0, 255, 0))] * 2
        self.assertEqual(sample(2, 2, 6, rgba, 1, 'box'),
                         (bytes((0, 255, 0, 0, 128)), 1, 1, True))
        hidden = [bytes((255, 0, 0, 0, 0, 0, 255, 0))] * 2
        self.assertEqual(sample(2, 2, 6, hidden, 1, 'box'),
                         (bytes((0, 128, 0, 128, 0)), 1, 1, True))
        # Noninteger bins cover every source pixel without double counting.
        self.assertEqual(sample(5, 3, 0, [bytes((0, 10, 20, 30, 40))] * 3, 3, 'box'),
                         (bytes((0, 0, 15, 35, 0, 0, 15, 35)), 3, 2, False))
        with self.assertRaises(ValueError):
            sample(8, 8, 0, checker, 1, 'invalid')

    def test_box_sampler_matches_scalar_reference(self):
        import random
        from apps.native.files_png_box import BoxSampler
        rng = random.Random(123)
        for channels in range(1, 5):
            for w, h, ow, oh in ((7, 5, 3, 2), (8, 8, 1, 1), (9, 11, 4, 5),
                                 (3, 3, 3, 3), (1, 13, 1, 1)):
                rows = [rng.getrandbits(w * channels * 8).to_bytes(w * channels, 'little')
                        for _ in range(h)]
                alpha = channels in (2, 4)
                expected = []
                for y in range(oh):
                    out = []
                    for x in range(ow):
                        pixels = [rows[j][i * channels:(i + 1) * channels]
                                  for j in range(y * h // oh, (y + 1) * h // oh)
                                  for i in range(x * w // ow, (x + 1) * w // ow)]
                        n = len(pixels)
                        a = sum(p[-1] for p in pixels) if alpha else 0
                        for k in range(channels):
                            if alpha and k == channels - 1:
                                s, d = a, n
                            elif alpha and a:
                                s, d = sum(p[k] * p[-1] for p in pixels), a
                            else:
                                s, d = sum(p[k] for p in pixels), n
                            out.append((s + d // 2) // d)
                    expected.append(bytes(out))
                sampler = BoxSampler(w, h, ow, oh, channels, alpha)
                actual = [out for row in rows if (out := sampler.push(row)) is not None]
                self.assertEqual(actual, expected)
        with self.assertRaisesRegex(ValueError, 'strip limit'):
            BoxSampler(1, 8192, 1, 1, 1, False)

    def test_box_sampler_reuses_recent_strips_with_bounded_cache(self):
        from unittest.mock import patch
        from apps.native.files_png_box import BoxSampler, STRIP_CACHE_LIMIT
        sampler = BoxSampler(2, 20, 1, 10, 1, False)
        with patch.object(sampler, '_reduce', wraps=sampler._reduce) as reduce:
            for value in (1, 2, 3, 4, 1, 5, 1, 2, 3, 4):
                row = bytes((value, value))
                self.assertIsNone(sampler.push(row))
                self.assertEqual(sampler.push(row), bytes((value,)))
                self.assertLessEqual(len(sampler.cache), STRIP_CACHE_LIMIT)
            self.assertEqual(reduce.call_count, 8)

    def test_progressive_png_publishes_validated_nearest_before_box(self):
        import struct
        import zlib
        from threading import Event
        from apps.native.files_png_preview import progressive_png_preview

        def chunk(kind, payload):
            return (struct.pack('>I', len(payload)) + kind + payload
                    + struct.pack('>I', zlib.crc32(kind + payload)))

        width = height = 8
        rows = [b'\0' + bytes(255 * ((x + y) % 2) for x in range(width))
                for y in range(height)]
        png = (b'\x89PNG\r\n\x1a\n'
               + chunk(b'IHDR', struct.pack('>IIBBBBB', width, height, 8, 0, 0, 0, 0))
               + chunk(b'IDAT', zlib.compress(b''.join(rows))) + chunk(b'IEND', b''))
        published = []
        final = progressive_png_preview(png, max_edge=1, publish=published.append)
        self.assertEqual(len(published), 1)
        self.assertEqual(published[0][1:], final[1:])
        for result, sample in ((published[0], 0), (final, 128)):
            length, kind = struct.unpack_from('>I4s', result[0], 33)
            self.assertEqual(kind, b'IDAT')
            self.assertEqual(zlib.decompress(result[0][41:41 + length]), bytes((0, sample)))

        cancelled = Event()
        def stop_after_fast(result):
            published.append(result)
            cancelled.set()
        with self.assertRaisesRegex(ValueError, 'preview cancelled'):
            progressive_png_preview(png, max_edge=1, publish=stop_after_fast,
                                    cancelled=cancelled.is_set)
        with self.assertRaisesRegex(ValueError, 'preview cancelled'):
            progressive_png_preview(png, max_edge=1, cancelled=cancelled.is_set)
        published.clear()
        with self.assertRaises(ValueError):
            progressive_png_preview(png[:-1], max_edge=1, publish=published.append)
        self.assertEqual(published, [])

    def test_png_stream_cancels_during_scanline_decode(self):
        import struct
        import zlib
        from apps.native.files_png_preview import stream_png_preview

        def chunk(kind, payload):
            return (struct.pack('>I', len(payload)) + kind + payload
                    + struct.pack('>I', zlib.crc32(kind + payload)))

        png = (b'\x89PNG\r\n\x1a\n'
               + chunk(b'IHDR', struct.pack('>IIBBBBB', 1024, 256, 8, 0, 0, 0, 0))
               + chunk(b'IDAT', zlib.compress((b'\0' + b'x' * 1024) * 256))
               + chunk(b'IEND', b''))
        for sampling in ('nearest', 'box'):
            checks = iter((False, False, True))
            with self.assertRaisesRegex(ValueError, 'preview cancelled'):
                stream_png_preview(png, sampling=sampling, cancelled=lambda: next(checks))

    def test_weighted_sum_integer_and_fallback(self):
        import math
        import random
        from apps.native import files_png_box as box
        rng = random.Random(713)
        for length in (0, 1, 3, 64, 129, 8192):
            for samples, alphas in ((bytes([255]) * length, bytes([255]) * length),
                                    (rng.getrandbits(length * 8).to_bytes(length, 'little'),
                                     rng.getrandbits(length * 8).to_bytes(length, 'little'))):
                expected = sum(x * a for x, a in zip(samples, alphas))
                self.assertEqual(box._weighted_sum_fallback(samples, alphas), expected)
                self.assertEqual(box._weighted_sum(samples, alphas), expected)
                self.assertIs(type(box._weighted_sum(samples, alphas)), int)
        self.assertIs(box._weighted_sum, getattr(math, 'sumprod', box._weighted_sum_fallback))

    def test_full_strip_matches_weighted_sum_fallback(self):
        import random
        from unittest.mock import patch
        from apps.native import files_png_box as box
        rng = random.Random(351)
        for channels in (2, 4):
            for w, h, ow, oh in ((64, 16, 8, 2), (65, 15, 8, 3), (9, 3, 4, 2)):
                rows = tuple(rng.getrandbits(w * channels * 8).to_bytes(w * channels, 'little')
                             for _ in range(h))

                def reduce():
                    sampler = box.BoxSampler(w, h, ow, oh, channels, True)
                    return [out for row in rows if (out := sampler.push(row)) is not None]

                expected = reduce()
                with patch.object(box, '_weighted_sum', box._weighted_sum_fallback):
                    self.assertEqual(reduce(), expected)

    def test_box_reuses_exact_horizontal_tiles(self):
        import random
        from unittest.mock import patch
        from apps.native import files_png_box as box
        rng = random.Random(713)
        rows = [rng.randbytes(8 * 4) * 8 for _ in range(4)]
        sampler = box.BoxSampler(64, 4, 16, 1, 4, True)
        with patch.object(box, '_weighted_sum', wraps=box._weighted_sum) as weighted:
            out = sampler._reduce(rows)
            self.assertEqual(weighted.call_count, 6)
        self.assertEqual(out, out[:8] * 8)

    def test_box_horizontal_tiles_match_scalar(self):
        import random
        from apps.native import files_png_box as box
        rng = random.Random(812)
        for channels in (1, 2, 3, 4):
            for width, out_width in ((64, 16), (65, 16), (64, 15), (96, 24), (128, 32), (256, 128)):
                for mismatch in (False, True):
                    alpha = channels in (2, 4)
                    rows = [(rng.randbytes(8 * channels) * ((width + 7) // 8))[:width * channels]
                            for _ in range(4)]
                    if mismatch:
                        row = rows[-1]
                        rows[-1] = row[:-1] + bytes((row[-1] ^ 255,))
                    expected = bytearray()
                    for x in range(out_width):
                        pixels = [row[i * channels:(i + 1) * channels] for row in rows
                                  for i in range(x * width // out_width, (x + 1) * width // out_width)]
                        n = len(pixels)
                        a = sum(p[-1] for p in pixels) if alpha else 0
                        for c in range(channels):
                            if alpha and c == channels - 1:
                                total, divisor = a, n
                            elif alpha and a:
                                total, divisor = sum(p[c] * p[-1] for p in pixels), a
                            else:
                                total, divisor = sum(p[c] for p in pixels), n
                            expected.append((total + divisor // 2) // divisor)
                    sampler = box.BoxSampler(width, 4, out_width, 1, channels, alpha)
                    with self.subTest(channels=channels, width=width, out_width=out_width, mismatch=mismatch):
                        self.assertEqual(sampler._reduce(rows), expected)

    def test_box_planar_bins_match_scalar_and_fallback(self):
        import random
        from unittest.mock import patch
        from apps.native import files_png_box as box
        rng = random.Random(829)
        for channels in (1, 2, 3, 4):
            alpha = channels in (2, 4)
            for width, out_width, height, accelerated in ((512, 256, 2, True),
                    (1024, 256, 4, True), (2048, 256, 8, True),
                    (2051, 256, 8, False), (4096, 256, 16, False),
                    (512, 128, 4, False), (1024, 256, 1, False)):
                for opacity in ('mixed', 'opaque', 'transparent') if alpha else ('opaque',):
                    rows = [rng.randbytes(width * channels) for _ in range(height)]
                    if alpha and opacity != 'mixed':
                        value = 255 if opacity == 'opaque' else 0
                        for i, row in enumerate(rows):
                            changed = bytearray(row)
                            changed[channels - 1::channels] = bytes([value]) * width
                            rows[i] = bytes(changed)
                    expected = bytearray()
                    for x in range(out_width):
                        pixels = [row[i * channels:(i + 1) * channels] for row in rows
                                  for i in range(x * width // out_width, (x + 1) * width // out_width)]
                        n = len(pixels)
                        a = sum(p[-1] for p in pixels) if alpha else 0
                        for c in range(channels):
                            if alpha and c == channels - 1:
                                total, divisor = a, n
                            elif alpha and a:
                                total, divisor = sum(p[c] * p[-1] for p in pixels), a
                            else:
                                total, divisor = sum(p[c] for p in pixels), n
                            expected.append((total + divisor // 2) // divisor)
                    sampler = box.BoxSampler(width, height, out_width, 1, channels, alpha)
                    with self.subTest(channels=channels, width=width, opacity=opacity), \
                            patch.object(box, '_bin_planes', wraps=box._bin_planes) as planes:
                        self.assertEqual(sampler._reduce(rows), expected)
                        self.assertEqual(planes.call_count, int(accelerated))

    def test_box_planar_preserves_exact_tile_shortcut(self):
        import random
        from unittest.mock import patch
        from apps.native import files_png_box as box
        rng = random.Random(830)
        rows = [rng.randbytes(32) * 256 for _ in range(8)]
        sampler = box.BoxSampler(2048, 8, 256, 1, 4, True)
        with patch.object(box, '_bin_planes', wraps=box._bin_planes) as planes:
            out = sampler._reduce(rows)
        self.assertEqual(planes.call_count, 0)
        self.assertEqual(out, out[:4] * 256)
