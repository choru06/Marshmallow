import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from apps.native import open_with
from apps.native.files_preview import (TEXT_LIMIT, IMAGE_LIMIT, PREVIEW_MESSAGES, PreviewPathChanged,
                                       file_identity, preview_error_code, preview_failure, preview_kind,
                                       preview_with_alternatives, read_preview)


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


class PreviewFailureTests(unittest.TestCase):
    """Each failure has its own code and Korean message, never a silent success."""

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / '한글 폴더 #1 (복사본) & 기타'
        self.path.mkdir()

    def code(self, name, data):
        path = self.path / name
        path.write_bytes(data)
        with self.assertRaises(ValueError) as caught:
            read_preview(str(path), file_identity(path.stat()))
        return preview_error_code(caught.exception)

    def test_hangul_space_and_special_character_paths_preview(self):
        for name in ('메모 파일.txt', "it's [초안] #2 & 100%.md", '줄\n바꿈 이름.json'):
            with self.subTest(name=name):
                path = self.path / name
                path.write_text('{"제목": "안녕"}', encoding='utf-8')
                self.assertEqual(read_preview(str(path), file_identity(path.stat())),
                                 {'kind': 'text', 'text': '{"제목": "안녕"}', 'truncated': False})

    def test_distinct_codes(self):
        self.assertEqual(self.code('손상된 사진.png', b'not a png'), 'corrupt')
        self.assertEqual(self.code('손상된 사진.jpg', b'\x89PNG\r\n\x1a\n'), 'corrupt')
        self.assertEqual(self.code('장면.glb', b'glTF' + bytes(16)), 'corrupt')
        self.assertEqual(self.code('표.csv', '이름,값\n'.encode('cp949')), 'encoding')
        self.assertEqual(self.code('바이너리.txt', b'abc\0def'), 'not-text')
        self.assertEqual(self.code('압축.zip', b'PK\x05\x06' + bytes(18)), 'unsupported')
        self.assertEqual(self.code('문서.pdf', b'%PDF-1.7 truncated'), 'unsupported')
        self.assertEqual(self.code('빈 장면.blend', b'BLENDER-v300GLOB' + bytes(20)), 'no-thumbnail')
        self.assertEqual(self.code('잘린 장면.blend', b'BLENDER-v300' + bytes(8)), 'corrupt')
        codes = {'corrupt', 'encoding', 'not-text', 'unsupported', 'no-thumbnail'}
        self.assertTrue(all(PREVIEW_MESSAGES[code] for code in codes))
        self.assertEqual(len({PREVIEW_MESSAGES[code] for code in codes}), len(codes))

    def test_large_image_is_refused_without_reading_content(self):
        path = self.path / '큰 사진.png'
        with path.open('wb') as file:
            file.write(b'\x89PNG\r\n\x1a\n')
            file.truncate(IMAGE_LIMIT + 1)
        with patch('apps.native.files_preview.os.read', side_effect=AssertionError('read')):
            with self.assertRaises(ValueError) as caught:
                read_preview(str(path), file_identity(path.stat()))
        self.assertEqual(preview_error_code(caught.exception), 'too-large')
        self.assertEqual(str(caught.exception), 'image too large')

    def test_large_text_reads_only_a_bounded_prefix(self):
        path = self.path / '큰 로그.log'
        with path.open('wb') as file:
            file.write('가'.encode() * (TEXT_LIMIT // 3 + 10))
            file.truncate(64 * 1024 * 1024)
        read = os.read
        counts = []

        def observe(fd, count):
            counts.append(count)
            return read(fd, count)

        with patch('apps.native.files_preview.os.read', side_effect=observe):
            result = read_preview(str(path), file_identity(path.stat()))
        self.assertTrue(result['truncated'])
        self.assertLessEqual(sum(counts), TEXT_LIMIT + 1)

    def test_os_and_identity_failures(self):
        self.assertEqual(preview_error_code(PreviewPathChanged('file changed')), 'changed')
        self.assertEqual(preview_error_code(FileNotFoundError()), 'changed')
        self.assertEqual(preview_error_code(PermissionError()), 'permission')
        self.assertEqual(preview_error_code(OSError(5, 'EIO')), 'unreadable')
        self.assertEqual(preview_error_code(ValueError('preview cancelled')), 'cancelled')
        self.assertEqual(preview_error_code(ValueError('PNG chunk limit')), 'too-large')
        self.assertEqual(preview_error_code(ValueError('PNG CRC')), 'corrupt')
        self.assertEqual(preview_error_code(ValueError('file ended before expected read boundary')), 'changed')
        self.assertEqual(preview_error_code(ValueError('thumbnail outside preview limit')), 'too-large')
        path = self.path / '바뀐 파일.txt'
        path.write_text('old')
        expected = file_identity(path.stat())
        path.write_text('changed text')
        with self.assertRaises(ValueError) as caught:
            read_preview(str(path), expected)
        self.assertEqual(preview_error_code(caught.exception), 'changed')

    def test_failure_result_keeps_fields_and_lists_alternatives(self):
        data = Path(self.path) / 'share'
        (data / 'applications').mkdir(parents=True)
        (data / 'applications/viewer.desktop').write_text(
            '[Desktop Entry]\nType=Application\nName=Viewer\nName[ko]=사진 보기\nExec=/bin/true %f\n'
            'MimeType=image/png;\n', encoding='utf-8')
        env = {'XDG_DATA_HOME': str(data), 'XDG_DATA_DIRS': str(self.path / 'none'),
               'XDG_CONFIG_HOME': str(self.path / 'config'), 'LANG': 'ko_KR.UTF-8'}
        open_with._CACHE.clear()
        self.addCleanup(open_with._CACHE.clear)
        path = self.path / '깨진 그림 (1).png'
        path.write_bytes(b'broken')
        with patch.dict(os.environ, env, clear=True):
            with self.assertRaises(ValueError) as caught:
                preview_with_alternatives(read_preview, str(path), file_identity(path.stat()))
        result = preview_failure(path.name, caught.exception)
        self.assertEqual(result['kind'], 'error')
        self.assertEqual(result['name'], '깨진 그림 (1).png')
        self.assertEqual(result['code'], 'corrupt')
        self.assertEqual(result['message'], PREVIEW_MESSAGES['corrupt'])
        self.assertEqual(result['openWith']['mime'], 'image/png')
        self.assertEqual([(row['id'], row['name']) for row in result['openWith']['apps']],
                         [('viewer.desktop', '사진 보기')])
        # Cancellation and a changed file do not search for other apps.
        cancelled = preview_failure('x.png', ValueError('preview cancelled'))
        self.assertEqual((cancelled['code'], cancelled['openWith']), ('cancelled', {'mime': '', 'apps': []}))
