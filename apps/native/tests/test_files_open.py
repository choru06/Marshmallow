import os
import tempfile
import time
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
            # The mode returns to its original value. Wait for the real
            # filesystem to report the ctime difference this case exercises.
            deadline = time.monotonic() + 1
            while time.monotonic() < deadline:
                path.chmod(0o600)
                if file_identity(path.lstat()) != identity:
                    break
                time.sleep(0.001)
            else:
                self.fail('the test filesystem did not report a changed ctime')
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

    def test_candidate_path_character_policy(self):
        import stat
        mode = stat.S_IFREG | 0o600
        blocked = set(range(32)) | set(range(127, 160)) | {
            0x061c, 0x200e, 0x200f, *range(0x202a, 0x202f), *range(0x2066, 0x206a)}
        for code in sorted(set(range(256)) | blocked | {0x200d, 0x2028, 0x2029, 0x202f, 0x2065, 0x206a, 0xac00, 0x1f600}):
            with self.subTest(code=code):
                self.assertEqual(open_candidate('/root/' + chr(code) + 'name.BLEND', mode), code not in blocked)
        self.assertFalse(open_candidate('relative.txt', mode))
        self.assertFalse(open_candidate('/root/unsupported.exe', mode))
        self.assertFalse(open_candidate('/root/scene.blend', mode | 0o100))
        self.assertFalse(open_candidate('/root/scene.blend', stat.S_IFDIR | 0o700))

    def test_candidate_does_not_loop_over_path_characters_in_python(self):
        import stat
        from unittest.mock import patch
        path = '/root/' + '장면 Scene 01/' * 40 + 'model.blend'
        with patch('apps.native.files_open.ord', wraps=ord, create=True) as codepoint:
            self.assertTrue(open_candidate(path, stat.S_IFREG | 0o600))
            self.assertFalse(open_candidate(path + '\u202e.blend', stat.S_IFREG | 0o600))
            codepoint.assert_not_called()
