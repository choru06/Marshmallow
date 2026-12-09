"""Public verify/extract must reject local-only unsupported decoding flags."""
from pathlib import Path
import tempfile
from threading import Event
import unittest

from apps.native.archive_catalog import capture, verify_zip
from apps.native.archive_fs import directory_identity
from apps.native.archive_zip import extract_zip
from test_archive_local_header import altered, fixture


class LocalHeaderIntegrationTests(unittest.TestCase):
    def test_malformed_local_headers_never_publish(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            path = root / 'sample.zip'
            cancel = Event()
            for method, name, data, changes in (
                (0, 'data.bin', b'hello', {'method': 8}),
                (0, 'empty', b'', {'flag': 1}),
                (0, 'folder/', b'', {'method': 8}),
                (8, '한글.bin', b'hello', {'flag': 0x20}),
                (8, 'data.bin', b'hello', {'flag': 0x40}),
            ):
                with self.subTest(method=method, name=name, changes=changes):
                    raw = altered(fixture(method, name, data, True), name, **changes)
                    path.write_bytes(raw)
                    expected = capture(str(path), False)
                    with self.assertRaisesRegex(ValueError, 'invalid ZIP local header'):
                        verify_zip(str(path), expected, cancel)
                    with self.assertRaisesRegex(ValueError, 'invalid ZIP local header'):
                        extract_zip(str(path), expected, str(root), directory_identity(root.stat()),
                                    'output', cancel)
                    self.assertEqual(list(root.iterdir()), [path])
                    self.assertEqual(path.read_bytes(), raw)
