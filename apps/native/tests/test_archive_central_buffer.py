"""Bounded central-directory validation uses one read, not one per entry."""
import io
import random
import struct
import unittest
import zipfile
from apps.native.archive_zip import _central, MAX_CENTRAL, MAX_ENTRIES
from apps.native.archive_fs import CopyCancelled


def fixture(n, comment=0):
    out = io.BytesIO()
    with zipfile.ZipFile(out, 'w') as z:
        for i in range(n):
            info = zipfile.ZipInfo(f'folder/{i:05d}.blend')
            info.comment = b'x' * comment
            z.writestr(info, b'abc')
    return out.getvalue()


class CountingStream(io.BytesIO):
    def __init__(self, data):
        super().__init__(data)
        self.reads = []
        self.seeks = 0

    def read(self, size=-1):
        self.reads.append(size)
        return super().read(size)

    def seek(self, *args):
        self.seeks += 1
        return super().seek(*args)


class CentralBufferTests(unittest.TestCase):
    def test_bounded_read_count_and_final_position(self):
        data = fixture(min(MAX_ENTRIES, 4900), 1000)
        stream = CountingStream(data)
        end = data.rfind(b'PK\x05\x06')
        length = struct.unpack_from('<I', data, end + 12)[0]
        self.assertEqual(_central(stream, len(data)), min(MAX_ENTRIES, 4900))
        self.assertEqual(stream.tell(), end)
        self.assertEqual(stream.reads, [65557, 4, length])
        self.assertEqual(stream.seeks, 3)
        self.assertLessEqual(length, MAX_CENTRAL)
        for n in (0, 1, 12):
            raw = fixture(n)
            self.assertEqual(_central(io.BytesIO(raw), len(raw)), n)

    def test_corrupt_header_count_and_overrun(self):
        data = fixture(4)
        end = data.rfind(b'PK\x05\x06')
        start = struct.unpack_from('<I', data, end + 16)[0]
        for offset, value in ((start, b'BAD!'), (start+28, b'\xff\xff'),
                              (end+8, b'\x03\x00\x03\x00'),
                              (end+8, b'\x05\x00\x05\x00'),
                              (end+12, struct.pack('<I',MAX_CENTRAL+1))):
            raw = bytearray(data)
            raw[offset:offset+len(value)] = value
            with self.subTest(offset=offset), self.assertRaises(ValueError):
                _central(io.BytesIO(raw), len(raw))

    def test_short_directory_read_and_cancel(self):
        data = fixture(10)
        end = data.rfind(b'PK\x05\x06')
        length = struct.unpack_from('<I', data, end+12)[0]
        class Short(CountingStream):
            def read(self, size=-1):
                return super().read(size-1 if size == length else size)
        with self.assertRaises(ValueError):
            _central(Short(data),len(data))

        class Cancel:
            checks = 0
            def is_set(self):
                self.checks += 1
                return self.checks == 5
        cancel = Cancel()
        with self.assertRaises(CopyCancelled):
            _central(io.BytesIO(data),len(data),cancel=cancel)
        self.assertEqual(cancel.checks,5)
