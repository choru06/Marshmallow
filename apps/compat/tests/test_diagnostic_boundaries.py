# SPDX-License-Identifier: MIT
"""Diagnostic readers must not accept incomplete or stale evidence."""
import os
from pathlib import Path
import struct
import tempfile
import unittest
from unittest.mock import patch
import zipfile

from apps.compat import identity, inspect, measurement
from apps.compat.core import CompatError

ROLLUP = b'Rss: 100 kB\nPss: 60 kB\nPrivate_Clean: 10 kB\nPrivate_Dirty: 20 kB\nSwapPss: 5 kB\n'


class DiagnosticBoundaryTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.pid = 123
        self.proc = self.root / str(self.pid)
        self.proc.mkdir()
        uid = os.getuid()
        (self.proc / 'status').write_text(f'Tgid: {self.pid}\nUid: ' + ' '.join([str(uid)] * 4) + '\n')
        fields = ['0'] * 22
        fields[0], fields[1], fields[11], fields[17], fields[19], fields[21] = 'S', '1', '10', '1', '100', '25'
        (self.proc / 'stat').write_text(f'{self.pid} (worker) ' + ' '.join(fields) + '\n')
        self.rollup = self.proc / 'smaps_rollup'
        self.rollup.write_bytes(ROLLUP)
        p = patch('apps.compat.measurement.caller_uid', return_value=uid)
        p.start()
        self.addCleanup(p.stop)

    def snapshot(self):
        return measurement.snapshot([self.pid], root=self.root)

    def test_short_reads_preserve_full_process_observation(self):
        read = os.read
        with patch('os.read', side_effect=lambda fd, count: read(fd, min(count, 7))):
            result = self.snapshot()
        self.assertEqual(result['status'], 'complete-observation')
        self.assertEqual(result['aggregate']['pss_bytes'], 60 * 1024)
        self.assertEqual(result['aggregate']['swap_pss_bytes'], 5 * 1024)

    def short_rollup(self):
        read = os.read
        def short(fd, count):
            if os.readlink(f'/proc/self/fd/{fd}') == str(self.rollup):
                count = min(count, len(ROLLUP))
            return read(fd, count)
        return patch('os.read', side_effect=short)

    def test_duplicate_rollup_after_valid_prefix_is_rejected(self):
        self.rollup.write_bytes(ROLLUP + b'Pss: 60 kB\n')
        with self.short_rollup():
            result = self.snapshot()
        self.assertIsNone(result['aggregate'])
        self.assertEqual(result['processes'][0]['status'], 'invalid-rollup')

    def test_oversized_rollup_after_valid_prefix_is_rejected(self):
        self.rollup.write_bytes(ROLLUP + b'x' * measurement.MAX_ROLLUP)
        with self.short_rollup():
            result = self.snapshot()
        self.assertIsNone(result['aggregate'])
        self.assertEqual(result['processes'][0]['status'], 'unavailable')

    def test_exact_read_limit_is_accepted_but_extra_byte_is_rejected(self):
        path = self.proc / 'bounded'
        fd = os.open(self.proc, os.O_RDONLY | os.O_DIRECTORY)
        self.addCleanup(os.close, fd)
        path.write_bytes(b'x' * 8)
        read = os.read
        with patch('os.read', side_effect=lambda fd, count: read(fd, min(count, 3))):
            self.assertEqual(measurement.bounded_read(fd, 'bounded', 8), 'x' * 8)
            path.write_bytes(b'x' * 9)
            with self.assertRaises(ValueError):
                measurement.bounded_read(fd, 'bounded', 8)

    def pe(self, path):
        raw = bytearray(88)
        raw[:2] = b'MZ'
        struct.pack_into('<I', raw, 60, 64)
        raw[64:68] = b'PE\0\0'
        struct.pack_into('<H', raw, 68, 0x8664)
        path.write_bytes(raw)
        return path

    def replace_on_first_file_stat(self, path, change):
        original = os.fstat
        expected = path.stat()
        done = []
        def fstat(fd):
            info = original(fd)
            if not done and os.path.samestat(info, expected):
                done.append(True)
                change()
            return info
        self.addCleanup(lambda: self.assertEqual(done, [True]))
        return patch('os.fstat', side_effect=fstat)

    def test_parent_replacement_discards_header_observation(self):
        directory = self.root / 'app'
        directory.mkdir()
        path = self.pe(directory / 'program.exe')
        retired = self.root / 'retired'
        def change():
            directory.rename(retired)
            directory.mkdir()
            path.write_bytes(b'foreign')
        with self.replace_on_first_file_stat(path, change), self.assertRaises(CompatError):
            inspect.inspect_file(str(path))
        self.assertEqual(path.read_bytes(), b'foreign')
        self.assertEqual((retired / path.name).read_bytes()[:2], b'MZ')

    def test_selected_link_retarget_discards_header_observation(self):
        target = self.pe(self.root / 'app.exe')
        other = self.root / 'other.exe'
        other.write_bytes(b'foreign')
        selected = self.root / 'selected.exe'
        selected.symlink_to(target)
        self.assertEqual(inspect.inspect_file(str(selected))['format'], 'windows-pe')
        def change():
            selected.unlink()
            selected.symlink_to(other)
        with self.replace_on_first_file_stat(target, change), self.assertRaises(CompatError):
            inspect.inspect_file(str(selected))
        self.assertEqual(selected.read_bytes(), b'foreign')

    def test_special_file_never_opened_for_payload(self):
        path = self.root / 'pipe.exe'
        os.mkfifo(path)
        opened = []
        real = os.open
        def observe(name, flags, *args, **kwargs):
            fd = real(name, flags, *args, **kwargs)
            if os.path.samestat(os.fstat(fd), path.stat()) and not flags & os.O_PATH:
                opened.append(True)
            return fd
        with patch('os.open', side_effect=observe), self.assertRaises(CompatError):
            inspect.inspect_file(str(path))
        self.assertEqual(opened, [])

    def test_stable_regular_file_identity_and_apk(self):
        path = self.pe(self.root / 'program.exe')
        stamp = identity.fingerprint(path)
        result = inspect.inspect_file(str(path), 'x86_64')
        self.assertEqual(result['engine_candidate'], 'wine')
        self.assertEqual(result['architecture_relation'], 'same-architecture')
        self.assertEqual(identity.fingerprint(path), stamp)
        apk = self.root / 'program.apk'
        with zipfile.ZipFile(apk, 'w') as archive:
            archive.writestr('AndroidManifest.xml', b'fixture')
            archive.writestr('lib/arm64-v8a/libsample.so', b'fixture')
        with patch('zipfile.ZipFile.open', side_effect=AssertionError('no extraction')):
            self.assertEqual(inspect.inspect_file(str(apk))['android_native_abis'], ['arm64-v8a'])
