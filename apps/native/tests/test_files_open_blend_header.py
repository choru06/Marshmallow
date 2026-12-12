"""Opening plain BLEND files uses the same header policy as compressed ones."""
import gzip
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from apps.native.files_open import validate_open
from apps.native.files_preview import file_identity


class BlendOpenHeaderTests(unittest.TestCase):
    def setUp(self):
        self.path = Path(self.enterContext(TemporaryDirectory())) / '장면.BLEND'

    def validate(self, data):
        self.path.write_bytes(data)
        return validate_open(str(self.path), file_identity(self.path.stat()))

    def test_supported_headers_need_no_thumbnail(self):
        for header in (b'BLENDER_v403', b'BLENDER-v403', b'BLENDER-V403', b'BLENDER17-01v0500'):
            for encode in (bytes, gzip.compress):
                with self.subTest(header=header, encode=encode):
                    self.assertEqual(self.validate(encode(header)), str(self.path))

    def test_malformed_headers_rejected_in_both_encodings(self):
        for header in (b'BLENDER', b'BLENDER-v40', b'BLENDER-vabc', b'BLENDER-x403',
                       b'BLENDER17-02v0500', b'BLENDER17-01v050', b'BLENDER17-01x0500'):
            for encode in (bytes, gzip.compress):
                with self.subTest(header=header, encode=encode), self.assertRaises(ValueError):
                    self.validate(encode(header))

    def test_plain_large_file_reads_at_most_header_bytes(self):
        with self.path.open('wb') as stream:
            stream.write(b'BLENDER17-01v0500')
            stream.truncate(8 * 1024**3)
        with patch('os.read', wraps=os.read) as read, patch('os.pread', wraps=os.pread) as pread:
            self.assertEqual(validate_open(str(self.path), file_identity(self.path.stat())), str(self.path))
        self.assertLessEqual(sum(c.args[1] for c in read.call_args_list + pread.call_args_list), 17)

    def test_replaced_plain_file_is_not_dispatched(self):
        self.path.write_bytes(b'BLENDER-v403')
        expected = file_identity(self.path.stat())
        replacement = self.path.with_name('replacement')
        replacement.write_bytes(b'BLENDER-v403')
        original = os.read
        def replace(fd, count):
            data = original(fd, count)
            replacement.replace(self.path)
            return data
        with patch('os.read', side_effect=replace), self.assertRaises(ValueError):
            validate_open(str(self.path), expected)
