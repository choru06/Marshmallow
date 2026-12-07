import os
import tempfile
import unittest
from pathlib import Path

from apps.native.files_open import open_candidate, validate_open
from apps.native.files_preview import file_identity

class OpenTests(unittest.TestCase):
    def test_open_supported_file_prefixes(self):
        with tempfile.TemporaryDirectory() as tmp:
            for name, data in [('한글 # %.txt', '내용'.encode()), ('a.pdf', b'%PDF-1.7\n'),
                               ('model.blend', b'BLENDER-v300'), ('model.glb', b'glTF\x02\0\0\0'),
                               ('photo.png', b'\x89PNG\r\n\x1a\n'), ('doc.docx', b'PK\x03\x04'),
                               ('movie.mp4', b'\0\0\0\x18ftypisom'), ('sound.wav', b'RIFF\0\0\0\0WAVE')]:
                path = Path(tmp) / name
                path.write_bytes(data)
                info = path.lstat()
                self.assertTrue(open_candidate(str(path), info.st_mode))
                self.assertEqual(validate_open(str(path), file_identity(info)), str(path))
                self.assertEqual(path.read_bytes(), data)

    def test_open_rejects_executable_special_and_changed_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'document.txt'
            path.write_text('hello')
            identity = file_identity(path.lstat())
            for name, data in [('script.sh', b'echo hi'), ('launcher.desktop', b'[Desktop Entry]'),
                               ('program.txt', b'\x7fELF\x00'), ('script.txt', b'#!/bin/sh\necho hi'),
                               ('launcher.txt', b'# comment\n[Desktop Entry]\nType=Application'),
                               ('fake.pdf', b'not a PDF')]:
                item = Path(tmp) / name
                item.write_bytes(data)
                with self.assertRaises(ValueError):
                    validate_open(str(item), file_identity(item.lstat()))
            path.chmod(0o700)
            self.assertFalse(open_candidate(str(path), path.lstat().st_mode))
            with self.assertRaises(ValueError):
                validate_open(str(path), file_identity(path.lstat()))
            path.chmod(0o600)
            with self.assertRaises(ValueError):
                validate_open(str(path), identity)
            identity = file_identity(path.lstat())
            path.write_text('changed')
            with self.assertRaises(ValueError):
                validate_open(str(path), identity)
            link = Path(tmp) / 'link.txt'
            link.symlink_to(path)
            fifo = Path(tmp) / 'pipe.txt'
            os.mkfifo(fifo)
            for item in (link, fifo):
                self.assertFalse(open_candidate(str(item), item.lstat().st_mode))
                with self.assertRaises(ValueError):
                    validate_open(str(item), file_identity(item.lstat()))

    def test_open_rejects_replacement_during_read(self):
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'original.txt'
            path.write_text('original')
            replacement = Path(tmp) / 'replacement.txt'
            replacement.write_text('replacement')
            identity = file_identity(path.lstat())
            original_read = os.read
            def replace_on_read(fd, size):
                data = original_read(fd, size)
                replacement.replace(path)
                return data
            with patch('os.read', side_effect=replace_on_read):
                with self.assertRaises(ValueError):
                    validate_open(str(path), identity)
            self.assertEqual(path.read_text(), 'replacement')
