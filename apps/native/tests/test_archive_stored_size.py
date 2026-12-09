"""Stored ZIP members must declare their complete uncompressed byte count."""
import io
from pathlib import Path
import struct
import tempfile
from threading import Event
import unittest
import zipfile
import zlib

from apps.native.archive_catalog import capture, inspect_zip, verify_zip
from apps.native.archive_fs import directory_identity
from apps.native.archive_zip import extract_zip


def malformed(name, payload, declared):
    out = io.BytesIO()
    with zipfile.ZipFile(out, 'w', compression=zipfile.ZIP_STORED) as archive:
        archive.writestr(name, payload)
    raw = bytearray(out.getvalue())
    central = raw.index(b'PK\x01\x02')
    crc = zlib.crc32(payload[:declared])
    # Both local and central records agree on the false uncompressed
    # length and its CRC, but the stored length is still the actual length.
    for offset in (14, central + 16):
        struct.pack_into('<I', raw, offset, crc)
    for offset in (22, central + 24):
        struct.pack_into('<I', raw, offset, declared)
    return raw


class StoredZipSizeTests(unittest.TestCase):
    def test_inconsistent_stored_members_rejected_by_all_operations(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            path = root / 'sample.zip'
            cancel = Event()
            for name, payload, declared in (
                    ('data.txt', b'helloHIDDEN', 5),
                    ('data.txt', b'HIDDEN', 0),
                    ('folder/', b'HIDDEN', 0),
                    ('data.txt', b'hello', 6)):
                with self.subTest(name=name, declared=declared):
                    path.write_bytes(malformed(name, payload, declared))
                    before = path.read_bytes()
                    expected = capture(str(path), False)
                    for operation in (
                        lambda: inspect_zip(str(path), expected, cancel),
                        lambda: verify_zip(str(path), expected, cancel),
                        lambda: extract_zip(str(path), expected, str(root),
                                            directory_identity(root.stat()), 'output', cancel),
                    ):
                        with self.assertRaisesRegex(ValueError, 'ZIP stored size mismatch'):
                            operation()
                        self.assertEqual(list(root.iterdir()), [path])
                        self.assertEqual(path.read_bytes(), before)

    def test_valid_stored_deflated_and_descriptor_members(self):
        class NonSeekable(io.BytesIO):
            def seekable(self):
                return False

            def seek(self, *args):
                raise io.UnsupportedOperation()

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            path = root / 'sample.zip'
            cancel = Event()
            for index, stream in enumerate((io.BytesIO(), NonSeekable())):
                with self.subTest(descriptor=index), zipfile.ZipFile(stream, 'w') as archive:
                    for method in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED):
                        archive.writestr(f'{method}/', b'', compress_type=method)
                        archive.writestr(f'{method}/empty', b'', compress_type=method)
                        archive.writestr(f'{method}/data', b'x' * 10000, compress_type=method)
                path.write_bytes(stream.getvalue())
                expected = capture(str(path), False)
                self.assertEqual(inspect_zip(str(path), expected, cancel)['total'], 20000)
                self.assertEqual(verify_zip(str(path), expected, cancel), 6)
                target = f'output-{index}'
                self.assertTrue(extract_zip(str(path), expected, str(root),
                                            directory_identity(root.stat()), target, cancel))
                for method in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED):
                    self.assertEqual((root / target / str(method) / 'empty').read_bytes(), b'')
                    self.assertEqual((root / target / str(method) / 'data').read_bytes(), b'x' * 10000)
