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
        for suffix in ('.glb', '.usd', '.usdc', '.usdz', '.fbx'):
            self.assertEqual(preview_kind('scene' + suffix), '')
