# SPDX-License-Identifier: MIT
import os
from pathlib import Path
import struct
import tempfile
import unittest
from unittest.mock import patch

from apps.compat.core import CompatError
from apps.compat.elf_libraries import library_report


def fixture(names=(), *, machine=62, kind=3, bits=64, endian='<', runpath=None, rpath=None):
    raw = bytearray(2048)
    raw[:7] = b'\x7fELF' + bytes((2 if bits == 64 else 1, 1 if endian == '<' else 2, 1))
    wide = bits == 64
    fmt = endian + ('HHIQQQIHHHHHH' if wide else 'HHIIIIIHHHHHH')
    phsize, eh = (56, 64) if wide else (32, 52)
    struct.pack_into(fmt, raw, 16, kind, machine, 1, 0x1100 if kind == 2 else 0, eh, 0, 0, eh, phsize, 2, 0, 0, 0)
    strings = bytearray(b'\0')
    dynamic = []
    for tag, value in [(1, n) for n in names] + [(15, rpath), (29, runpath)]:
        if value is not None:
            dynamic.append((tag, len(strings)))
            strings.extend(value.encode('utf-8') + b'\0')
    dynamic.extend([(5, 0x1500), (10, len(strings)), (0, 0)])
    dynfmt = endian + ('qQ' if wide else 'iI')
    def segment(i, t, off, va, size):
        if wide:
            struct.pack_into(endian+'IIQQQQQQ', raw, eh+i*phsize, t, 5, off, va, 0, size, size, 1)
        else:
            struct.pack_into(endian+'IIIIIIII', raw, eh+i*phsize, t, off, va, 0, size, size, 5, 1)
    segment(0, 1, 0, 0x1000, len(raw))
    segment(1, 2, 0x200, 0x1200, len(dynamic)*struct.calcsize(dynfmt))
    for i, row in enumerate(dynamic):
        struct.pack_into(dynfmt, raw, 0x200+i*struct.calcsize(dynfmt), *row)
    raw[0x500:0x500+len(strings)] = strings
    return raw


class LibraryTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.guest = self.base / 'guest'
        self.guest.mkdir(mode=0o700)
        self.target = self.write('app', fixture(['libA.so'], kind=2))

    def write(self, path, raw):
        path = self.base / path
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(raw)
        return path

    def report(self, **kwargs):
        with patch('apps.compat.elf_libraries.NATIVE', {'x86_64': (62, 64, 'little')}), patch('apps.compat.elf_libraries.platform.machine', return_value='x86_64'), patch('subprocess.Popen') as spawn, patch('subprocess.run') as run:
            report = library_report(str(self.target), **kwargs)
            spawn.assert_not_called()
            run.assert_not_called()
        return report

    def test_direct_transitive_and_cycle(self):
        self.write('guest/lib/libA.so', fixture(['libB.so']))
        self.write('guest/usr/lib/libB.so', fixture(['libA.so']))
        result = self.report(sysroot=str(self.guest))
        self.assertEqual(result['status'], 'observed')
        self.assertEqual(result['counts']['candidate-observed'], 3)
        self.assertEqual(len(result['objects']), 3)
        self.assertEqual(result['verification'], 'bounded-candidates-only')
        self.assertEqual(result['loader']['status'], 'no-pt-interp')

    def test_missing_and_wrong_abi(self):
        self.target.write_bytes(fixture(['libAbsent.so','libWrong.so','libText.so'], kind=2))
        self.write('guest/lib/libWrong.so', fixture(machine=183))
        self.write('guest/lib/libText.so', b'not ELF')
        result = self.report(sysroot=str(self.guest))
        rows = {r['name']:r for r in result['dependencies']}
        self.assertEqual(rows['libAbsent.so']['status'], 'not-observed')
        self.assertEqual(rows['libWrong.so']['status'], 'abi-mismatch-observed')
        self.assertEqual(rows['libText.so']['status'], 'unreadable-or-unsupported')
        self.assertEqual(result['status'], 'review-needed')

    def test_same_inode_alias_not_ambiguous(self):
        a = self.write('guest/lib/libA.so', fixture())
        (self.guest/'usr/lib').mkdir(parents=True)
        (self.guest/'usr/lib/libA.so').symlink_to('../../lib/libA.so')
        result = self.report(sysroot=str(self.guest))
        self.assertEqual(result['dependencies'][0]['candidates'], [str(a)])

    def test_multiple_candidates_no_transitive_guess(self):
        self.write('guest/lib/libA.so', fixture(['libB.so']))
        self.write('guest/usr/lib/libA.so', fixture(['libC.so']))
        result = self.report(sysroot=str(self.guest))
        self.assertEqual(result['dependencies'][0]['status'], 'multiple-candidates')
        self.assertEqual(len(result['objects']), 1)
        self.assertEqual(len(result['dependencies']), 1)

    def test_guest_escape_and_no_host_fallback(self):
        outside = self.write('libA.so', fixture())
        (self.guest/'lib').mkdir()
        (self.guest/'lib/libA.so').symlink_to(outside)
        result = self.report(sysroot=str(self.guest))
        self.assertEqual(result['dependencies'][0]['status'], 'unreadable-or-unsupported')
        self.assertFalse(result['dependencies'][0]['candidates'])
        self.assertNotIn(str(outside), str(result['dependencies']))

    def test_explicit_guest_directory_and_origin(self):
        self.target.write_bytes(fixture(['libA.so'], kind=2))
        a = self.write('guest/opt/app/libA.so', fixture(['libB.so'], runpath='$ORIGIN/private'))
        b = self.write('guest/opt/app/private/libB.so', fixture())
        result = self.report(sysroot=str(self.guest), directories=['/opt/app'])
        self.assertEqual([r['candidates'] for r in result['dependencies']], [[str(a)], [str(b)]])

    def test_native_origin_runpath_preference_and_ignored_tokens(self):
        self.target.write_bytes(fixture(['libMallowPrivateFixture.so'], kind=2, runpath='$ORIGIN/lib:$LIB:/nonexistent:relative', rpath='$ORIGIN/old'))
        path = self.write('lib/libMallowPrivateFixture.so', fixture())
        result = self.report()
        self.assertEqual(result['dependencies'][0]['candidates'], [str(path)])
        self.assertTrue(result['objects'][0]['search_paths_limited'])
        self.assertEqual(result['objects'][0]['path_tag'], 'runpath')

    def test_origin_search_supports_utf8_directory(self):
        self.target.write_bytes(fixture(['libA.so'], kind=2, runpath='$ORIGIN/한글 공간'))
        a = self.write('한글 공간/libA.so', fixture(['libB.so'], rpath='${ORIGIN}'))
        result = self.report()
        direct, transitive = result['dependencies']
        self.assertEqual((direct['name'], direct['status'], direct['candidates']),
                         ('libA.so', 'candidate-observed', [str(a)]))
        self.assertEqual((transitive['object'], transitive['name'], transitive['status']),
                         (str(a), 'libB.so', 'not-observed'))
        self.assertEqual(result['status'], 'review-needed')

    def test_relative_directory_and_root_rejected(self):
        for kwargs in ({'sysroot': '/'}, {'directories': ['relative']}, {'directories':['/a/../b']}, {'directories':['/a']*9}):
            with self.subTest(kwargs=kwargs), self.assertRaises(CompatError):
                self.report(**kwargs)

    def test_special_file_not_opened(self):
        (self.guest/'lib').mkdir()
        os.mkfifo(self.guest/'lib/libA.so')
        result = self.report(sysroot=str(self.guest))
        self.assertEqual(result['dependencies'][0]['status'], 'unreadable-or-unsupported')

    def test_limit_never_reports_complete(self):
        self.write('guest/lib/libA.so', fixture(['libB.so']))
        with patch('apps.compat.elf_libraries.MAX_EDGES', 1):
            result = self.report(sysroot=str(self.guest))
        self.assertTrue(result['limited'])
        self.assertEqual(result['status'], 'limited')

    def test_replaced_target_invalidates_report(self):
        from apps.compat import elf_libraries as libs
        actual = libs.read_object
        self.write('guest/lib/libA.so', fixture())
        replacement = self.write('replacement', fixture(['libB.so'], kind=2))

        def change(path):
            item = actual(path)
            if Path(path).name == 'libA.so':
                replacement.replace(self.target)
            return item
        with patch.object(libs, 'read_object', side_effect=change), self.assertRaises(CompatError):
            self.report(sysroot=str(self.guest))

    def test_big_endian_32_bit_guest(self):
        self.target.write_bytes(fixture(['libA.so'], kind=2, machine=20, bits=32, endian='>'))
        self.write('guest/lib/powerpc-linux-gnu/libA.so', fixture(machine=20, bits=32, endian='>'))
        result = self.report(sysroot=str(self.guest))
        self.assertEqual(result['abi'], [20, 32, 'big'])
        self.assertEqual(result['counts']['candidate-observed'], 1)

    def test_changed_library_alias_invalidates_report(self):
        from apps.compat import elf_libraries as libs
        actual = libs.read_object
        self.write('guest/lib/old.so', fixture())
        self.write('guest/lib/new.so', fixture())
        alias = self.guest/'lib/libA.so'
        alias.symlink_to('old.so')
        def change(path):
            item = actual(path)
            if Path(path).name == 'old.so':
                alias.unlink()
                alias.symlink_to('new.so')
            return item
        with patch.object(libs, 'read_object', side_effect=change), self.assertRaises(CompatError):
            self.report(sysroot=str(self.guest))

    def test_malformed_search_path_is_not_reported_as_empty_graph(self):
        raw = fixture(['libA.so'], kind=2, runpath='$ORIGIN')
        struct.pack_into('<Q', raw, 0x200 + 16 + 8, 999999)
        self.target.write_bytes(raw)
        with self.assertRaises(CompatError):
            self.report(sysroot=str(self.guest))

    def test_deadline_is_limited_not_success(self):
        with patch('apps.compat.elf_libraries.clock', side_effect=[0., 5., 5.]):
            result = self.report(sysroot=str(self.guest))
        self.assertEqual(result['status'], 'limited')
        self.assertEqual(result['dependencies'], [])

    def test_wrong_native_arch_requires_root(self):
        self.target.write_bytes(fixture(['libA.so'], kind=2, machine=183))
        with self.assertRaises(CompatError):
            self.report()
        self.write('guest/lib/libA.so', fixture(machine=183))
        self.assertEqual(self.report(sysroot=str(self.guest))['counts']['candidate-observed'], 1)


if __name__ == '__main__':
    unittest.main()
