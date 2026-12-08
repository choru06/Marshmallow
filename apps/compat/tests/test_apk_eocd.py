# SPDX-License-Identifier: MIT
"""APK end-record regressions using local ZIP fixtures, never extraction."""
import io
import struct
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch
from apps.compat.inspect import inspect_file, apk_details


class ApkTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / 'app.apk'

    def archive(self, comment=b'', manifest=True):
        with zipfile.ZipFile(self.path, 'w') as archive:
            archive.writestr('AndroidManifest.xml' if manifest else 'other.txt', b'fixture')
            archive.writestr('lib/arm64-v8a/libfoo.so', b'')
            archive.writestr('lib/x86_64/libbar.so', b'')
            archive.comment = comment
        return self.path.read_bytes()

    def test_comment_signatures_do_not_hide_real_eocd(self):
        for comment in (b'comment PK\x05\x06', b'PK\x05\x06' + b'x' * 40,
                        b'x' * 65531 + b'PK\x05\x06'):
            with self.subTest(size=len(comment)):
                original = self.archive(comment)
                with patch('zipfile.ZipFile.open', side_effect=AssertionError('no extraction')):
                    result = inspect_file(str(self.path))
                self.assertEqual(result['format'], 'apk-candidate')
                self.assertEqual(result['android_native_abis'], ['arm64-v8a', 'x86_64'])
                self.assertEqual(result['verification'], 'header-hints-only')
                self.assertEqual(self.path.read_bytes(), original)

    def test_ambiguous_or_malformed_end_records_remain_unknown(self):
        ambiguous = b'PK\x05\x06' + b'\0' * 18
        self.archive(ambiguous)
        self.assertIsNone(inspect_file(str(self.path))['engine_candidate'])
        raw = bytearray(self.archive(b'comment'))
        end = raw.rfind(b'PK\x05\x06')
        struct.pack_into('<H', raw, end + 20, 0)
        self.path.write_bytes(raw)
        self.assertIsNone(inspect_file(str(self.path))['engine_candidate'])
        raw = bytearray(self.archive())
        end = raw.rfind(b'PK\x05\x06')
        struct.pack_into('<I', raw, end + 16, 0xffffffff)
        self.path.write_bytes(raw)
        self.assertIsNone(inspect_file(str(self.path))['engine_candidate'])

    def test_existing_manifest_and_directory_limits_are_preserved(self):
        self.archive()
        self.assertEqual(inspect_file(str(self.path))['engine_candidate'], 'apk')
        with patch('apps.compat.inspect.MAX_CENTRAL', 1):
            self.assertIsNone(inspect_file(str(self.path))['engine_candidate'])
        with patch('apps.compat.inspect.MAX_ENTRIES', 1):
            self.assertIsNone(inspect_file(str(self.path))['engine_candidate'])
        self.archive(manifest=False)
        self.assertIsNone(inspect_file(str(self.path))['engine_candidate'])

    def test_short_tail_read_is_rejected(self):
        raw = self.archive()
        self.assertIsNone(apk_details(io.BytesIO(raw), len(raw) + 1))
