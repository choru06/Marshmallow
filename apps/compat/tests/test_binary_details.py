# SPDX-License-Identifier: MIT
import io
import struct
import unittest

from apps.compat.binary_details import pe_details, elf_details, dependency_hints


def pe(names=(b'd3d11.dll', b'VCRUNTIME140.dll', b'mscoree.dll'), *, managed=True):
    raw = bytearray(2048)
    raw[:2] = b'MZ'
    struct.pack_into('<I', raw, 60, 64)
    raw[64:68] = b'PE\0\0'
    struct.pack_into('<HH', raw, 68, 0x8664, 1)
    struct.pack_into('<H', raw, 84, 240)
    opt = 88
    struct.pack_into('<H', raw, opt, 0x20b)
    struct.pack_into('<I', raw, opt + 108, 16)
    struct.pack_into('<II', raw, opt + 112 + 8, 0x1000, 20 * (len(names) + 1))
    if managed:
        struct.pack_into('<II', raw, opt + 112 + 14 * 8, 0x1300, 72)
        struct.pack_into('<I', raw, 0x500, 72)
    sec = opt + 240
    struct.pack_into('<IIII', raw, sec + 8, 0x600, 0x1000, 0x600, 0x200)
    for i, name in enumerate(names):
        struct.pack_into('<I', raw, 0x200 + i * 20 + 12, 0x1100 + i * 64)
        start = 0x300 + i * 64
        raw[start:start + len(name)] = name
    return raw


def elf(bits=64, endian='<'):
    raw = bytearray(1024)
    raw[:7] = b'\x7fELF' + bytes((2 if bits == 64 else 1, 1 if endian == '<' else 2, 1))
    hdr = 'HHIQQQIHHHHHH' if bits == 64 else 'HHIIIIIHHHHHH'
    entry_size = 56 if bits == 64 else 32
    header_size = 64 if bits == 64 else 52
    struct.pack_into(endian + hdr, raw, 16, 2, 62, 1, 0, header_size, 0, 0, header_size, entry_size, 3, 0, 0, 0)
    def segment(i, kind, offset, address, size):
        if bits == 64:
            struct.pack_into(endian + 'IIQQQQQQ', raw, header_size + i * entry_size,
                             kind, 4, offset, address, 0, size, size, 1)
        else:
            struct.pack_into(endian + 'IIIIIIII', raw, header_size + i * entry_size,
                             kind, offset, address, 0, size, size, 4, 1)
    interpreter = b'/lib/ld-test.so\0'
    names = b'\0libc.so.6\0libvulkan.so.1\0'
    dynamic = [(1, 1), (1, 11), (5, 0x1300), (10, len(names)), (0, 0)]
    fmt = endian + ('qQ' if bits == 64 else 'iI')
    segment(0, 1, 0, 0x1000, len(raw))
    segment(1, 3, 0x200, 0x1200, len(interpreter))
    segment(2, 2, 0x240, 0x1240, len(dynamic) * struct.calcsize(fmt))
    raw[0x200:0x200 + len(interpreter)] = interpreter
    raw[0x300:0x300 + len(names)] = names
    for i, pair in enumerate(dynamic):
        struct.pack_into(fmt, raw, 0x240 + i * struct.calcsize(fmt), *pair)
    return raw


def elf_many(n, bits=64, endian='<', gap=0, paths=True):
    names = bytearray(b'\0')
    needed = []
    for i in range(n):
        needed.append(len(names))
        names.extend(f'libTest-{i}.so.1'.encode() + b'\0' + b'X' * gap)
    runpath = len(names)
    names.extend(b'$ORIGIN/../lib\0')
    dynamic = ([(1, i) for i in needed] + [(5, 0x3000), (10, len(names))]
               + ([(29, runpath)] if paths else []) + [(0, 0)])
    raw = bytearray(0x2000 + len(names))
    raw[:7] = b'\x7fELF' + bytes((2 if bits == 64 else 1, 1 if endian == '<' else 2, 1))
    hdr = 'HHIQQQIHHHHHH' if bits == 64 else 'HHIIIIIHHHHHH'
    entry_size = 56 if bits == 64 else 32
    header_size = 64 if bits == 64 else 52
    struct.pack_into(endian + hdr, raw, 16, 2, 62, 1, 0, header_size, 0, 0,
                     header_size, entry_size, 3, 0, 0, 0)

    def segment(i, kind, offset, address, size):
        if bits == 64:
            struct.pack_into(endian + 'IIQQQQQQ', raw, header_size + i * entry_size,
                             kind, 4, offset, address, 0, size, size, 1)
        else:
            struct.pack_into(endian + 'IIIIIIII', raw, header_size + i * entry_size,
                             kind, offset, address, 0, size, size, 4, 1)

    interp = b'/lib/ld-test.so\0'
    fmt = endian + ('qQ' if bits == 64 else 'iI')
    step = struct.calcsize(fmt)
    segment(0, 1, 0, 0x1000, len(raw))
    segment(1, 3, 0x180, 0x1180, len(interp))
    segment(2, 2, 0x200, 0x1200, len(dynamic) * step)
    raw[0x180:0x180 + len(interp)] = interp
    raw[0x2000:] = names
    for i, pair in enumerate(dynamic):
        struct.pack_into(fmt, raw, 0x200 + i * step, *pair)
    return bytes(raw)


class BinaryDetailsTests(unittest.TestCase):
    def pe(self, raw):
        return pe_details(io.BytesIO(raw), len(raw), 64)

    def elf(self, raw):
        return elf_details(io.BytesIO(raw), len(raw))

    def test_pe_imports_managed_and_hints(self):
        result = self.pe(pe())
        self.assertEqual(result['status'], 'parsed')
        self.assertEqual(result['libraries'], ['d3d11.dll', 'mscoree.dll', 'vcruntime140.dll'])
        self.assertTrue(result['managed_hint'])
        self.assertEqual({x['id'] for x in dependency_hints(result)}, {'dxvk', 'vc-runtime', 'dotnet'})

    def test_pe_vkd3d_and_legacy_graphics(self):
        result = self.pe(pe((b'd3d12.dll', b'ddraw.dll', b'xinput1_3.dll'), managed=False))
        self.assertFalse(result['managed_hint'])
        self.assertEqual({x['id'] for x in dependency_hints(result)}, {'vkd3d', 'legacy-directx'})

    def test_bad_pe_import_rva_and_control_name(self):
        raw = pe((b'evil\x1b.dll',))
        self.assertEqual(self.pe(raw)['status'], 'unavailable')
        struct.pack_into('<I', raw, 0x20c, 0xffffffff)
        self.assertEqual(self.pe(raw)['libraries'], [])
        self.assertEqual(self.pe(raw[:90])['status'], 'unavailable')

    def test_elf_both_classes_and_endian(self):
        for bits in (32, 64):
            for endian in ('<', '>'):
                with self.subTest(bits=bits, endian=endian):
                    result = self.elf(elf(bits, endian))
                    self.assertEqual(result['status'], 'parsed')
                    self.assertEqual(result['interpreter'], '/lib/ld-test.so')
                    self.assertEqual(result['libraries'], ['libc.so.6', 'libvulkan.so.1'])
                    self.assertEqual({x['id'] for x in dependency_hints(result)}, {'guest-loader', 'vulkan'})

    def test_elf_malformed_dynamic_and_truncated(self):
        raw = elf()
        struct.pack_into('<Q', raw, 0x240 + 2 * 16 + 8, 0xffffffffffffffff)
        self.assertEqual(self.elf(raw)['status'], 'unavailable')
        self.assertEqual(self.elf(raw)['libraries'], [])
        self.assertEqual(self.elf(raw[:100])['status'], 'unavailable')

    def test_apk_abi_hints_are_advisory(self):
        result = dependency_hints({'kind': 'apk', 'abis': ['arm64-v8a'], 'host': 'x86_64'})
        self.assertEqual([x['id'] for x in result], ['android-abi'])
        self.assertEqual(dependency_hints({'kind': 'apk', 'abis': ['x86'], 'host': 'x86_64'}), [])
        self.assertEqual(dependency_hints({'kind': 'apk', 'abis': [], 'host': 'aarch64'}), [])


    def test_dense_elf_names_share_one_bounded_read(self):
        class Counting(io.BytesIO):
            def __init__(self, data):
                super().__init__(data)
                self.calls = []

            def read(self, n=-1):
                self.calls.append((self.tell(), n))
                return super().read(n)

        for bits in (32, 64):
            for endian in ('<', '>'):
                raw = elf_many(64, bits, endian)
                stream = Counting(raw)
                got = elf_details(stream, len(raw), search_paths=True)
                self.assertEqual(got['status'], 'parsed')
                self.assertEqual(got['libraries'], sorted(f'libTest-{i}.so.1' for i in range(64)))
                self.assertEqual(got['search_paths'], {'runpath': '$ORIGIN/../lib'})
                self.assertEqual(len(stream.calls), 7)
                bulk = [n for offset, n in stream.calls if offset == 0x2001]
                self.assertEqual(len(bulk), 1)
                self.assertLessEqual(bulk[0], 64 * 256)

        raw = elf_many(64, gap=512)
        stream = Counting(raw)
        self.assertEqual(elf_details(stream, len(raw), search_paths=True)['status'], 'parsed')
        self.assertEqual(len(stream.calls), 70)

    def test_failed_bulk_read_uses_original_reads_and_rejects_bad_names(self):
        class BulkFailure(io.BytesIO):
            failures = 0

            def read(self, n=-1):
                if self.tell() == 0x2001 and n > 256:
                    self.failures += 1
                    raise OSError('bulk read unavailable')
                return super().read(n)

        raw = elf_many(64)
        stream = BulkFailure(raw)
        self.assertEqual(elf_details(stream, len(raw), search_paths=True),
                         elf_details(io.BytesIO(raw), len(raw), search_paths=True))
        self.assertEqual(stream.failures, 1)
        invalid = bytearray(raw)
        invalid[0x2001:0x2101] = b'A' * 256  # no NUL in the name's 256-byte window
        self.assertEqual(self.elf(invalid)['status'], 'unavailable')
        invalid = bytearray(raw)
        invalid[0x2001] = 0x1b
        self.assertEqual(self.elf(invalid)['status'], 'unavailable')
        self.assertEqual(self.elf(elf_many(257))['status'], 'unavailable')

if __name__ == '__main__':
    unittest.main()
