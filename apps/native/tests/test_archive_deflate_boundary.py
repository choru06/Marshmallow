"""Deflate verification must consume the complete compressed span."""
import io
from pathlib import Path
import random
import struct
import tempfile
from threading import Event
import unittest
import zipfile
import zlib

from apps.native.archive_catalog import capture, verify_zip
from apps.native.archive_fs import CopyCancelled, directory_identity
from apps.native.archive_zip import extract_zip


def make(payload, name='data.bin', *, method=zipfile.ZIP_DEFLATED, descriptor=False):
    class NonSeekable(io.BytesIO):
        def seek(self, *args):
            raise io.UnsupportedOperation()
    stream = NonSeekable() if descriptor else io.BytesIO()
    with zipfile.ZipFile(stream, 'w') as archive:
        info = zipfile.ZipInfo(name)
        info.compress_type = method
        info.extra = struct.pack('<HH4s', 0xcafe, 4, b'test')
        archive.writestr(info, payload)
    return stream.getvalue()


def forge(raw, *, declared=None, crc=None, transform=lambda data: data):
    raw = bytearray(raw)
    central = raw.index(b'PK\x01\x02')
    end = raw.index(b'PK\x05\x06')
    name, extra = struct.unpack_from('<HH', raw, 26)
    start = 30 + name + extra
    data = transform(raw[start:central])
    delta = len(data) - (central - start)
    raw[start:central] = data
    central += delta
    end += delta
    for offset in (18, central + 20):
        struct.pack_into('<I', raw, offset, len(data))
    struct.pack_into('<I', raw, end + 16, central)
    if declared is not None:
        for offset in (22, central + 24):
            struct.pack_into('<I', raw, offset, declared)
    if crc is not None:
        for offset in (14, central + 16):
            struct.pack_into('<I', raw, offset, crc)
    return raw


class DeflateBoundaryTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.path = self.root / 'sample.zip'
        self.cancel = Event()

    def extract(self, name, progress=None):
        return extract_zip(str(self.path), capture(str(self.path), False),
                           str(self.root), directory_identity(self.root.stat()),
                           name, self.cancel, progress)

    def verify(self, progress=None):
        return verify_zip(str(self.path), capture(str(self.path), False), self.cancel, progress)

    def test_malformed_streams_never_publish(self):
        cases = [forge(make(payload, name), declared=size, crc=zlib.crc32(payload[:size]))
                 for name, payload, size in (('data.bin', b'prefixHIDDEN', 6),
                                             ('data.bin', b'HIDDEN', 0),
                                             ('folder/', b'HIDDEN', 0))]
        raw = make(b'A' * 10000)
        cases += [forge(raw, transform=lambda data: data + b'\0\0'),
                  forge(raw, transform=lambda data: data[:-1])]
        for index, data in enumerate(cases):
            with self.subTest(index=index):
                # These fixtures demonstrate why reading only file_size
                # bytes plus the CRC is not sufficient.
                with zipfile.ZipFile(io.BytesIO(data)) as archive:
                    self.assertIsNone(archive.testzip())
                self.path.write_bytes(data)
                with self.assertRaises(ValueError):
                    self.verify()
                with self.assertRaises(ValueError):
                    self.extract('output')
                self.assertEqual(list(self.root.iterdir()), [self.path])
                self.assertEqual(self.path.read_bytes(), data)

    def test_normal_streams_metadata_descriptors_and_progress(self):
        payloads = (b'', b'hello', b'x' * (3 * 1024 * 1024 + 7),
                    random.Random(42).randbytes(2 * 1024 * 1024 + 17))
        index = 0
        for payload in payloads:
            for descriptor in (False, True):
                for method in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED):
                    with self.subTest(size=len(payload), descriptor=descriptor, method=method):
                        self.path.write_bytes(make(payload, method=method, descriptor=descriptor))
                        for operation in (self.verify, lambda report: self.extract(f'out-{index}', report)):
                            updates = []
                            self.assertTrue(operation(lambda a, b: updates.append((a, b))))
                            self.assertEqual(updates[0], (0, len(payload)))
                            self.assertEqual(updates[-1], (len(payload), len(payload)))
                            self.assertEqual(updates, sorted(updates))
                        self.assertEqual((self.root / f'out-{index}' / 'data.bin').read_bytes(), payload)
                        index += 1

    def test_crc_and_cancellation(self):
        self.path.write_bytes(forge(make(b'hello'), crc=0))
        with self.assertRaises(zipfile.BadZipFile):
            self.verify()
        with self.assertRaises(ValueError):
            self.extract('output')
        self.path.write_bytes(make(b'x' * 3000000))
        def cancel_after_chunk(done, total):
            if done:
                self.cancel.set()
        with self.assertRaises(CopyCancelled):
            self.extract('output', cancel_after_chunk)
        self.assertEqual(list(self.root.iterdir()), [self.path])
