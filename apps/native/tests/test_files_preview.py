import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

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
        self.assertEqual(preview_kind('x.blend'), 'blend')

    def test_large_image_reuses_first_read_buffer(self):
        path = self.path / 'large.png'
        with path.open('wb') as file:
            file.write(b'\x89PNG\r\n\x1a\n')
            file.truncate(IMAGE_LIMIT)
        read = os.read
        observed = []

        def observe(fd, count):
            data = read(fd, count)
            observed.append((count, data))
            return data

        with patch('apps.native.files_preview.os.read', side_effect=observe):
            result = read_preview(str(path), file_identity(path.stat()))
        self.assertEqual(len(observed), 1)
        self.assertEqual(observed[0][0], IMAGE_LIMIT)
        self.assertIs(result['data'], observed[0][1])

    def test_image_short_reads_continue_in_bounded_chunks(self):
        contents = b'\xff\xd8\xff' + b'x' * 150000
        read = os.read
        calls = []

        def short_read(fd, count):
            calls.append(count)
            return read(fd, min(count, 16384))

        with patch('apps.native.files_preview.os.read', side_effect=short_read):
            result = self.read('short.jpg', contents)
        self.assertEqual(result['data'], contents)
        self.assertGreater(len(calls), 2)
        self.assertEqual(calls[:2], [len(contents), 65536])
        self.assertTrue(all(count <= 65536 for count in calls[1:]))

    def test_image_mutation_during_single_read_is_rejected(self):
        path = self.path / 'changed.png'
        path.write_bytes(b'\x89PNG\r\n\x1a\n' + b'x' * 100000)
        expected = file_identity(path.stat())
        read = os.read

        def change(fd, count):
            result = read(fd, count)
            with path.open('ab') as target:
                target.write(b'changed')
            return result

        with patch('apps.native.files_preview.os.read', side_effect=change):
            with self.assertRaisesRegex(ValueError, 'file changed'):
                read_preview(str(path), expected)

    def test_image_cancelled_after_one_bounded_read(self):
        path = self.path / 'cancelled.jpg'
        path.write_bytes(b'\xff\xd8\xff' + b'x' * 150000)
        read = os.read
        counts = []

        def observe(fd, count):
            counts.append(count)
            return read(fd, count)

        with patch('apps.native.files_preview.os.read', side_effect=observe):
            with self.assertRaisesRegex(ValueError, 'preview cancelled'):
                read_preview(str(path), file_identity(path.stat()), cancelled=lambda: bool(counts))
        self.assertEqual(counts, [65536])

    def test_text_3d_assets_preview_without_loading_references(self):
        for name, text in (
            ('mesh.OBJ', 'mtllib missing.mtl\no 한글\nv 0 0 0\n'),
            ('surface.mtl', 'newmtl material\nmap_Kd missing.png\n'),
            ('scene.GLTF', '{"asset":{"version":"2.0"},"buffers":[{"uri":"missing.bin"}]}'),
            ('scene.usda', '#usda 1.0\ndef Xform "Mesh" (references = @missing.usd@) {}\n'),
        ):
            with self.subTest(name=name):
                self.assertEqual(preview_kind(name), 'text')
                self.assertEqual(self.read(name, text.encode()),
                                 {'kind': 'text', 'text': text, 'truncated': False})

    def test_text_3d_assets_keep_existing_bounds_and_binary_rejection(self):
        for suffix in ('.obj', '.mtl', '.gltf', '.usda'):
            with self.subTest(suffix=suffix):
                result = self.read('large' + suffix, b'a' * (TEXT_LIMIT - 1) + '😀'.encode())
                self.assertEqual(result, {'kind': 'text', 'text': 'a' * (TEXT_LIMIT - 1), 'truncated': True})
                with self.assertRaises(ValueError):
                    self.read('binary' + suffix, b'a\0b')
        for suffix in ('.usd', '.usdc', '.usdz', '.fbx'):
            self.assertEqual(preview_kind('scene' + suffix), '')
