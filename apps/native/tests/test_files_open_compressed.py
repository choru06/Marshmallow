import gzip
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from apps.native.files_blend_compressed import CHUNK
from apps.native.files_open import validate_open
from apps.native.files_preview import file_identity


from test_files_blend_compressed import zstd


class CompressedOpenTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / '작업.BLEND'

    def write(self, data):
        self.path.write_bytes(data)
        return file_identity(self.path.lstat())

    def test_headers_without_thumbnail(self):
        for compress in (gzip.compress, zstd):
            for header in (b'BLENDER_v403', b'BLENDER-v403', b'BLENDER-V403', b'BLENDER17-01v0500'):
                with self.subTest(compress=compress.__name__, header=header):
                    data = compress(header + b'no saved thumbnail')
                    identity = self.write(data)
                    self.assertEqual(validate_open(str(self.path), identity), str(self.path))
                    self.assertEqual(self.path.read_bytes(), data)

    def test_bad_compressed_documents_rejected(self):
        for compress in (gzip.compress, zstd):
            for data in (compress(b'#!/bin/sh\necho unsafe'), compress(b'BLENDER'),
                         compress(b'BLENDER17-02v0500'), compress(b'BLENDER-vabc'),
                         compress(b'BLENDER-v403')[:5]):
                with self.subTest(compress=compress.__name__, data=data):
                    with self.assertRaises(ValueError):
                        validate_open(str(self.path), self.write(data))
        oversized = b'\x28\xb5\x2f\xfd\x00\x88\x01\x00\x00'
        with self.assertRaises(ValueError):
            validate_open(str(self.path), self.write(oversized))

    def test_large_scene_reads_only_prefix(self):
        for compress in (gzip.compress, zstd):
            data = compress(b'BLENDER17-01v0500' + os.urandom(CHUNK * 8))
            identity = self.write(data)
            with patch('os.pread', wraps=os.pread) as read:
                self.assertEqual(validate_open(str(self.path), identity), str(self.path))
            self.assertLessEqual(sum(call.args[1] for call in read.call_args_list), CHUNK + 4)
            self.assertLess(sum(call.args[1] for call in read.call_args_list), len(data))

    def test_replacement_during_decompression_is_rejected(self):
        identity = self.write(gzip.compress(b'BLENDER-v403' + b'scene'))
        replacement = self.path.with_name('replacement.blend')
        replacement.write_bytes(gzip.compress(b'BLENDER-v403' + b'other'))
        read = os.pread
        def replace(fd, count, offset):
            if replacement.exists():
                replacement.replace(self.path)
            return read(fd, count, offset)
        with patch('os.pread', side_effect=replace):
            with self.assertRaises(ValueError):
                validate_open(str(self.path), identity)

    def test_decoder_missing_and_executable_rejected(self):
        identity = self.write(zstd(b'BLENDER-v403'))
        with patch('apps.native.files_blend_compressed.ctypes.CDLL', side_effect=OSError('missing')):
            with self.assertRaises(ValueError):
                validate_open(str(self.path), identity)
        self.path.chmod(0o700)
        with patch('os.pread', side_effect=AssertionError('executable read')):
            with self.assertRaises(ValueError):
                validate_open(str(self.path), file_identity(self.path.lstat()))

    def test_header_input_limit_and_split_frames(self):
        header = b'BLENDER17-01v0500'
        for compress in (gzip.compress, zstd):
            identity = self.write(compress(header[:9]) + compress(header[9:]))
            self.assertEqual(validate_open(str(self.path), identity), str(self.path))
            with patch('apps.native.files_blend_compressed.HEADER_INPUT_LIMIT', 5):
                with self.assertRaises(ValueError):
                    validate_open(str(self.path), identity)
