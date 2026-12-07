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

    def test_large_image_reuses_first_read_buffer(self):
        from unittest.mock import patch
        path = self.path / 'large.png'
        with path.open('wb') as file:
            file.write(b'\x89PNG\r\n\x1a\n')
            file.truncate(IMAGE_LIMIT)
        actual_read = os.read
        calls = []

        def observe(fd, count):
            data = actual_read(fd, count)
            calls.append((count, data))
            return data

        with patch('apps.native.files_preview.os.read', side_effect=observe):
            result = read_preview(str(path), file_identity(path.stat()))
        self.assertEqual(len(calls), 2)
        self.assertEqual(calls[0][0], IMAGE_LIMIT + 1)
        self.assertEqual(calls[1], (1, b''))
        self.assertIs(result['data'], calls[0][1])

    def test_image_short_reads_are_not_treated_as_eof(self):
        from unittest.mock import patch
        raw = b'\xff\xd8\xff' + b'x' * 150000
        actual_read = os.read
        calls = []

        def short_read(fd, count):
            calls.append(count)
            return actual_read(fd, min(count, 16384))

        with patch('apps.native.files_preview.os.read', side_effect=short_read):
            result = self.read('short.jpg', raw)
        self.assertEqual(result['data'], raw)
        self.assertGreater(len(calls), 2)
        self.assertTrue(all(count <= 65536 for count in calls[1:]))

    def test_image_mutation_during_read_is_rejected(self):
        from unittest.mock import patch
        path = self.path / 'changed.png'
        path.write_bytes(b'\x89PNG\r\n\x1a\n' + b'x' * 100000)
        expected = file_identity(path.stat())
        actual_read = os.read

        changed = False

        def change(fd, count):
            nonlocal changed
            result = actual_read(fd, count)
            if not changed:
                with path.open('ab') as target:
                    target.write(b'changed')
                changed = True
            return result

        with patch('apps.native.files_preview.os.read', side_effect=change):
            with self.assertRaisesRegex(ValueError, 'file changed'):
                read_preview(str(path), expected)
