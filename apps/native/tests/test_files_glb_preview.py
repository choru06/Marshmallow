import os
import struct
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from apps.native.files_preview import TEXT_LIMIT, file_identity, preview_kind, read_preview


def glb(json_data, binary=b''):
    padded = json_data + b' ' * (-len(json_data) % 4)
    chunk = struct.pack('<I4s', len(padded), b'JSON') + padded
    if binary:
        binary += b'\0' * (-len(binary) % 4)
        chunk += struct.pack('<I4s', len(binary), b'BIN\0') + binary
    return struct.pack('<4sII', b'glTF', 2, 12 + len(chunk)) + chunk


class GlbPreviewTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / '작업.GLB'

    def preview(self, data):
        self.path.write_bytes(data)
        return read_preview(str(self.path), file_identity(self.path.stat()))

    def test_json_only_and_binary_chunk(self):
        text = '{"asset":{"version":"2.0"},"images":[{"uri":"missing.png"}],"name":"한글"}'
        self.assertEqual(preview_kind(self.path), 'text')
        for binary in (b'', b'\0\xff' * 100):
            result = self.preview(glb(text.encode(), binary))
            self.assertEqual(result['kind'], 'text')
            self.assertEqual(result['text'].rstrip(' '), text)
            self.assertFalse(result['truncated'])

    def test_large_binary_payload_not_read(self):
        data = glb(b'{"asset":{"version":"2.0"}}', b'x' * 4)
        with self.path.open('wb') as file:
            file.write(data)
            # Extend the BIN chunk as a sparse file, with valid declared lengths.
            size = 1024**3
            file.seek(8)
            file.write(struct.pack('<I', size))
            file.seek(len(data) - 12)
            file.write(struct.pack('<I', size - len(data) + 4))
            file.truncate(size)
        with patch('os.read', wraps=os.read) as read:
            result = read_preview(str(self.path), file_identity(self.path.stat()))
        self.assertIn('"version":"2.0"', result['text'])
        self.assertLess(sum(call.args[1] for call in read.call_args_list), 100)
        self.assertFalse(result['truncated'])

    def test_truncated_utf8_boundary_is_preserved(self):
        prefix = b'{"name":"' + b'a' * (TEXT_LIMIT - 10)
        self.assertEqual(len(prefix), TEXT_LIMIT - 1)
        result = self.preview(glb(prefix + '😀'.encode() + b'"}'))
        self.assertTrue(result['truncated'])
        self.assertEqual(result['text'], prefix.decode())

    def test_invalid_container_and_text_rejected(self):
        valid = glb(b'{}')
        for data in (valid[:19], b'FAKE' + valid[4:], valid[:4] + struct.pack('<I', 1) + valid[8:],
                     valid[:8] + struct.pack('<I', len(valid) + 4) + valid[12:],
                     valid[:12] + struct.pack('<I', 0) + valid[16:],
                     valid[:12] + struct.pack('<I', 3) + valid[16:],
                     valid[:12] + struct.pack('<I', 100) + valid[16:],
                     valid[:16] + b'BIN\0' + valid[20:], glb(b'not json'), glb(b'{\0}'), glb(b'{\xff}')):
            with self.subTest(data=data), self.assertRaises(ValueError):
                self.preview(data)

    def test_stale_identity_and_replacement_rejected(self):
        self.path.write_bytes(glb(b'{}'))
        identity = file_identity(self.path.stat())
        self.path.write_bytes(glb(b'{"changed":true}'))
        with self.assertRaises(ValueError):
            read_preview(str(self.path), identity)
        identity = file_identity(self.path.stat())
        replacement = self.path.with_name('replacement.glb')
        replacement.write_bytes(glb(b'{}'))
        original_read = os.read
        def replace(fd, count):
            data = original_read(fd, count)
            if replacement.exists():
                replacement.replace(self.path)
            return data
        with patch('os.read', side_effect=replace), self.assertRaises(ValueError):
            read_preview(str(self.path), identity)
