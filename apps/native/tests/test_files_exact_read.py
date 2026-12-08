"""A bounded read may return fewer bytes without reaching EOF."""
import os
import struct
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from apps.native.files_open import PREFIX_LIMIT, validate_open
from apps.native.files_preview import TEXT_LIMIT, file_identity, read_preview


class ExactReadTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.read = os.read

    def write(self, name, data):
        path = self.root / name
        path.write_bytes(data)
        return str(path), file_identity(path.stat())

    def short_read(self, fd, count):
        return self.read(fd, min(count, 1))

    def test_open_checks_entire_prefix_even_when_reads_are_fragmented(self):
        for data in (b'#!/bin/sh\n', b'# comment\n[Desktop Entry]\n', b'hello\0world', b'hello\xff'):
            with self.subTest(data=data):
                pair = self.write('unsafe.txt', data)
                with patch('os.read', side_effect=self.short_read), self.assertRaises(ValueError):
                    validate_open(*pair)

    def test_open_accepts_complete_fragmented_document_signatures(self):
        for name, data in (('valid.pdf', b'%PDF-1.7\n'), ('valid.txt', '한글 😀'.encode()),
                           ('valid.png', b'\x89PNG\r\n\x1a\n'), ('empty.txt', b'')):
            with self.subTest(name=name):
                pair = self.write(name, data)
                with patch('os.read', side_effect=self.short_read):
                    self.assertEqual(validate_open(*pair), pair[0])

    def test_open_fails_closed_on_early_eof(self):
        pair = self.write('early.txt', b'hello world')
        with patch('os.read', side_effect=[b'hello', b'']), self.assertRaises(ValueError):
            validate_open(*pair)

    def test_preview_rejects_incomplete_text_or_image_instead_of_publishing(self):
        for name, data, fragment in (('text.txt', b'hello world', b'hello'),
                                      ('picture.png', b'\x89PNG\r\n\x1a\nmore', b'\x89PNG\r\n\x1a\n')):
            with self.subTest(name=name):
                pair = self.write(name, data)
                with patch('os.read', side_effect=[fragment, b'']), self.assertRaises(ValueError):
                    read_preview(*pair)

    def test_glb_fragmented_header_and_json_stop_before_binary(self):
        payload = b'{"name":"test"} '
        self.assertEqual(len(payload) % 4, 0)
        binary = b'\0' * 8
        data = (struct.pack('<4sIII4s', b'glTF', 2, 20 + len(payload) + 8 + len(binary), len(payload), b'JSON')
                + payload + struct.pack('<I4s', len(binary), b'BIN\0') + binary)
        pair = self.write('scene.glb', data)
        consumed = []
        def read(fd, count):
            result = self.short_read(fd, count)
            consumed.append(result)
            return result
        with patch('os.read', side_effect=read):
            self.assertEqual(read_preview(*pair), {'kind': 'text', 'text': payload.decode(), 'truncated': False})
        self.assertEqual(b''.join(consumed), data[:20 + len(payload)])

    def test_bounded_prefix_and_preview_truncation(self):
        pair = self.write('large.txt', b'x' * (TEXT_LIMIT + 100))
        with patch('os.read', wraps=self.read) as read:
            self.assertEqual(validate_open(*pair), pair[0])
            self.assertEqual(sum(call.args[1] for call in read.call_args_list), PREFIX_LIMIT)
        with patch('os.read', wraps=self.read) as read:
            result = read_preview(*pair)
            self.assertTrue(result['truncated'])
            self.assertEqual(result['text'], 'x' * TEXT_LIMIT)
            self.assertEqual(sum(call.args[1] for call in read.call_args_list), TEXT_LIMIT + 1)

    def test_small_preview_uses_known_size_without_extra_eof_probe(self):
        pair = self.write('small.txt', b'hello')
        with patch('os.read', wraps=self.read) as read:
            self.assertEqual(read_preview(*pair), {'kind': 'text', 'text': 'hello', 'truncated': False})
            self.assertEqual([call.args[1] for call in read.call_args_list], [5])

    def test_empty_preview_has_no_content_read(self):
        pair = self.write('empty.txt', b'')
        with patch('os.read', wraps=self.read) as read:
            self.assertEqual(read_preview(*pair), {'kind': 'text', 'text': '', 'truncated': False})
            read.assert_not_called()
