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
