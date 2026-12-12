# SPDX-License-Identifier: MIT
import os
from pathlib import Path
import stat
import struct
import tempfile
import unittest
from unittest.mock import patch

from apps.compat.core import CompatError
from apps.compat.elf_launch import executable_elf, native_match, native_identities, sysroot_identities
from apps.compat.identity import optional_fingerprint


def elf(machine=62, bits=64, endian='little', interpreter=None, kind=3, entry=0x1000):
    wide = bits == 64
    order = '<' if endian == 'little' else '>'
    ident = b'\x7fELF' + bytes([2 if wide else 1, 1 if endian == 'little' else 2, 1]) + bytes(9)
    header_fmt = order + ('HHIQQQIHHHHHH' if wide else 'HHIIIIIHHHHHH')
    ph_fmt = order + ('IIQQQQQQ' if wide else 'IIIIIIII')
    eh, ph = 16 + struct.calcsize(header_fmt), struct.calcsize(ph_fmt)
    num = 2 if interpreter is not None else 1
    header = struct.pack(header_fmt, kind, machine, 1, entry, eh, 0, 0, eh, ph, num, 0, 0, 0)
    def segment(t, flags, offset, address, size):
        return struct.pack(ph_fmt, *([t, flags, offset, address, 0, size, size, 1] if wide else
                                    [t, offset, address, 0, size, size, flags, 1]))
    data = bytearray(512)
    data[:eh] = ident + header
    data[eh:eh+ph] = segment(1, 5, 256, 0x1000, 256)
    if interpreter is not None:
        raw = interpreter.encode('ascii') + b'\0'
        data[eh+ph:eh+2*ph] = segment(3, 4, 256, 0x1000, len(raw))
        data[256:256+len(raw)] = raw
    return data


class ELFLaunchTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    def file(self, name, content, mode=0o700):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
        path.chmod(mode)
        return path

    def test_32_64_and_endian(self):
        for machine,bits,endian,host in ((62,64,'little','x86_64'),(183,64,'little','aarch64'),
                                        (3,32,'little','i686'),(22,64,'big','s390x'),(21,64,'little','ppc64le')):
            path = self.file('app', elf(machine,bits,endian))
            details = executable_elf(path)
            self.assertEqual(details['abi'], (machine,bits,endian))
            self.assertTrue(native_match(details, host))
            self.assertFalse(native_match(details, 'unknown'))

    def test_reject_non_executable_and_malformed(self):
        for raw in (b'MZ', elf(kind=1), elf(entry=0), elf(entry=0x9000), elf()[:128], elf(interpreter='/lib/../escape'),
                    elf(interpreter='relative'), elf(interpreter='/lib//loader')):
            with self.subTest(raw=bytes(raw)[:20]), self.assertRaises(CompatError):
                executable_elf(self.file('app', raw))
        raw = elf()
        raw[8:11] = b'AI\x02'
        with self.assertRaises(CompatError):
            executable_elf(self.file('app', raw))
        raw = elf()
        raw[7] = 9  # FreeBSD ABI, not a Linux/SysV candidate.
        with self.assertRaises(CompatError):
            executable_elf(self.file('app', raw))

    def test_special_files_are_never_opened_for_io(self):
        fifo = self.root / 'fifo'
        os.mkfifo(fifo)
        alias = self.root / 'device'
        alias.symlink_to('/dev/null')
        real_open = os.open
        data_opens = []

        def observe(path, flags, *args, **kwargs):
            fd = real_open(path, flags, *args, **kwargs)
            if not flags & os.O_PATH and not stat.S_ISREG(os.fstat(fd).st_mode):
                data_opens.append(str(path))
            return fd

        with patch('apps.compat.elf_launch.os.open', side_effect=observe):
            for path in (fifo, alias):
                with self.subTest(path=path), self.assertRaises(CompatError):
                    executable_elf(path)
        self.assertEqual(data_opens, [])

    def test_replacement_after_pin_never_opens_replacement(self):
        app = self.file('app', elf())
        original = app.stat()
        real_open = os.open
        opened = []
        replaced = False

        def replace_then_open(path, flags, *args, **kwargs):
            nonlocal replaced
            if not flags & os.O_PATH and not replaced:
                app.rename(self.root / 'retired')
                os.mkfifo(app)
                replaced = True
            fd = real_open(path, flags, *args, **kwargs)
            if not flags & os.O_PATH:
                opened.append(os.fstat(fd))
            return fd

        with patch('apps.compat.elf_launch.os.open', side_effect=replace_then_open):
            with self.assertRaises(CompatError):
                executable_elf(app)
        self.assertTrue(replaced)
        self.assertEqual(len(opened), 1)
        self.assertTrue(os.path.samestat(opened[0], original))

    def test_fdopen_failure_closes_every_owned_descriptor(self):
        app = self.file('app', elf())
        real_open = os.open
        descriptors = []

        def observe(path, flags, *args, **kwargs):
            fd = real_open(path, flags, *args, **kwargs)
            descriptors.append(fd)
            return fd

        try:
            with patch('apps.compat.elf_launch.os.open', side_effect=observe), \
                    patch('apps.compat.elf_launch.os.fdopen', side_effect=OSError('injected')):
                with self.assertRaises(CompatError):
                    executable_elf(app)
            self.assertTrue(descriptors)
            for fd in descriptors:
                with self.assertRaises(OSError):
                    os.fstat(fd)
        finally:
            # Even the old implementation must not leak into other tests.
            for fd in descriptors:
                try:
                    os.close(fd)
                except OSError:
                    pass

    def test_native_permission_and_exact_architecture(self):
        app = self.file('app', elf(), 0o600)
        with self.assertRaises(CompatError):
            native_identities(app, host='x86_64')
        app.chmod(0o4700)
        with self.assertRaises(CompatError):
            native_identities(app, host='x86_64')
        app.chmod(0o700)
        with self.assertRaises(CompatError):
            native_identities(app, host='aarch64')
        self.assertEqual(native_identities(app, host='x86_64')[0][2], optional_fingerprint(app))
        with patch('apps.compat.elf_launch.os.getxattr', return_value=b'cap'):
            with self.assertRaises(CompatError):
                native_identities(app, host='x86_64')

    def test_native_dynamic_loader_and_replacement(self):
        loader = self.file('loader', elf())
        app = self.file('app', elf(interpreter=str(loader)))
        identities = native_identities(app, host='x86_64')
        self.assertEqual(len(identities), 2)
        self.assertEqual(identities[1][0], str(loader))
        self.file('loader-replacement', elf(183)).replace(loader)
        self.assertNotEqual(optional_fingerprint(loader), identities[1][2])
        with self.assertRaises(CompatError):
            native_identities(app, host='x86_64')

    def test_sysroot_exact_loader_abi_and_identity(self):
        loader = self.file('guest/lib/ld.so', elf(183))
        app = self.file('app', elf(183, interpreter='/lib/ld.so'))
        root = self.root / 'guest'
        path, identities = sysroot_identities(app, str(root))
        self.assertEqual(path, str(root))
        self.assertEqual([row[0] for row in identities], [str(app), str(root), str(loader)])
        loader.write_bytes(elf(62))
        with self.assertRaises(CompatError):
            sysroot_identities(app, str(root))

    def test_sysroot_escaping_symlink_or_missing_loader_refused(self):
        app = self.file('app', elf(interpreter='/lib/ld.so'))
        guest = self.root / 'guest'
        (guest / 'lib').mkdir(parents=True)
        with self.assertRaises(CompatError):
            sysroot_identities(app, str(guest))
        outside = self.file('outside', elf())
        (guest / 'lib/ld.so').symlink_to(outside)
        with self.assertRaises(CompatError):
            sysroot_identities(app, str(guest))
        for bad in ('/', 'guest', str(guest / 'lib/ld.so')):
            with self.assertRaises(CompatError):
                sysroot_identities(app, bad)

    def test_internal_symlink_and_static_guest(self):
        loader = self.file('guest/lib/actual', elf())
        alias = loader.with_name('ld.so')
        alias.symlink_to('actual')
        app = self.file('app', elf(interpreter='/lib/ld.so'))
        root = self.root / 'guest'
        _, identities = sysroot_identities(app, str(root))
        self.assertEqual(identities[2][0], str(alias))
        self.assertEqual(identities[2][2], optional_fingerprint(loader))
        app.write_bytes(elf())
        self.assertEqual(len(sysroot_identities(app, str(root))[1]), 2)
        root.chmod(0o777)
        with self.assertRaises(CompatError):
            sysroot_identities(app, str(root))


if __name__ == '__main__':
    unittest.main()
