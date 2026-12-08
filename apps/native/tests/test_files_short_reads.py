"""File validation must consume the requested prefix despite short reads."""
import gzip
import os
from pathlib import Path
import struct
import tempfile
import unittest
from unittest.mock import patch

from apps.native.files_open import PREFIX_LIMIT, validate_open
from apps.native.files_preview import file_identity, read_preview
from test_files_blend_compressed import zstd


class ShortReadTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    def fixture(self, name, data):
        path = self.root / name
        path.write_bytes(data)
        return str(path), file_identity(path.stat())

    def test_open_rejects_disallowed_text_after_short_read(self):
        read = os.read
        for data in (b'  #!/bin/sh\n', b'comment\n[Desktop Entry]\n', b'text\x00',
                     b'text\xff', b'text\xf0\x9f'):
            with self.subTest(data=data), patch('os.read', side_effect=lambda fd, n: read(fd, min(1, n))):
                with self.assertRaises(ValueError):
                    validate_open(*self.fixture('text.txt', data))

    def test_open_accepts_complete_signatures_and_utf8_across_short_reads(self):
        read = os.read
        for name, data in (('scene.blend', b'BLENDER-v300'), ('doc.pdf', b'%PDF-1.7'),
                           ('photo.png', b'\x89PNG\r\n\x1a\n'), ('note.txt', '한글 😀'.encode())):
            with self.subTest(name=name), patch('os.read', side_effect=lambda fd, n: read(fd, min(2, n))):
                args = self.fixture(name, data)
                self.assertEqual(validate_open(*args), args[0])

    def test_open_reads_no_more_than_prefix_limit_and_handles_utf8_boundary(self):
        data = b'a' * (PREFIX_LIMIT - 1) + '😀'.encode() + b'\x00'
        args = self.fixture('long.txt', data)
        read = os.read
        seen = []

        def short(fd, n):
            chunk = read(fd, min(n, 101))
            seen.append(len(chunk))
            return chunk

        with patch('os.read', side_effect=short):
            self.assertEqual(validate_open(*args), args[0])
        self.assertEqual(sum(seen), PREFIX_LIMIT)

    def test_premature_eof_is_not_a_valid_open_or_preview(self):
        for name, data in (('note.txt', b'abcdef'), ('photo.png', b'\x89PNG\r\n\x1a\nmore')):
            for operation in (validate_open, read_preview):
                with self.subTest(name=name, operation=operation.__name__):
                    args = self.fixture(name, data)
                    with patch('os.read', side_effect=[data[:-1], b'']):
                        with self.assertRaises(ValueError):
                            operation(*args)
        args = self.fixture('empty.txt', b'')
        self.assertEqual(validate_open(*args), args[0])
        self.assertEqual(read_preview(*args)['text'], '')

    def test_glb_header_and_body_handle_short_reads(self):
        body = b'{"asset":{}}'
        body += b' ' * (-len(body) % 4)
        raw = struct.pack('<4sIII4s', b'glTF', 2, 20 + len(body), len(body), b'JSON') + body
        args = self.fixture('scene.glb', raw)
        read = os.read
        with patch('os.read', side_effect=lambda fd, n: read(fd, min(3, n))):
            self.assertEqual(read_preview(*args), {'kind': 'text', 'text': body.decode(), 'truncated': False})

    def test_blend_positional_reads_preserve_thumbnail_and_open(self):
        rgba = b'\x11\x22\x33\xff'
        raw = b'BLENDER-v300' + b'TEST' + struct.pack('<i', 12) + b'\0' * 16 + struct.pack('<ii', 1, 1) + rgba
        read, pread = os.read, os.pread
        for data in (raw, gzip.compress(raw), zstd(raw)):
            with self.subTest(compressed=data != raw):
                args = self.fixture('scene.blend', data)
                expected = read_preview(*args)
                with patch('os.read', side_effect=lambda fd, n: read(fd, min(2, n))), \
                        patch('os.pread', side_effect=lambda fd, n, offset: pread(fd, min(3, n), offset)):
                    self.assertEqual(validate_open(*args), args[0])
                    self.assertEqual(read_preview(*args), expected)

    def test_blend_premature_positional_eof_is_refused(self):
        raw = gzip.compress(b'BLENDER-v300' + b'scene')
        args = self.fixture('scene.blend', raw)
        pread = os.pread
        for operation in (validate_open, read_preview):
            with self.subTest(operation=operation.__name__):
                def short(fd, n, offset):
                    return pread(fd, min(n, max(0, 5 - offset)), offset)

                with patch('os.pread', side_effect=short), self.assertRaises(ValueError):
                    operation(*args)

    def test_short_read_does_not_hide_replaced_path(self):
        args = self.fixture('note.txt', b'original')
        replacement = self.root / 'replacement'
        replacement.write_bytes(b'new')
        read = os.read
        changed = False

        def short(fd, n):
            nonlocal changed
            result = read(fd, min(2, n))
            if not changed:
                changed = True
                replacement.replace(args[0])
            return result

        with patch('os.read', side_effect=short), self.assertRaises(ValueError):
            validate_open(*args)
        self.assertEqual(Path(args[0]).read_bytes(), b'new')
