"""The text preview and document-open policies deliberately differ on C1 controls."""
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from apps.native import files_open, files_preview


class TextValidationTests(unittest.TestCase):
    def test_all_control_boundaries_keep_existing_policies(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'note.txt'
            for code in list(range(160)) + [0x300, 0x2028, 0x202e, 0xac00, 0x1f600]:
                with self.subTest(code=code):
                    text = '한글 A' + chr(code) + '끝'
                    raw = text.encode('utf-8')
                    path.write_bytes(raw)
                    expected = files_preview.file_identity(path.stat())
                    blocked = code < 32 and code not in (9, 10, 13)
                    if blocked:
                        with self.assertRaisesRegex(ValueError, 'binary content'):
                            files_preview.read_preview(str(path), expected)
                    else:
                        self.assertEqual(files_preview.read_preview(str(path), expected)['text'], text)
                    self.assertEqual(files_open.supported_prefix('.txt', raw, False),
                                     not (blocked or 127 <= code <= 159))

    def test_long_text_validation_does_not_call_python_ord(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'note.txt'
            text = '한글 Blender 3D\t\r\n' * 2000
            raw = text.encode('utf-8')
            path.write_bytes(raw)
            expected = files_preview.file_identity(path.stat())
            with patch.object(files_preview, 'ord', wraps=ord, create=True) as preview_ord, \
                    patch.object(files_open, 'ord', wraps=ord, create=True) as open_ord:
                self.assertEqual(files_preview.read_preview(str(path), expected)['text'], text)
                self.assertTrue(files_open.supported_prefix('.txt', raw[:4096], True))
            preview_ord.assert_not_called()
            open_ord.assert_not_called()

    def test_binary_utf8_and_unsafe_document_prefixes_still_fail(self):
        for raw in (b'#!script', b'\n<HTML', b'<?XML', b'<svg', b'[Desktop Entry]',
                    b'abc\x00', b'abc\xc2\x85', b'abc\xff'):
            self.assertFalse(files_open.supported_prefix('.txt', raw, False), repr(raw))
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'note.txt'
            path.write_bytes(b'a' * (files_preview.TEXT_LIMIT - 1) + '한'.encode('utf-8'))
            result = files_preview.read_preview(str(path), files_preview.file_identity(path.stat()))
            self.assertTrue(result['truncated'])
            self.assertEqual(result['text'], 'a' * (files_preview.TEXT_LIMIT - 1))
