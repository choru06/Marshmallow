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
