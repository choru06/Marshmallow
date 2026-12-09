"""Real ZIP streams; local and central headers must agree on supported decoding."""
import io
import random
import struct
from threading import Event
import unittest
import zipfile

from apps.native.archive_zip import _member_chunks


class NonSeekable(io.BytesIO):
    def seek(self, *args):
        raise io.UnsupportedOperation()


def fixture(method, name, data, descriptor=False):
    stream = NonSeekable() if descriptor else io.BytesIO()
    with zipfile.ZipFile(stream, 'w') as archive:
        archive.writestr('first', b'prefix')
        info = zipfile.ZipInfo(name)
        info.compress_type = method
        info.extra = struct.pack('<HH4s', 0xcafe, 4, b'test')
        archive.writestr(info, data)
    return stream.getvalue()


def altered(raw, name, *, method=None, flag=0):
    result = bytearray(raw)
    with zipfile.ZipFile(io.BytesIO(result)) as archive:
        offset = archive.getinfo(name).header_offset
    if method is not None:
        struct.pack_into('<H', result, offset + 8, method)
    if flag:
        original, = struct.unpack_from('<H', result, offset + 6)
        struct.pack_into('<H', result, offset + 6, original | flag)
    return bytes(result)


def chunks(raw, name, *, chunk_size=257):
    stream = io.BytesIO(raw)
    with zipfile.ZipFile(stream) as archive:
        return list(_member_chunks(archive, stream, archive.getinfo(name), Event(), chunk_size=chunk_size))


class LocalHeaderTests(unittest.TestCase):
    def test_stored_and_deflate_reject_local_method_mismatch(self):
        for method, other in ((0, 8), (8, 0)):
            for name, data in (('data.bin', b'hello'), ('empty', b''), ('folder/', b'')):
                for descriptor in (False, True):
                    with self.subTest(method=method, name=name, descriptor=descriptor):
                        raw = altered(fixture(method, name, data, descriptor), name, method=other)
                        with zipfile.ZipFile(io.BytesIO(raw)) as archive:
                            self.assertEqual(archive.read(name), data)
                        with self.assertRaisesRegex(ValueError, 'invalid ZIP local header'):
                            chunks(raw, name)

    def test_local_unsupported_flags_never_pass_central_only_check(self):
        for method in (0, 8):
            for flag in (1, 0x20, 0x40):
                with self.subTest(method=method, flag=flag):
                    raw = altered(fixture(method, 'data.bin', b'hello'), 'data.bin', flag=flag)
                    with zipfile.ZipFile(io.BytesIO(raw)) as archive:
                        self.assertEqual(archive.read('data.bin'), b'hello')
                    with self.assertRaisesRegex(ValueError, 'invalid ZIP local header'):
                        chunks(raw, 'data.bin')

    def test_normal_members_nonzero_offsets_extra_fields_descriptors(self):
        random_data = random.Random(82).randbytes(65553)
        for method in (0, 8):
            for descriptor in (False, True):
                for name, data in (('empty', b''), ('folder/', b''), ('한글.bin', random_data), ('large', b'a' * 100000)):
                    with self.subTest(method=method, descriptor=descriptor, name=name):
                        output = chunks(fixture(method, name, data, descriptor), name)
                        self.assertEqual(b''.join(output), data)
                        self.assertTrue(all(0 < len(part) <= 257 for part in output))


if __name__ == '__main__':
    unittest.main()
